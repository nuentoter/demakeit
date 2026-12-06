"""Build the native Studio bundle and its platform installer."""
import argparse
from importlib import metadata
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
NAME = 'DemakeItStudio'


def copy_notices(destination, python_license):
    destination.mkdir()
    shutil.copyfile(python_license, destination / 'Python.txt')
    for distribution in metadata.distributions():
        directory = destination / distribution.metadata['Name']
        for entry in distribution.files or ():
            parent = entry.parts[0]
            if not parent.endswith(('.dist-info', '.egg-info')):
                continue
            if 'licenses' not in entry.parts and not entry.name.lower().startswith(('license', 'copying', 'notice')):
                continue
            target = directory.joinpath(*entry.parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(distribution.locate_file(entry), target)
        notice = distribution.metadata.get('License')
        if notice and not directory.exists():
            directory.mkdir()
            (directory / 'License.txt').write_text(notice, encoding='utf-8')


def linux_installer(bundle, output):
    template = (ROOT / 'packaging/linux.sh').read_bytes()
    line = str(template.count(b'\n') + 1).encode()
    with output.open('wb') as stream:
        stream.write(template.replace(b'@PAYLOAD_LINE@', line))
        with tarfile.open(fileobj=stream, mode='w|gz') as archive:
            archive.add(bundle, arcname='DemakeItStudio')
    output.chmod(0o755)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--python-license', type=Path, required=True)
    parser.add_argument('--iscc', type=Path)
    args = parser.parse_args()
    system = platform.system()
    if system not in {'Linux', 'Windows'} or platform.machine().lower() not in {'x86_64', 'amd64'}:
        parser.error('Build on x64 Linux or Windows.')
    output = args.output.resolve()
    version = (ROOT / 'packaging/VERSION').read_text().strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        parser.error('packaging/VERSION must contain a numeric version such as 0.1.0.')
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--noupx',
        '--onedir', '--name', NAME, '--distpath', str(output),
        '--workpath', str(output / 'work'), '--specpath', str(output / 'work'),
        '--paths', str(ROOT),
        '--add-data', f'{ROOT / "ui"}:ui',
        '--add-data', f'{ROOT / "examples/cube.obj"}:examples',
        str(ROOT / 'studio.py'),
    ], cwd=ROOT, check=True)
    bundle = output / NAME
    copy_notices(bundle / 'licenses', args.python_license)
    if system == 'Linux':
        linux_installer(bundle, output / 'DemakeItStudio-Linux-x64.run')
    else:
        iscc = args.iscc or shutil.which('ISCC.exe')
        if not iscc:
            parser.error('Install Inno Setup 6 or specify --iscc.')
        subprocess.run([
            str(iscc), f'/DAppVersion={version}', f'/DBundle={bundle}',
            f'/O{output}', str(ROOT / 'packaging/windows.iss'),
        ], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
