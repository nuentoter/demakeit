"""Import static Minecraft Java models from user-supplied JSON and textures."""
from io import BytesIO
import json
import math
from pathlib import PurePosixPath

from PIL import Image

FACES = {
    'north': ((1, 1, 0), (0, 1, 0), (0, 0, 0), (1, 0, 0)),
    'south': ((0, 1, 1), (1, 1, 1), (1, 0, 1), (0, 0, 1)),
    'west': ((0, 1, 0), (0, 1, 1), (0, 0, 1), (0, 0, 0)),
    'east': ((1, 1, 1), (1, 1, 0), (1, 0, 0), (1, 0, 1)),
    'up': ((0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)),
    'down': ((0, 0, 1), (1, 0, 1), (1, 0, 0), (0, 0, 0)),
}
QUAD_TRIANGLES = ((0, 1, 2), (0, 2, 3))


def resource_file(reference, directory, extension, files):
    namespace, separator, path = reference.partition(':')
    if not separator:
        namespace, path = 'minecraft', namespace
    full_path = f'assets/{namespace}/{directory}/{path}{extension}'
    matches = [name for name in files if name == full_path or name.endswith('/' + full_path)]
    if not matches:
        basename = PurePosixPath(path).name + extension
        matches = [name for name in files if PurePosixPath(name).name == basename]
    if len(matches) > 1:
        raise ValueError(f'Ambiguous Minecraft resource {reference}.')
    return matches[0] if matches else None


def read_model(name, files, parents=()):
    if name in parents or len(parents) >= 32:
        raise ValueError('Minecraft model parent chain is circular or too deep.')
    model = json.loads(files[name])
    if not isinstance(model, dict) or not any(key in model for key in ('elements', 'parent')):
        raise ValueError('Choose a Minecraft Java model JSON from models/block or models/item.')
    parent = model.get('parent', '').removeprefix('minecraft:')
    inherited = {}
    if parent in {'block/cube_all', 'block/cube', 'block/cube_column'}:
        references = {face: '#' + face for face in FACES}
        if parent == 'block/cube_all':
            references = dict.fromkeys(FACES, '#all')
        elif parent == 'block/cube_column':
            references = {face: '#end' if face in {'up', 'down'} else '#side' for face in FACES}
        inherited['elements'] = [{
            'from': [0, 0, 0], 'to': [16, 16, 16],
            'faces': {face: {'texture': ref} for face, ref in references.items()},
        }]
    elif parent in {'item/generated', 'item/handheld'}:
        inherited['generated'] = True
    elif parent and parent != 'block/block':
        companion = resource_file(model['parent'], 'models', '.json', files)
        if companion is None:
            if 'elements' not in model:
                raise ValueError(f'Add Minecraft parent model {PurePosixPath(parent).name}.json.')
        else:
            inherited = read_model(companion, files, (*parents, name))
    return {
        **inherited, **model,
        'textures': {**inherited.get('textures', {}), **model.get('textures', {})},
    }


def default_uv(face, point):
    x, y, z = point
    return {
        'north': (16 - x, 16 - y), 'south': (x, 16 - y),
        'west': (z, 16 - y), 'east': (16 - z, 16 - y),
        'up': (x, z), 'down': (x, 16 - z),
    }[face]


def rotate_point(point, rotation):
    if not rotation:
        return point
    axis = 'xyz'.index(rotation['axis'])
    angle = math.radians(rotation['angle'])
    origin = rotation['origin']
    cosine, sine = math.cos(angle), math.sin(angle)
    first, second = (axis + 1) % 3, (axis + 2) % 3
    result = list(point)
    u, v = point[first] - origin[first], point[second] - origin[second]
    scale = 1 / abs(cosine) if rotation.get('rescale') else 1
    result[first] = origin[first] + scale * (cosine * u - sine * v)
    result[second] = origin[second] + scale * (sine * u + cosine * v)
    return result


def load_minecraft(name, files):
    model = read_model(name, files)
    textures = {}

    def texture_for(reference):
        visited = set()
        while reference.startswith('#'):
            key = reference[1:]
            if key in visited or key not in model['textures']:
                raise ValueError(f'Unresolved Minecraft texture reference #{key}.')
            visited.add(key)
            reference = model['textures'][key]
        filename = resource_file(reference, 'textures', '.png', files)
        if filename is None:
            basename = PurePosixPath(reference.split(':', 1)[-1]).name
            raise ValueError(f'Add Minecraft texture {basename}.png.')
        if filename not in textures:
            with Image.open(BytesIO(files[filename]), formats=['PNG']) as image:
                if image.width * image.height > 16_777_216:
                    raise ValueError('Minecraft textures are limited to 16 megapixels.')
                textures[filename] = image.convert('RGBA')
        return textures[filename]

    elements = model.get('elements', [])
    if not elements and model.get('generated'):
        if any(key.startswith('layer') and key != 'layer0' for key in model['textures']):
            raise ValueError('Minecraft generated items currently support one texture layer.')
        elements = [{
            'from': [0, 0, 8], 'to': [16, 16, 8],
            'faces': {'south': {'texture': '#layer0'}},
        }]

    mesh = []
    for element in elements:
        bounds = (element['from'], element['to'])
        for face, spec in element['faces'].items():
            points = [tuple(bounds[edge][axis] for axis, edge in enumerate(corner))
                      for corner in FACES[face]]
            if 'uv' in spec:
                u0, v0, u1, v1 = spec['uv']
                uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            else:
                uv = [default_uv(face, point) for point in points]
            turn = spec.get('rotation', 0)
            if turn not in (0, 90, 180, 270):
                raise ValueError('Expected a Minecraft face rotation of 0, 90, 180, or 270.')
            steps = turn // 90 if face == 'down' else -turn // 90
            uv = [uv[(index + steps) % 4] for index in range(4)]
            uv = [(u / 16, 1 - v / 16) for u, v in uv]
            points = [rotate_point(point, element.get('rotation')) for point in points]
            texture = texture_for(spec['texture'])
            for indices in QUAD_TRIANGLES:
                mesh.append(([points[i] for i in indices], [uv[i] for i in indices],
                             (255, 255, 255, 255), texture))
    if not mesh:
        raise ValueError('Minecraft model contains no supported geometry.')
    return mesh
