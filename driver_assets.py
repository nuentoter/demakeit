"""Read PC Driver: Parallel Lines CHNK, MDXN and PCMP assets."""
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import struct

from PIL import Image

CONTAINERS = {'.sp', '.d4c', '.pkg'}
HEADER = struct.Struct('<17I')
MAX_PACKAGE = 96 * 1024 * 1024
MAX_TRIANGLES = 300_000
TEXTURE_LIMIT = 16_777_216


def read_at(stream, offset, size):
    stream.seek(offset)
    data = stream.read(size)
    if len(data) != size:
        raise ValueError('Truncated Driver data.')
    return data


def chunks(stream, start, length, route=()):
    if length < 16 or len(route) >= 10:
        return
    magic, size, count, version = struct.unpack('<4sIII', read_at(stream, start, 16))
    if magic != b'CHNK' or version != 3 or not 16 + count * 16 <= size <= length or count > 150_000:
        return
    table = read_at(stream, start + 16, count * 16)
    for index, (tag, offset, _, extent) in enumerate(struct.iter_unpack('<4sIII', table)):
        if not 16 + len(table) <= offset <= size or extent > size - offset:
            continue
        child = (*route, (tag, index))
        if tag in {b'MDXN', b'UPVH'}:
            yield start + offset, extent, child
        elif extent >= 16 and read_at(stream, start + offset, 4) == b'CHNK':
            yield from chunks(stream, start + offset, extent, child)


@dataclass(frozen=True)
class DriverTexture:
    offset: int
    size: int
    width: int
    height: int
    name: str


@dataclass(frozen=True)
class DriverPackage:
    path: Path
    offset: int
    extent: int
    route: tuple
    header: tuple
    textures: dict = field(compare=False, hash=False)
    model_indices: tuple = ()
    part_names: dict = field(default_factory=dict, compare=False, hash=False)
    hierarchy: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def uid(self):
        return self.header[1]

    @property
    def model_count(self):
        return self.header[2]

    @property
    def name(self):
        tag, index = self.route[0]
        prefix = {b'VEHC': 'vehicle', b'CHAC': 'character', b'GEGR': 'city-global',
                  b'GESR': 'city-sector'}.get(tag, 'package')
        return f'{prefix}-{index:03d}-{self.uid:04x}-{self.offset:08x}'


def texture_directory(stream, offset, extent, header):
    material = header[11]
    if not 0 < material <= extent - 72:
        return {}
    fields = struct.unpack('<18I', read_at(stream, offset + material, 72))
    if fields[0] != int.from_bytes(b'PCMP', 'little') or fields[1] != 3:
        return {}
    count, table, relative, data_size = fields[14:18]
    base = header[10] if data_size else material + relative
    if not count or count > 20_000 or not 0 < material + table <= extent - count * 32 or not 0 < base < extent:
        return {}
    values = struct.iter_unpack('<8I', read_at(stream, offset + material + table, count * 32))
    records = [(uid, handle, base + start, size) for uid, handle, _, _, start, size, _, _ in values
               if base + start <= extent - 128]
    boundaries = sorted({start for _, _, start, _ in records} | {extent})
    end_at = dict(zip(boundaries, boundaries[1:]))
    textures = {}
    for uid, handle, start, size in records:
        header_bytes = read_at(stream, offset + start, 20)
        if header_bytes[:8] != b'DDS \x7c\0\0\0':
            continue
        height, width = struct.unpack_from('<II', header_bytes, 12)
        if not 0 < width * height <= TEXTURE_LIMIT:
            continue
        end = end_at[start]
        if size >= 128:
            end = min(end, start + size)
        textures[start - base] = DriverTexture(offset + start, end - start, width, height,
                                                f'{uid:08x}-{handle:08x}-{start:08x}')
    return textures


