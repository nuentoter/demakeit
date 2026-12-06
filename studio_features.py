"""Sprite framing, styling, and portable exports for Studio."""
from collections import defaultdict
import json
import math

from PIL import Image, ImageChops, ImageColor, ImageFilter, ImageOps


def orient(mesh, axis):
    if axis == 'y':
        return mesh
    if axis not in ('x', 'z'):
        raise ValueError('Choose X, Y or Z up.')
    def point(p):
        return (p[1], p[0], -p[2]) if axis == 'x' else (p[0], p[2], -p[1])
    return [([point(p) for p in vertices], uv, color, texture)
            for vertices, uv, color, texture in mesh]


def bounds(meshes):
    low = [math.inf] * 3
    high = [-math.inf] * 3
    for mesh in meshes:
        for vertices, _, _, _ in mesh:
            for p in vertices:
                for axis, value in enumerate(p):
                    low[axis] = min(low[axis], value)
                    high[axis] = max(high[axis], value)
    if not all(map(math.isfinite, low + high)):
        raise ValueError('No finite mesh bounds.')
    return low, high


def light_mesh(mesh, strength):
    if not strength:
        return mesh
    lit = []
    for vertices, uv, color, texture in mesh:
        a, b, c = vertices
        ux, uy, uz = (b[i] - a[i] for i in range(3))
        vx, vy, vz = (c[i] - a[i] for i in range(3))
        nx, ny, nz = uy*vz - uz*vy, uz*vx - ux*vz, ux*vy - uy*vx
        normal = math.hypot(nx, ny, nz) or 1
        diffuse = abs((.36*nx + .87*ny + .33*nz) / normal)
        shade = 1 - strength * (.65 - .6 * diffuse)
        lit.append((vertices, uv, (*(round(channel * shade) for channel in color[:3]), color[3]), texture))
    return lit


def frame_mesh(meshes, size, ground=False, scale=None, pivot=None):
    low, high = bounds(meshes)
    center = [(a + b) / 2 for a, b in zip(low, high)]
    radius = math.dist(center, high) or 1
    density = scale or (size - 4) / (radius * 2)
    anchor = [size / 2, size * .8 if ground else size / 2]
    if ground:
        center[1] = low[1]
        if not scale:
            density = min(density, (anchor[1] - 2) / (math.dist(center, high) or 1))
    if pivot:
        anchor = [default if override is None else override for default, override in zip(anchor, pivot)]
    return center, density, anchor


def style_image(image, settings, mono=False):
    alpha = image.getchannel('A')
    color = image.convert('RGB')
    if mono:
        color = ImageOps.grayscale(color).convert('RGB')
    brightness = settings.get('brightness', 1)
    if brightness != 1:
        color = color.point([min(255, round(i * brightness)) for i in range(256)] * 3)
    palette = settings.get('palette', [])
    colors = settings.get('colors', 0)
    dither = Image.Dither.FLOYDSTEINBERG if settings.get('dither') else Image.Dither.NONE
    if palette:
        values = [ImageColor.getrgb(value) for value in palette]
        pal = Image.new('P', (1, 1))
        pal.putpalette([channel for rgb in values for channel in rgb] +
                       list(values[-1]) * (256 - len(values)))
        color = color.quantize(palette=pal, dither=dither).convert('RGB')
    elif colors:
        sample = color.quantize(colors=colors).getpalette()[:colors * 3]
        pal = Image.new('P', (1, 1))
        pal.putpalette(sample + sample[-3:] * (256 - colors))
        color = color.quantize(palette=pal, dither=dither).convert('RGB')
    color.putalpha(alpha)
    if settings.get('outline'):
        outline = Image.new('RGBA', image.size, '#202020')
        outline.putalpha(ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(3)), alpha))
        color = Image.alpha_composite(outline, color)
    return color


