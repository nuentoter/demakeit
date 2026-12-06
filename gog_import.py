"""Read GOG/Inno installer sets into a temporary, read-only Studio library."""
from collections import defaultdict
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import struct
from tempfile import TemporaryDirectory
from threading import Event, Lock

from driver_assets import CONTAINERS, DriverAsset, list_assets, packages

RESERVE = 256 * 1024 * 1024
MAX_FILES = 150_000
CHUNK = 1024 * 1024


class InstallerBusy(Exception):
    def __init__(self, token, session):
        super().__init__('An installer session is already open. You can replace it and retry.')
        self.active = {'id': token, 'name': session.executable, 'phase': session.phase,
                       'closing': session.cancel.is_set()}


def installer_parts(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 128:
        raise ValueError('Select one setup EXE and all of its BIN files.')
    files = []
    seen = set()
    for part in items:
        if not isinstance(part, dict):
            raise ValueError('Invalid installer part.')
        name, size = part.get('name'), part.get('size')
        if (not isinstance(name, str) or not name.strip() or len(name) > 240
                or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.startswith('.')
                or name.endswith((' ', '.')) or not isinstance(size, int) or size < 1):
            raise ValueError('Invalid installer filename or length.')
        if name.casefold() in seen:
            raise ValueError(f'Duplicate installer part: {name}')
        seen.add(name.casefold())
        files.append((name, size))
    executables = [name for name, _ in files if name.lower().endswith('.exe')]
    if len(executables) != 1:
        raise ValueError('Select exactly one setup EXE with its matching BIN files.')
    executable = executables[0]
    stem = executable[:-4]
    labels = set()
    for name, _ in files:
        if name == executable:
            continue
        match = re.fullmatch(re.escape(stem) + r'(?:(?:-|_)([1-9]\d*)([A-Za-z]?))?\.bin',
                             name, re.IGNORECASE)
        if not match:
            raise ValueError(f'{name} does not match {executable}. Keep the original filenames.')
        if match[1]:
            labels.add((int(match[1]), (match[2] or '').casefold()))
    if labels:
        numbers = {number for number, _ in labels}
        if len(numbers) != max(numbers):
            missing = next(number for number in range(1, len(numbers) + 1)
                           if number not in numbers)
            raise ValueError(f'Installer BIN sequence is missing part {missing}. Select every BIN file.')
        suffixes = {suffix for _, suffix in labels if suffix}
        if '' not in {suffix for _, suffix in labels} and suffixes:
            for number in numbers:
                parts = {suffix for current, suffix in labels if current == number}
                if 'a' not in parts or len(parts) != ord(max(parts)) - ord('a') + 1:
                    raise ValueError(f'Installer BIN sequence has a missing slice in part {number}.')
    return executable, files


def cache_directory():
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'DemakeIt Studio' / 'Installer Cache'
    return Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'demakeit' / 'installers'


def external_environment():
    env = os.environ.copy()
    # PyInstaller adjusts the library path for its bundled runtime.
    if 'LD_LIBRARY_PATH_ORIG' in env:
        env['LD_LIBRARY_PATH'] = env['LD_LIBRARY_PATH_ORIG']
    elif getattr(sys, 'frozen', False):
        env.pop('LD_LIBRARY_PATH', None)
    return env


class InstallerImport:
    def __init__(self, root, helper, executable, files):
        self.temp = TemporaryDirectory(prefix='import-', dir=root)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.output = self.root / 'extracted'
        self.source.mkdir()
        self.output.mkdir()
        self.helper = helper
        self.executable = executable
        self.parts = files
        self.uploaded = set()
        self.inventory = []
        self.driver_packages = {}
        self.phase = 'upload'
        self.cancel = Event()
        self.lock = Lock()

    def check(self):
        if self.cancel.is_set():
            raise ValueError('Installer import cancelled.')
        if shutil.disk_usage(self.root).free < RESERVE:
            raise ValueError('The installer cache is running low on free disk space.')

    def upload(self, index, size, source):
        if self.phase != 'upload' or not 0 <= index < len(self.parts):
            raise ValueError('Unknown installer part.')
        name, expected = self.parts[index]
        if size != expected or index in self.uploaded:
            raise ValueError(f'Unexpected size or duplicate upload for {name}.')
        self.check()
        path = self.source / name
        remaining = size
        try:
            with path.open('xb') as output:
                while remaining:
                    data = source.read(min(CHUNK, remaining))
                    if not data:
                        raise ValueError(f'Upload stopped before {name} was complete.')
                    self.check()
                    output.write(data)
                    remaining -= len(data)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self.uploaded.add(index)

    def extract(self):
        if self.phase != 'upload' or len(self.uploaded) != len(self.parts):
            raise ValueError('Complete all installer uploads before scanning.')
        self.check()
        self.phase = 'extract'
        log = self.root / 'innoextract.log'
        command = [self.helper, '--gog', '--extract', '--exclude-temp', '--silent',
                   '--color=0', '--progress=0', '--output-dir', str(self.output),
                   str(self.source / self.executable)]
        with log.open('wb') as output:
            with subprocess.Popen(command, cwd=self.source, env=external_environment(),
                                  stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT) as process:
                try:
                    while process.poll() is None:
                        self.check()
                        try:
                            process.wait(timeout=0.5)
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
        with log.open('rb') as output:
            output.seek(max(0, log.stat().st_size - 8192))
            message = output.read().decode('utf-8', 'replace').strip()
        if process.returncode:
            message = message.replace(str(self.root), '<installer cache>')
            raise ValueError('Could not unpack the installer. Check that every BIN part is present '
                             'and the installer version is supported. ' + message[-2000:])
        self.check()
        shutil.rmtree(self.source)
        self.inventory = list(self.index_output())
        if not self.inventory:
            raise ValueError('The installer produced no readable files.')
        self.index_driver_assets()
        self.phase = 'ready'
        return self.describe_files()

    def describe_files(self):
        return [entry.metadata() if isinstance(entry, DriverAsset) else
                {'path': entry[0].relative_to(self.output).as_posix(), 'size': entry[1]}
                for entry in self.inventory]

    def index_driver_assets(self):
        for path, _ in tuple(self.inventory):
            if path.suffix.lower() not in CONTAINERS:
                continue
            self.check()
            try:
                found = list(packages(path, self.check))
            except (OSError, ValueError, struct.error):
                continue
            if not found:
                continue
            lookup = defaultdict(list)
            for package in found:
                lookup[package.uid].append(package)
            self.driver_packages[path] = lookup
            assets = list_assets(path.relative_to(self.output).as_posix(), found)
            if len(self.inventory) + len(assets) > MAX_FILES:
                raise ValueError('Game inventory exceeds 150,000 entries.')
            self.inventory.extend(assets)

    def index_output(self):
        count = 0
        for folder, dirs, files in os.walk(self.output):
            self.check()
            dirs[:] = sorted(name for name in dirs
                             if not (Path(folder) / name).is_symlink()
                             and (Path(folder) / name).resolve().is_relative_to(self.output))
            for name in sorted(files):
                path = Path(folder) / name
                if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(self.output):
                    continue
                count += 1
                if count > MAX_FILES:
                    raise ValueError('Installer contains more than 150,000 files.')
                yield path, path.stat().st_size


class InstallerStore:
    def __init__(self, cache=None):
        self.cache = Path(cache or cache_directory()).expanduser().resolve()
        self.sessions = {}
        self.lock = Lock()

    def start(self, items, replace=None):
        executable, files = installer_parts(items)
        if replace:
            self.close(replace)
        with self.lock:
            if self.sessions:
                token, session = next(iter(self.sessions.items()))
                if not session.cancel.is_set() and session.phase == 'ready' and sorted(session.parts) == sorted(files):
                    return {'id': token, 'files': session.describe_files(), 'reused': True}
                raise InstallerBusy(token, session)
            path = shutil.which('innoextract')
            if not path:
                raise ValueError('Install innoextract and make it available on PATH, then retry.')
            self.cache.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.cache).free < sum(size for _, size in files) + RESERVE:
                raise ValueError('Not enough free space in the installer cache to stage this set. '
                                 'Select a larger cache location with --installer-cache.')
            token = secrets.token_hex(16)
            self.sessions[token] = InstallerImport(self.cache, path, executable, files)
            return {'id': token}

    @contextmanager
    def access(self, token):
        with self.lock:
            session = self.sessions.get(token)
        if session is None or session.cancel.is_set():
            raise ValueError('This installer library has been closed.')
        with session.lock:
            try:
                if session.cancel.is_set():
                    raise ValueError('This installer library has been closed.')
                yield session
            finally:
                if session.cancel.is_set():
                    self.clean(token, session)

    def close(self, token):
        with self.lock:
            session = self.sessions.get(token)
        if not session:
            return
        session.cancel.set()
        if session.lock.acquire(blocking=False):
            try:
                self.clean(token, session)
            finally:
                session.lock.release()

    def clean(self, token, session):
        with self.lock:
            try:
                session.temp.cleanup()
            finally:
                self.sessions.pop(token, None)

    def close_all(self):
        with self.lock:
            tokens = list(self.sessions)
        for token in tokens:
            self.close(token)
