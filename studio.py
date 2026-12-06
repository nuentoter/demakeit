"""Run DemakeIt Studio on the loopback interface."""
import argparse
import base64
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import math
from pathlib import Path, PurePosixPath
import re
import struct
from threading import Event, Lock
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser
from zipfile import BadZipFile, ZipFile

from PIL import Image, ImageOps

from driver_assets import DriverAsset, export_model
from gog_import import CHUNK, InstallerBusy, InstallerStore
from raster import render
from studio_features import (
    aseprite_manifest, bounds, frame_mesh, godot_sprite_frames, light_mesh, orient,
    style_image, tiled_scene,
)
from studio_imports import CONVERTED_FORMATS, FORMATS, IMAGE_FORMATS, image_source, load_model, preview_image

ROOT = Path(__file__).resolve().parent
BAKE_LOCK = Lock()
JOBS_LOCK = Lock()
JOBS = {}


class Cancelled(Exception):
    pass


MAX_UPLOAD = 32 * 1024 * 1024
MAX_ARCHIVE_BYTES = 96 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4096
STYLES = {
    'isometric': (45, 35.264),
    'side': (0, 0),
    'top': (0, 90),
    'mono': (45, 35.264),
}


def archive_assets(data, selected=None):
    """List or load archive assets without extracting anything to disk."""
    with ZipFile(BytesIO(data)) as bundle:
        entries = bundle.infolist()
        if len(entries) > MAX_ARCHIVE_MEMBERS:
            raise ValueError('ZIP contains too many files.')
        members = {}
        total = 0
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if path.is_absolute() or '..' in path.parts or '\\' in entry.filename or ':' in entry.filename:
                raise ValueError('ZIP contains an unsafe member path.')
            if entry.is_dir() or '__MACOSX' in path.parts:
                continue
            name = path.as_posix()
            if name in members:
                raise ValueError(f'Duplicate ZIP member: {name}')
            if entry.flag_bits & 1:
                raise ValueError('Password-protected ZIP files are unsupported.')
            total += entry.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise ValueError('ZIP contents exceed 96 MB uncompressed.')
            members[name] = entry
        candidates = sorted(
            (name for name in members if PurePosixPath(name).suffix.lower() in FORMATS),
            key=lambda name: (PurePosixPath(name).suffix.lower() in IMAGE_FORMATS,
                              PurePosixPath(name).suffix.lower() in CONVERTED_FORMATS, name.casefold(), name),
        )
        if not candidates:
            raise ValueError('ZIP contains no supported models or images.')
        if selected is None:
            return candidates
        if selected not in candidates:
            raise ValueError('Select a supported asset from the ZIP.')
        if PurePosixPath(selected).suffix.lower() in {*IMAGE_FORMATS, '.vox'}:
            return {selected: bundle.read(members[selected])}
        return {name: bundle.read(entry) for name, entry in members.items()}