def vehicle_parts(stream, offset, extent, model_count):
    slots = {
        4: 'hood', 5: 'trunk', 31: 'front-left-door', 32: 'front-right-door',
        33: 'left-fender', 34: 'right-fender', 35: 'front-bumper', 36: 'rear-bumper',
        37: 'body-front', 38: 'body-middle', 39: 'body-rear',
        40: 'left-mirror', 41: 'right-mirror', 54: 'rear-left-door', 55: 'rear-right-door',
    }
    if extent < 48:
        return {}, {}
    header = read_at(stream, offset, 48)
    kind, count = struct.unpack_from('<2I', header, 12)
    if kind != 6 or not 0 < count <= min(512, (extent - 48) // 32):
        return {}, {}
    marker_count, moving_count, damage_count, instance_count = struct.unpack_from('<4H', header, 32)
    table = read_at(stream, offset + 48, count * 32)
    points = [(record[18], *struct.unpack_from('<2H', record), *struct.unpack_from('<2h', record, 22))
              for record in (table[i:i+32] for i in range(0, len(table), 32)) if record[18] != 255]
    first = min((point[0] for point in points), default=0)
    if any(point[0] - first >= model_count for point in points):
        return {}, {}
    marker_offset = 48 + count * 32 + moving_count * 32 + damage_count * 80
    markers = []
    if marker_offset + marker_count * 32 <= extent and marker_count <= 512:
        marker_table = read_at(stream, offset + marker_offset, marker_count * 32)
        markers = [struct.unpack_from('<3f', marker_table, index * 32) for index in range(marker_count)]
    names = {}
    parts = []
    for model, kind, slot, marker, moving in points:
        label = 'wheel' if kind == 2 else slots.get(slot)
        if label:
            names.setdefault(model - first, label)
        point = {'model_index': model - first, 'role': label or 'part', 'slot_id': slot}
        if 0 <= marker < len(markers) and all(math.isfinite(value) for value in markers[marker]):
            point['mount_xyz_game_units'] = markers[marker]
        if 0 <= moving < moving_count:
            point['moving_part_index'] = moving
        parts.append(point)
    return names, {'mounts': parts, 'moving_parts': moving_count,
                   'damage_transforms': damage_count, 'instance_transforms': instance_count}


def packages(path, check=None):
    length = path.stat().st_size
    with path.open('rb') as stream:
        records = list(chunks(stream, 0, length))
        hierarchies = {route[:-1]: (offset, extent) for offset, extent, route in records
                       if route[-1][0] == b'UPVH'}
        for offset, extent, route in records:
            if check:
                check()
            if route[-1][0] != b'MDXN' or not HEADER.size <= extent <= MAX_PACKAGE:
                continue
            header = HEADER.unpack(read_at(stream, offset, HEADER.size))
            if header[0] != 1:
                continue
            count, models = header[2:4]
            indices = ()
            if header[15] and 0 < count <= 10_000 and models + count * 332 <= extent:
                table = read_at(stream, offset + models, count * 332)
                indices = tuple(index for index in range(count) if
                                any(struct.unpack_from('<I', table, index * 332 + 168 + lod * 24)[0]
                                    for lod in range(5)))
            hierarchy = hierarchies.get(route[:-1])
            parts, report = vehicle_parts(stream, *hierarchy, count) if hierarchy else ({}, {})
            yield DriverPackage(path, offset, extent, route, header,
                                texture_directory(stream, offset, extent, header), indices, parts, report)


def decode_texture(package, texture):
    with package.path.open('rb') as stream:
        data = read_at(stream, texture.offset, texture.size)
    with Image.open(BytesIO(data), formats=['DDS']) as image:
        return image.convert('RGBA')


@dataclass
class DriverAsset:
    path: str
    package: DriverPackage
    texture: DriverTexture | None = None
    model: int | None = None
    sidecar: bool = False

    @property
    def content_type(self):
        if self.sidecar:
            return 'application/json'
        return 'image/png' if self.texture else 'model/gltf-binary'

    def metadata(self):
        if self.sidecar:
            info = self.package.hierarchy
            notes = [f"{len(info['mounts'])} model references; {info['moving_parts']} moving parts; "
                     f"{info['damage_transforms']} damage transforms. Mounts are in game coordinates."]
            for entry in info['mounts']:
                point = entry.get('mount_xyz_game_units')
                if point is not None:
                    notes.append(f"Part {entry['model_index']:03d} ({entry['role']}, slot {entry['slot_id']:02x}): "
                                 + ', '.join(f'{value:.3f}' for value in point))
            data = {'type': 'Driver vehicle hierarchy', 'assembly': notes}
        elif self.texture:
            data = {'type': 'Driver PC texture', 'width': self.texture.width, 'height': self.texture.height}
        else:
            data = {'type': 'Driver PC static mesh', 'package': self.package.name}
        return {'path': self.path, 'size': 0, 'generated': True, 'metadata': data}

    def sidecar_bytes(self):
        return json.dumps(self.package.hierarchy, indent=2).encode()

    def image_bytes(self):
        buffer = BytesIO()
        decode_texture(self.package, self.texture).save(buffer, format='PNG')
        return buffer.getvalue()


def list_assets(relative, discovered):
    found = []
    for package in discovered:
        root = f'{relative}/{package.name}'
        if package.hierarchy:
            found.append(DriverAsset(f'{root}/vehicle-hierarchy.json', package, sidecar=True))
        if package.model_indices:
            first_tag = package.route[0][0]
            for index in package.model_indices:
                if first_tag == b'VEHC':
                    name = f'vehicle-part-{index:03d}'
                    if index in package.part_names:
                        name += f'-{package.part_names[index]}'
                else:
                    name = 'model' if package.model_count == 1 else f'model-{index:03d}'
                found.append(DriverAsset(f'{root}/{name}.glb', package, model=index))
        found.extend(DriverAsset(f'{root}/textures/{texture.name}.png', package, texture=texture)
                     for texture in package.textures.values())
    return found


def check_table(data, offset, count, length):
    if not 0 <= offset <= len(data) or not 0 <= count <= (len(data) - offset) // length:
        raise ValueError('Invalid Driver mesh or material table.')


def material_offsets(data, package):
    """Associate material slots with the first available texture of their first layer."""
    offset = package.header[11]
    if not package.textures or offset <= 0:
        return {}
    fields = struct.unpack_from('<18I', data, offset)
    count, layout = fields[2:4]
    check_table(data, offset + layout, count, 16)
    result = {}
    for index in range(count):
        substance_ref, substance_count = struct.unpack_from('<2I', data, offset + layout + index * 16)
        if not substance_count:
            continue
        check_table(data, offset + substance_ref, 1, 4)
        substance, = struct.unpack_from('<I', data, offset + substance_ref)
        check_table(data, offset + substance, 1, 16)
        texture_ref, texture_count = struct.unpack_from('<2I', data, offset + substance + 8)
        if not texture_count:
            continue
        check_table(data, offset + texture_ref, 1, 4)
        texture_info, = struct.unpack_from('<I', data, offset + texture_ref)
        check_table(data, offset + texture_info, 1, 32)
        texture_start, = struct.unpack_from('<I', data, offset + texture_info + 16)
        if texture_start in package.textures:
            result[index] = package.textures[texture_start]
    return result


def mesh_parts(data, package, selected):
    import numpy as np

    (_, _, count, model_start, instance_count, instance_start, sub_count, sub_start,
     _, _, _, _, _, index_length, index_start, buffer_count, buffer_start) = package.header
    sub_size = 24 if (sub_start + sub_count * 56 + 127) // 128 * 128 > buffer_start else 56
    check_table(data, model_start, count, 332)
    check_table(data, instance_start, instance_count, 78)
    check_table(data, sub_start, sub_count, sub_size)
    check_table(data, index_start, index_length, 1)
    check_table(data, buffer_start, buffer_count, 32)
    indices = np.frombuffer(data, '<u2', index_length // 2, index_start)
    total = 0
    for number in range(count) if selected is None else [selected]:
        model_at = model_start + number * 332
        scale = struct.unpack_from('<3f', data, model_at + 8)
        b_index, b_type = struct.unpack_from('<hh', data, model_at + 24)
        if not 0 <= b_index < buffer_count or not all(math.isfinite(value) for value in scale):
            continue
        vertex_count, _, vertex_start, stride = struct.unpack_from('<4I', data, buffer_start + b_index * 32)
        position_at, uv_at = (68, 60) if b_type == 8 else (0, 24)
        if stride < max(position_at + 12, uv_at + 8) or not vertex_count:
            continue
        check_table(data, vertex_start, vertex_count, stride)
        positions = np.ndarray((vertex_count, 3), '<f4', data, vertex_start + position_at, (stride, 4))
        tex_coords = np.ndarray((vertex_count, 2), '<f4', data, vertex_start + uv_at, (stride, 4))
        for level in range(5):
            at = model_at + 164 + level * 24
            first, instances = struct.unpack_from('<2I', data, at)
            if instances:
                break
        else:
            continue
        if first < instance_start or (first - instance_start) % 78 or first + instances * 78 > instance_start + instance_count * 78:
            raise ValueError('Invalid Driver model instance range.')
        for instance_at in range(first, first + instances * 78, 78):
            sub_at, = struct.unpack_from('<I', data, instance_at)
            parts, transformed = struct.unpack_from('<HH', data, instance_at + 68)
            if not parts:
                continue
            if sub_at < sub_start or (sub_at - sub_start) % sub_size or sub_at + parts * sub_size > sub_start + sub_count * sub_size:
                raise ValueError('Invalid Driver mesh part range.')
            for part_at in range(sub_at, sub_at + parts * sub_size, sub_size):
                if sub_size == 24:
                    used, start, primitive = struct.unpack_from('<3I', data, part_at)
                    handle, uid = struct.unpack_from('<2H', data, part_at + 20)
                else:
                    primitive, vertex_base, _, used, start, face_count = struct.unpack_from('<6I', data, part_at)
                    handle, uid = struct.unpack_from('<2H', data, part_at + 48)
                if primitive == 6:
                    # PC MDXN fan records store alternating strip indices with degenerate joins.
                    start //= 2
                    if used < 3 or start + used > len(indices):
                        continue
                    stream = indices[start:start + used]
                    faces = np.column_stack((stream[:-2], stream[1:-1], stream[2:])).astype(np.int32)
                    faces[1::2] = faces[1::2, ::-1]
                elif primitive == 4 and sub_size == 56 and start + face_count * 3 <= len(indices):
                    faces = indices[start:start + face_count * 3].astype(np.int32).reshape(-1, 3) + vertex_base
                else:
                    continue
                faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 0] != faces[:, 2]) &
                              (faces[:, 1] != faces[:, 2]) & (faces.max(axis=1) < vertex_count)]
                if not len(faces):
                    continue
                total += len(faces)
                if total > MAX_TRIANGLES:
                    raise ValueError('This Driver model exceeds the 300,000 triangle limit.')
                used_vertices, remap = np.unique(faces, return_inverse=True)
                vertices = positions[used_vertices].astype(float) * scale
                vertices = vertices[:, [0, 2, 1]] * [-1, 1, 1]
                if transformed:
                    transform = np.asarray(struct.unpack_from('<16f', data, instance_at + 4)).reshape(4, 4)
                    vertices = vertices @ transform[:3, :3] + transform[3, :3]
                vertices = vertices[:, [0, 2, 1]] * [1, 1, -1]
                uv = tex_coords[used_vertices].astype(float)
                uv[:, 1] *= -1
                if not np.isfinite(vertices).all() or not np.isfinite(uv).all():
                    continue
                yield (uid, handle), vertices, remap.reshape(-1, 3), uv


