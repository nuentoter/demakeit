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
from threading import Event, Lock
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser
from zipfile import BadZipFile, ZipFile

from PIL import Image, ImageOps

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


def inspect_asset(name, files):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in IMAGE_FORMATS:
        size, image = preview_image(files[name], suffix)
        return {'source': name, 'image_size': size, 'image': encoded(png_bytes(image)),
                'files': sorted(files)}
    materials = {}
    poses, clips, used, missing = load_model(name, files, materials=materials)
    mesh = [triangle for _, node in poses[0] for triangle in node]
    low, high = bounds([mesh])
    step = max(1, math.ceil(len(mesh) / 1800))
    textured = sum(texture is not None for _, _, _, texture in mesh)
    return {
        'source': name, 'triangles': len(mesh), 'nodes': len(poses[0]),
        'textured_triangles': textured, 'flat_triangles': len(mesh) - textured,
        'clips': clips, 'resolved': used, 'missing': missing, 'files': sorted(files),
        'materials': materials,
        'bounds': [low, high], 'preview': [triangle[0] for triangle in mesh[::step]],
    }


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
    if suffix not in FORMATS or name not in files:
        raise ValueError('Choose a supported mesh, Minecraft model, or image.')
    is_image = suffix in IMAGE_FORMATS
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
                geometry = light_mesh(orient(geometry, options.get('axis', 'y')), options.get('light', 0))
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
        if self.path == '/api/health':
            self.json_response(200, {'app': 'DemakeIt Studio'})
            return
        routes = {
            '/': ('ui/index.html', 'text/html; charset=utf-8'),
            '/studio.css': ('ui/studio.css', 'text/css; charset=utf-8'),
            '/studio.js': ('ui/studio.js', 'text/javascript; charset=utf-8'),
            '/studio-tools.js': ('ui/studio-tools.js', 'text/javascript; charset=utf-8'),
            '/sample.obj': ('examples/cube.obj', 'text/plain; charset=utf-8'),
        }
        if self.path not in routes:
            self.send_error(404)
            return
        filename, content_type = routes[self.path]
        self.respond(200, (ROOT / filename).read_bytes(), content_type)

    def do_POST(self):
        if self.path not in {'/api/bake', '/api/archive', '/api/inspect', '/api/cancel'}:
            self.send_error(404)
            return
        origin = self.headers.get('Origin')
        allowed = {f'http://127.0.0.1:{self.server.server_port}',
                   f'http://localhost:{self.server.server_port}'}
        if origin and origin not in allowed:
            self.json_response(403, {'error': 'Open Studio from its local address.'})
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
            if self.path == '/api/inspect':
                if model not in files:
                    raise ValueError('Select an asset to inspect.')
                with BAKE_LOCK:
                    report = inspect_asset(model, files)
                self.json_response(200, report)
                return
            box = tuple(map(int, fields['box'].split(','))) if 'box' in fields else None
            options = json.loads(fields.get('options', '{}'))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='Open Studio in the default browser')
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
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'DemakeIt Studio: http://127.0.0.1:{server.server_port}', flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