def aseprite_manifest(manifest):
    """Emit the common Aseprite JSON Hash sheet metadata format."""
    frames = {}
    for frame in manifest['frames']:
        x, y, w, h = frame['sheet_box']
        frames[frame['file']] = {
            'frame': dict(x=x, y=y, w=w, h=h),
            'rotated': False, 'trimmed': False,
            'spriteSourceSize': dict(x=0, y=0, w=w, h=h),
            'sourceSize': dict(w=w, h=h),
            'duration': frame.get('duration_ms', 100),
            'pivot': dict(x=frame['anchor'][0] / w, y=frame['anchor'][1] / h),
        }
    sheet = manifest['sheet']
    tags = []
    if manifest.get('clip'):
        directions = sorted({frame['azimuth'] for frame in manifest['frames']})
        per_direction = len(frames) // len(directions)
        for index, direction in enumerate(directions):
            tags.append({'name': f"{manifest['clip']} {direction:g}°",
                         'from': index * per_direction, 'to': (index + 1) * per_direction - 1,
                         'direction': 'forward'})
    return {'frames': frames, 'meta': {
        'app': 'DemakeIt', 'image': 'sheet.png', 'format': 'RGBA8888',
        'size': {'w': sheet['width'], 'h': sheet['height']}, 'scale': '1', 'frameTags': tags,
    }}


def godot_sprite_frames(manifest, texture_path):
    """Create a Godot 4 SpriteFrames resource referencing the exported sheet."""
    if not texture_path.startswith('res://') or not texture_path.lower().endswith('.png'):
        raise ValueError('Godot texture path must start with res:// and end in .png.')
    sections = ['[gd_resource type="SpriteFrames" load_steps=%d format=3]' % (len(manifest['frames']) + 2),
                f'[ext_resource type="Texture2D" path={json.dumps(texture_path)} id="1_sheet"]']
    animations = defaultdict(list)
    for index, frame in enumerate(manifest['frames']):
        name = f'Frame {index + 1}'
        if frame['azimuth'] is not None:
            name = f"{manifest.get('clip') or 'Direction'} {frame['azimuth']:g}°"
        x, y, w, h = frame['sheet_box']
        texture_id = f'Atlas_{index}'
        sections.append(f'[sub_resource type="AtlasTexture" id="{texture_id}"]\n'
                        f'atlas = ExtResource("1_sheet")\nregion = Rect2({x}, {y}, {w}, {h})')
        duration = frame.get('duration_ms', 100) / 1000
        animations[name].append(f'{{"duration": {duration}, "texture": SubResource("{texture_id}")}}')
    entries = [f'{{"frames": [{", ".join(frames)}], "loop": true, '
               f'"name": &{json.dumps(name, ensure_ascii=False)}, "speed": 1.0}}'
               for name, frames in animations.items()]
    sections.append('[resource]\nanimations = [' + ',\n'.join(entries) + ']')
    return '\n\n'.join(sections) + '\n'


def tiled_scene(objects, size, density):
    """Create a finite Tiled object map with a layer per source elevation."""
    layers = defaultdict(list)
    left = min(item['anchor'][0] for item in objects)
    top = min(item['anchor'][2] for item in objects)
    for index, item in enumerate(objects, 1):
        x, y, z = item['anchor']
        layers[round(y, 5)].append({
            'id': index, 'name': item['name'], 'gid': index,
            'x': (x - left) * density + size / 2, 'y': (z - top) * density + size / 2,
            'width': size, 'height': size, 'rotation': 0, 'visible': True,
            'properties': [{'name': 'elevation', 'type': 'float', 'value': y}],
        })
    width = max(item['x'] for items in layers.values() for item in items)
    height = max(item['y'] for items in layers.values() for item in items)
    return {
        'type': 'map', 'version': '1.10', 'orientation': 'orthogonal',
        'renderorder': 'right-down', 'infinite': False,
        'width': math.ceil(width / size + .5), 'height': math.ceil(height / size + .5),
        'tilewidth': size, 'tileheight': size,
        'nextlayerid': len(layers) + 1, 'nextobjectid': len(objects) + 1,
        'layers': [
            {'id': index, 'name': f'Elevation {height:g}', 'type': 'objectgroup',
             'draworder': 'topdown', 'opacity': 1, 'visible': True, 'objects': items}
            for index, (height, items) in enumerate(sorted(layers.items()), 1)
        ],
        'tilesets': [{'firstgid': 1, 'name': 'Baked objects', 'columns': 0,
                      'tilewidth': size, 'tileheight': size, 'tilecount': len(objects),
                      'objectalignment': 'center', 'tiles': [
                          {'id': index, 'image': item['file'], 'imagewidth': size, 'imageheight': size}
                          for index, item in enumerate(objects)]}],
    }