def export_model(asset, lookup):
    import numpy as np
    import trimesh

    package = asset.package
    scene = trimesh.Scene()

    @lru_cache(maxsize=16)
    def slots(source):
        with source.path.open('rb') as stream:
            data = read_at(stream, source.offset, source.extent)
        return material_offsets(data, source)

    @lru_cache(maxsize=64)
    def material(uid, handle):
        sources = ([package] if uid in (package.uid, 0xFFFD) else lookup.get(uid, []))
        for source in sources:
            texture = slots(source).get(handle)
            if texture:
                try:
                    image = decode_texture(source, texture).convert('RGB')
                except (ValueError, OSError, NotImplementedError):
                    continue
                return trimesh.visual.material.PBRMaterial(
                    name=texture.name, baseColorTexture=image, baseColorFactor=[255]*4,
                    metallicFactor=0, roughnessFactor=1)
        return trimesh.visual.material.PBRMaterial(
            name=f'material-{uid:04x}-{handle:04x}', baseColorFactor=[190, 193, 201, 255],
            metallicFactor=0, roughnessFactor=1)

    with package.path.open('rb') as stream:
        data = read_at(stream, package.offset, package.extent)
    groups = defaultdict(list)
    for handles, vertices, faces, uv in mesh_parts(data, package, asset.model):
        groups[handles].append((vertices, faces, uv))
    if not groups:
        raise ValueError('No supported static triangles were found in this Driver model.')
    for (uid, handle), parts in groups.items():
        vertices, faces, uv = [], [], []
        index = 0
        for positions, triangles, coordinates in parts:
            vertices.append(positions)
            uv.append(coordinates)
            faces.append(triangles + index)
            index += len(positions)
        mesh = trimesh.Trimesh(vertices=np.concatenate(vertices), faces=np.concatenate(faces),
            visual=trimesh.visual.TextureVisuals(uv=np.concatenate(uv), material=material(uid, handle)),
            process=False)
        scene.add_geometry(mesh, geom_name=f'mesh-{uid:04x}-{handle:04x}')
    return scene.export(file_type='glb')