def import_image(data, suffix, size, box):
    with image_source(data, suffix) as source:
        if box is not None:
            x, y, width, height = box
            if min(x, y) < 0 or min(width, height) < 1 or x + width > source.width or y + height > source.height:
                raise ValueError('Atlas cell must fit inside the source image.')
            source = source.crop((x, y, x + width, y + height))
        sprite = ImageOps.contain(source.convert('RGBA'), (size, size), Image.Resampling.NEAREST)
    image = Image.new('RGBA', (size, size))
    image.paste(sprite, ((size - sprite.width) // 2, (size - sprite.height) // 2))
    return image


def png_bytes(image):
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def encoded(data):
    return base64.b64encode(data).decode('ascii')


def compose_scene(files, options, check=None):
    parts = options['composition']
    if not isinstance(parts, list) or not 1 <= len(parts) <= 64:
        raise ValueError('Choose between 1 and 64 scene assets.')
    if 'clip' in options:
        raise ValueError('Choose a single model to bake a motion clip. Assembled scenes are static.')
    names, nodes, resolved, missing = set(), [], set(), set()
    uv = [(0, 1), (1, 1), (1, 0), (0, 0)]

    def texture(name):
        suffix = PurePosixPath(name).suffix.lower()
        if suffix not in IMAGE_FORMATS or name not in files:
            raise ValueError('A selected scene texture is missing.')
        with image_source(files[name], suffix) as image:
            return image.convert('RGBA')

    textures = {}
    for part in parts:
        if check:
            check()
        if not isinstance(part, dict) or not isinstance(part.get('path'), str):
            raise ValueError('Invalid scene asset.')
        name = part['path']
        suffix = PurePosixPath(name).suffix.lower()
        offset = part.get('offset', [0, 0, 0])
        if (name in names or name not in files or suffix not in FORMATS or not isinstance(offset, list)
                or len(offset) != 3 or any(not isinstance(value, (int, float)) or
                                           not -100_000 <= value <= 100_000 for value in offset)):
            raise ValueError('Invalid scene asset or position.')
        names.add(name)
        override = part.get('texture')
        if override is not None and not isinstance(override, str):
            raise ValueError('Invalid texture assignment.')
        if suffix in IMAGE_FORMATS:
            image = texture(name)
            half_height = image.height / image.width / 2
            points = [(-.5, half_height, 0), (.5, half_height, 0), (.5, -half_height, 0), (-.5, -half_height, 0)]
            geometry = [([points[i] for i in tri], [uv[i] for i in tri], (255, 255, 255, 255), image)
                        for tri in [(0, 1, 2), (0, 2, 3)]]
        else:
            poses, _, used, absent = load_model(name, files, check=check)
            resolved.update(used)
            missing.update(absent)
            geometry = orient([triangle for _, mesh in poses[0] for triangle in mesh], options.get('axis', 'y'))
            if override:
                if override not in textures:
                    textures[override] = texture(override)
                image = textures[override]
                if not any(coords is not None for _, coords, _, _ in geometry):
                    missing.add(f'{name}: texture override requires UV coordinates')
                geometry = [(points, coords, (255, 255, 255, 255), image) if coords is not None
                            else (points, coords, color, source)
                            for points, coords, color, source in geometry]
        moved = [([tuple(value + delta for value, delta in zip(point, offset)) for point in points],
                  coords, color, image) for points, coords, color, image in geometry]
        if moved:
            nodes.append((name, moved))
    if sum(len(mesh) for _, mesh in nodes) > 500_000:
        raise ValueError('This scene exceeds the 500,000 triangle budget.')
    return nodes, sorted(resolved), sorted(missing)


def inspect_asset(name, files, options=None):
    options = options or {}
    suffix = PurePosixPath(name).suffix.lower()
    composed = 'composition' in options
    if not composed and suffix in IMAGE_FORMATS:
        size, image = preview_image(files[name], suffix)
        return {'source': name, 'image_size': size, 'image': encoded(png_bytes(image)),
                'files': sorted(files)}
    materials = {}
    if composed:
        nodes, used, missing = compose_scene(files, options)
        poses, clips = [nodes], []
    else:
        poses, clips, used, missing = load_model(name, files, materials=materials)
    mesh = [triangle for _, node in poses[0] for triangle in node]
    low, high = bounds([mesh])
    step = max(1, math.ceil(len(mesh) / 1800))
    textured = sum(texture is not None for _, _, _, texture in mesh)
    report = {
        'source': name, 'triangles': len(mesh), 'nodes': len(poses[0]),
        'textured_triangles': textured, 'flat_triangles': len(mesh) - textured,
        'clips': clips, 'resolved': used, 'missing': missing, 'files': sorted(files),
        'materials': materials,
        'bounds': [low, high], 'preview': [triangle[0] for triangle in mesh[::step]],
    }
    if composed:
        report['preview_parts'] = [
            {'path': path, 'triangles': [triangle[0] for triangle in geometry[::max(1, math.ceil(len(geometry) / 300))]]}
            for path, geometry in poses[0]
        ]
    return report


def validate_options(options):
    if not isinstance(options, dict):
        raise ValueError('Invalid bake options.')
    checks = {
        'azimuth': (-360, 360), 'elevation': (0, 90), 'scale': (0, 10000),
        'brightness': (.1, 3), 'light': (0, 1), 'fps': (1, 30), 'colors': (0, 256),
    }
    for key, (low, high) in checks.items():
        if key in options and not low <= options[key] <= high:
            raise ValueError(f'{key} must be between {low} and {high}.')
    colors = options.get('colors', 0)
    if not isinstance(colors, int) or colors == 1:
        raise ValueError('Color count must be 0 or an integer from 2 to 256.')
    palette = options.get('palette', [])
    if not isinstance(palette, list) or len(palette) > 32:
        raise ValueError('Use up to 32 palette colors.')
    if 'clip' in options and not isinstance(options['clip'], int):
        raise ValueError('Invalid clip index.')
    if 'grid' in options:
        grid = options['grid']
        if not isinstance(grid, list) or len(grid) != 2 or not all(isinstance(v, int) and v > 0 for v in grid):
            raise ValueError('Enter positive atlas cell width and height.')


def bake_asset(name, files, style, size, directions, box=None, options=None, check=None):
    options = options or {}
    validate_options(options)
    suffix = PurePosixPath(name).suffix.lower()
    composed = 'composition' in options
    if not composed and (suffix not in FORMATS or name not in files):
        raise ValueError('Choose a supported mesh, Minecraft model, or image.')
    is_image = not composed and suffix in IMAGE_FORMATS
    styles = {'original', 'mono'} if is_image else STYLES
    if style not in styles or size not in (32, 64, 128, 256) or directions not in (1, 4, 8):
        raise ValueError('Invalid sprite settings.')

    if is_image:
        if directions != 1:
            raise ValueError('Image input produces a single sprite per atlas cell.')
        boxes = [box]
        if options.get('grid'):
            width, height = options['grid']
            with image_source(files[name], suffix) as source:
                columns, rows = source.width // width, source.height // height
            if not 1 <= columns * rows <= 64:
                raise ValueError('Atlas grid must contain between 1 and 64 complete cells.')
            boxes = [(x*width, y*height, width, height) for y in range(rows) for x in range(columns)]
        sprites = [import_image(files[name], suffix, size, cell) for cell in boxes]
        poses, clips, used, missing = [], [], [], []
        meshes = []
    elif composed:
        nodes, used, missing = compose_scene(files, options, check)
        poses, clips = [nodes], []
        meshes = [light_mesh([triangle for _, mesh in nodes for triangle in mesh], options.get('light', 0))]
        if not meshes[0]:
            raise ValueError('The selected scene has no renderable triangles.')
    else:
        fps = options.get('fps', 8)
        poses, clips, used, missing = load_model(name, files, options.get('clip'), fps,
                                                  limit=min(20, 64 // directions), check=check)
        meshes = [light_mesh(orient([triangle for _, node in pose for triangle in node], options.get('axis', 'y')),
                             options.get('light', 0))
                  for pose in poses]
        if not meshes or not meshes[0]:
            raise ValueError('The model contains no renderable triangles.')
        if sum(map(len, meshes)) > 500_000:
            raise ValueError('This bake exceeds the 500,000 triangle budget across sampled poses.')

    offset, elevation = (0, None) if is_image else STYLES[style]
    offset = options.get('azimuth', offset)
    if not is_image:
        elevation = options.get('elevation', elevation)
    clip_name = clips[options['clip']] if 'clip' in options and clips else None
    framing = None
    anchor = [size / 2, size / 2]
    pivot = [options.get('anchor_x'), options.get('anchor_y')]
    if any(value is not None and not 0 <= value <= size for value in pivot):
        raise ValueError('Anchor coordinates must fall inside the output sprite.')
    if not is_image and (options.get('ground') or options.get('scale') or clip_name or any(v is not None for v in pivot)):
        framing = frame_mesh(meshes, size, bool(options.get('ground')), options.get('scale'), pivot)
        anchor = framing[2]

    count = len(sprites) if is_image else len(meshes) * directions
    columns = min(4, count)
    sheet = Image.new('RGBA', (size * columns, size * math.ceil(count / columns)))
    manifest = {
        'version': 1, 'source': name, 'size': size, 'style': style,
        'elevation': elevation, 'triangles': len(meshes[0]) if meshes else 0, 'frames': [],
        'source_box': box if is_image else None, 'clip': clip_name,
        'report': {'resolved': used, 'missing': missing},
        'sheet': {'file': 'sheet.png', 'width': sheet.width, 'height': sheet.height},
    }
    if composed:
        manifest['composition'] = options['composition']
    archive = BytesIO()
    frames = []
    original = None
    with ZipFile(archive, 'w') as bundle:
        for index in range(count):
            if check:
                check()
            if is_image:
                azimuth, sample = None, index
                image = sprites[index]
                filename = 'sprite.png' if count == 1 else f'cell_{index:02}.png'
            else:
                direction, sample = divmod(index, len(meshes))
                azimuth = (offset + direction * 360 / directions) % 360
                image = render(meshes[sample], size, azimuth, elevation, framing=framing, check=check)
                filename = (f'direction_{direction:02}_{sample:03}.png' if clip_name
                            else f'direction_{direction:02}.png')
            if index == 0 and options.get('compare'):
                original = encoded(png_bytes(image))
            image = style_image(image, options, mono=style == 'mono')
            x, y = size * (index % columns), size * (index // columns)
            sheet.paste(image, (x, y))
            png = png_bytes(image)
            frame = {'file': filename, 'azimuth': azimuth, 'sheet_box': [x, y, size, size],
                     'anchor': anchor}
            if clip_name:
                frame.update(sample=sample, duration_ms=round((sample+1)*1000/fps)-round(sample*1000/fps))
            if is_image:
                frame['source_box'] = boxes[index]
            bundle.writestr(filename, png)
            manifest['frames'].append(frame)
            frames.append({**frame, 'png': encoded(png)})
        bundle.writestr('sheet.png', png_bytes(sheet))
        if options.get('aseprite'):
            bundle.writestr('aseprite.json', json.dumps(aseprite_manifest(manifest), indent=2))
        if 'godot' in options:
            bundle.writestr('sprite_frames.tres', godot_sprite_frames(manifest, options['godot']))
        if options.get('scene') and not is_image:
            if len(poses[0]) > 128:
                raise ValueError('Scene export supports up to 128 mesh instances.')
            objects = []
            density = options.get('scale') or frame_mesh(meshes[:1], size)[1]
            for index, (node, geometry) in enumerate(poses[0]):
                if not geometry:
                    continue
                geometry = light_mesh(orient(geometry, 'y' if composed else options.get('axis', 'y')),
                                      options.get('light', 0))
                low, high = bounds([geometry])
                center = [(a+b)/2 for a, b in zip(low, high)]
                filename = f'objects/object_{index:03}.png'
                image = render(geometry, size, 0, 90,
                               framing=(center, density, (size/2, size/2)), check=check)
                bundle.writestr(filename, png_bytes(style_image(image, options, mono=style == 'mono')))
                objects.append({'name': node, 'file': filename, 'anchor': [center[0], low[1], center[2]]})
            if objects:
                bundle.writestr('scene.tmj', json.dumps(tiled_scene(objects, size, density), indent=2))
                manifest['scene'] = 'scene.tmj'
        bundle.writestr('manifest.json', json.dumps(manifest, indent=2))
    return {**manifest, 'frames': frames, 'zip': encoded(archive.getvalue()), 'original': original}


class StudioHandler(BaseHTTPRequestHandler):
    def respond(self, status, body, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def json_response(self, status, data):
        self.respond(status, json.dumps(data).encode(), 'application/json')

    def do_GET(self):
        file_request = re.fullmatch(r'/api/gog/file/([a-f0-9]{32})/(\d{1,6})', self.path)
        if file_request:
            self.installer_file(file_request[1], int(file_request[2]))
            return
        if self.path == '/api/health':
            self.json_response(200, {'app': 'DemakeIt Studio'})
            return
        routes = {
            '/': ('ui/index.html', 'text/html; charset=utf-8'),
            '/studio.css': ('ui/studio.css', 'text/css; charset=utf-8'),
            '/studio.js': ('ui/studio.js', 'text/javascript; charset=utf-8'),
            '/studio-tools.js': ('ui/studio-tools.js', 'text/javascript; charset=utf-8'),
            '/library-archive.js': ('ui/library-archive.js', 'text/javascript; charset=utf-8'),
            '/library-index.js': ('ui/library-index.js', 'text/javascript; charset=utf-8'),
            '/library.js': ('ui/library.js', 'text/javascript; charset=utf-8'),
            '/gog.js': ('ui/gog.js', 'text/javascript; charset=utf-8'),
            '/assembly.js': ('ui/assembly.js', 'text/javascript; charset=utf-8'),
            '/sample.obj': ('examples/cube.obj', 'text/plain; charset=utf-8'),
        }
        if self.path not in routes:
            self.send_error(404)
            return
        filename, content_type = routes[self.path]
        self.respond(200, (ROOT / filename).read_bytes(), content_type)

    def do_POST(self):
        if self.path not in {'/api/bake', '/api/archive', '/api/inspect', '/api/cancel'} and not self.path.startswith('/api/gog/'):
            self.send_error(404)
            return
        origin = self.headers.get('Origin')
        allowed = {f'http://127.0.0.1:{self.server.server_port}',
                   f'http://localhost:{self.server.server_port}'}
        if origin and origin not in allowed:
            self.json_response(403, {'error': 'Open Studio from its local address.'})
            return
        if self.path.startswith('/api/gog/'):
            self.installer_action()
            return
        if self.path == '/api/cancel':
            with JOBS_LOCK:
                job = JOBS.get(self.headers.get('X-Studio-Job'))
                if job:
                    job.set()
            self.json_response(200, {'cancelled': bool(job)})
            return
        job_id = None
        registered = False
        try:
            if self.path == '/api/bake':
                job_id = self.headers.get('X-Studio-Job')
            cancelled = Event()
            if job_id:
                with JOBS_LOCK:
                    if job_id in JOBS:
                        raise ValueError('A job with this identifier is already running.')
                    JOBS[job_id] = cancelled
                    registered = True

            def check():
                if cancelled.is_set():
                    raise Cancelled()

            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_UPLOAD:
                raise ValueError('Upload up to 32 MB per bake.')
            if self.headers.get_content_type() != 'multipart/form-data':
                raise ValueError('Expected an asset upload.')
            header = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n"
            message = BytesParser(policy=policy.default).parsebytes(
                header.encode() + self.rfile.read(length)
            )
            fields = {}
            files = {}
            archive = None
            for part in message.iter_parts():
                check()
                field = part.get_param('name', header='content-disposition')
                payload = part.get_payload(decode=True)
                filename = part.get_filename()
                if field == 'asset' and filename:
                    if filename in files:
                        raise ValueError(f'Duplicate upload name: {filename}')
                    files[filename] = payload
                elif field == 'archive' and filename:
                    if archive is not None:
                        raise ValueError('Choose one ZIP archive.')
                    archive = payload
                elif field in {'model', 'style', 'size', 'directions', 'box', 'options'} and filename is None:
                    fields[field] = payload.decode()
            if self.path == '/api/archive':
                if archive is None:
                    raise ValueError('Choose a ZIP archive.')
                self.json_response(200, {'assets': archive_assets(archive)})
                return
            model = fields.get('model', '')
            if archive is not None:
                files = archive_assets(archive, model)
            options = json.loads(fields.get('options', '{}'))
            if self.path == '/api/inspect':
                validate_options(options)
                if model not in files and 'composition' not in options:
                    raise ValueError('Select an asset to inspect.')
                with BAKE_LOCK:
                    report = inspect_asset(model, files, options)
                self.json_response(200, report)
                return
            box = tuple(map(int, fields['box'].split(','))) if 'box' in fields else None
            with BAKE_LOCK:
                check()
                result = bake_asset(model, files, fields.get('style', ''),
                                    int(fields.get('size', 0)), int(fields.get('directions', 0)),
                                    box, options, check)
        except Cancelled:
            self.json_response(409, {'error': 'Bake cancelled.'})
            return
        except BadZipFile:
            self.json_response(400, {'error': 'Could not read this ZIP archive.'})
            return
        except (ValueError, KeyError, OSError, IndexError, TypeError, NotImplementedError,
                Image.DecompressionBombError) as error:
            self.json_response(400, {'error': str(error) or 'Could not read this asset.'})
            return
        except Exception as error:
            self.log_error('Bake failed: %s', error)
            self.json_response(500, {'error': 'The baker could not process this asset.'})
            return
        finally:
            if registered:
                with JOBS_LOCK:
                    JOBS.pop(job_id, None)
        self.json_response(200, result)

    def installer_action(self):
        store = self.server.installers
        try:
            if self.path == '/api/gog/start':
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 65536 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('Expected a small JSON installer manifest.')
                manifest = json.loads(self.rfile.read(length))
                replace = None
                if isinstance(manifest, dict):
                    replace = manifest.get('replace')
                    manifest = manifest.get('files')
                    if replace is not None and (not isinstance(replace, str) or
                                                not re.fullmatch(r'[a-f0-9]{32}', replace)):
                        raise ValueError('Invalid installer session.')
                result = store.start(manifest, replace)
            else:
                request = re.fullmatch(r'/api/gog/(part|extract|close)/([a-f0-9]{32})(?:/(\d{1,3}))?', self.path)
                if not request or (request[1] == 'part') != (request[3] is not None):
                    self.send_error(404)
                    return
                operation, token, index = request.groups()
                if operation == 'close':
                    store.close(token)
                    result = {'closed': True}
                else:
                    with store.access(token) as session:
                        try:
                            if operation == 'part':
                                if self.headers.get_content_type() != 'application/octet-stream':
                                    raise ValueError('Expected an installer part upload.')
                                self.connection.settimeout(30)
                                session.upload(int(index), int(self.headers.get('Content-Length', '0')), self.rfile)
                                result = {'uploaded': True}
                            else:
                                result = {'files': session.extract()}
                        except (OSError, ValueError):
                            session.cancel.set()
                            raise
        except (BrokenPipeError, ConnectionResetError):
            return
        except InstallerBusy as error:
            self.json_response(409, {'error': str(error), 'active': error.active})
            return
        except (ValueError, OSError, struct.error, NotImplementedError) as error:
            self.json_response(400, {'error': str(error)})
            return
        try:
            self.json_response(200, result)
        except (BrokenPipeError, ConnectionResetError):
            if self.path == '/api/gog/start' and not result.get('reused'):
                store.close(result['id'])

    def installer_file(self, token, index):
        try:
            with self.server.installers.access(token) as session:
                if session.phase != 'ready' or not 0 <= index < len(session.inventory):
                    self.send_error(404)
                    return
                entry = session.inventory[index]
                if isinstance(entry, DriverAsset):
                    with BAKE_LOCK:
                        if entry.sidecar:
                            payload = entry.sidecar_bytes()
                        elif entry.texture:
                            payload = entry.image_bytes()
                        else:
                            payload = export_model(entry, session.driver_packages[entry.package.path])
                    self.respond(200, payload, entry.content_type)
                    return
                path, size = entry
                first, last = 0, size - 1
                header = self.headers.get('Range')
                if header:
                    match = re.fullmatch(r'bytes=(\d{1,18})-(\d{1,18})', header)
                    if not match or not 0 <= int(match[1]) <= int(match[2]) < size:
                        self.send_error(416)
                        return
                    first, last = map(int, match.groups())
                with path.open('rb') as stream:
                    stream.seek(first)
                    self.send_response(206 if header else 200)
                    self.send_header('Content-Type', 'application/octet-stream')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('Accept-Ranges', 'bytes')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Content-Length', str(last - first + 1))
                    if header:
                        self.send_header('Content-Range', f'bytes {first}-{last}/{size}')
                    self.end_headers()
                    remaining = last - first + 1
                    while remaining and not session.cancel.is_set():
                        data = stream.read(min(CHUNK, remaining))
                        if not data:
                            break
                        self.wfile.write(data)
                        remaining -= len(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, OSError, struct.error, NotImplementedError) as error:
            self.json_response(400, {'error': str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='Open Studio in the default browser')
    parser.add_argument('--installer-cache', type=Path, help='Disk location for temporary installer imports')
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), StudioHandler)
    except OSError:
        url = f'http://127.0.0.1:{args.port}'
        if args.open:
            try:
                with urlopen(url + '/api/health', timeout=2) as response:
                    running = json.load(response).get('app') == 'DemakeIt Studio'
            except (OSError, URLError, ValueError, AttributeError):
                running = False
            if running:
                webbrowser.open(url)
                return
        parser.error(f'Could not listen on port {args.port}. Try --port with an unused port.')
    with server:
        server.installers = InstallerStore(args.installer_cache)
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'DemakeIt Studio: http://127.0.0.1:{server.server_port}', flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.installers.close_all()


if __name__ == '__main__':
    main()
