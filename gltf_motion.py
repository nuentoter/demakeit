"""Sample glTF node and skin animation for static sprite frames."""
import base64
from copy import deepcopy
import json
import math
import struct

import numpy as np
from trimesh.transformations import quaternion_matrix

COMPONENTS = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
WIDTHS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def normalized(value):
    length = np.linalg.norm(value)
    if not length:
        raise ValueError('Invalid glTF animation quaternion.')
    return value / length


def sample(times, values, time, interpolation, quaternion):
    right = int(np.searchsorted(times, time, side='right'))
    cubic = interpolation == 'CUBICSPLINE'
    keys = values[1::3] if cubic else values
    if right == 0 or right == len(times):
        return keys[0 if right == 0 else -1]
    left = right - 1
    duration = times[right] - times[left]
    t = (time - times[left]) / duration
    first, second = keys[left], keys[right]
    if interpolation == 'STEP':
        return first
    if cubic:
        return ((2*t**3 - 3*t**2 + 1)*first + (t**3 - 2*t**2 + t)*values[left*3+2]*duration
                + (-2*t**3 + 3*t**2)*second + (t**3 - t**2)*values[right*3]*duration)
    if quaternion:
        cosine = float(np.dot(first, second))
        if cosine < 0:
            second, cosine = -second, -cosine
        if cosine < .9995:
            angle = math.acos(max(-1, min(1, cosine)))
            return (math.sin((1-t)*angle)*first + math.sin(t*angle)*second) / math.sin(angle)
    return first * (1 - t) + second * t


def local_matrix(node):
    if 'matrix' in node:
        return np.asarray(node['matrix']).reshape(4, 4).T
    x, y, z, w = node.get('rotation', (0, 0, 0, 1))
    matrix = quaternion_matrix((w, x, y, z))
    matrix[:3, :3] *= np.asarray(node.get('scale', (1, 1, 1)))
    matrix[:3, 3] = node.get('translation', (0, 0, 0))
    return matrix


class Motion:
    def __init__(self, source, file_type, resolver):
        self.file_type = file_type
        self.binary = b''
        self.resolver = resolver
        self.buffers = {}
        if file_type == 'glb':
            if source[:4] != b'glTF' or len(source) < 20:
                raise ValueError('Invalid GLB header.')
            length, kind = struct.unpack_from('<II', source, 12)
            if kind != 0x4E4F534A:
                raise ValueError('GLB is missing its JSON chunk.')
            self.document = json.loads(source[20:20 + length])
            if len(source) >= length + 28:
                self.binary = source[length + 28:]
        else:
            self.document = json.loads(source)
        self.clips = [clip.get('name') or f'Clip {index + 1}'
                      for index, clip in enumerate(self.document.get('animations', []))]

    def accessor(self, index):
        spec = self.document['accessors'][index]
        if 'sparse' in spec or 'bufferView' not in spec:
            raise ValueError('Sparse glTF accessors are unsupported for animation.')
        view = self.document['bufferViews'][spec['bufferView']]
        number = view['buffer']
        if number not in self.buffers:
            uri = self.document['buffers'][number].get('uri')
            if uri is None:
                self.buffers[number] = self.binary
            elif uri.startswith('data:'):
                self.buffers[number] = base64.b64decode(uri.split(',', 1)[1])
            else:
                self.buffers[number] = self.resolver.get(uri)
        dtype = np.dtype(COMPONENTS[spec['componentType']])
        width = WIDTHS[spec['type']]
        data = np.ndarray((spec['count'], width), dtype=dtype, buffer=self.buffers[number],
                          offset=view.get('byteOffset', 0) + spec.get('byteOffset', 0),
                          strides=(view.get('byteStride', dtype.itemsize * width), dtype.itemsize))
        if spec.get('normalized'):
            return np.maximum(-1, data.astype(float) / np.iinfo(dtype).max)
        return data

    def frames(self, index, fps, limit):
        if not 0 <= index < len(self.clips):
            raise ValueError('Select an animation clip listed in the import report.')
        animation = self.document['animations'][index]
        samplers = animation['samplers']
        channels = []
        for channel in animation['channels']:
            target = channel['target']
            path = target['path']
            if path not in ('translation', 'rotation', 'scale'):
                raise ValueError(f'Animation channel {path} is unsupported.')
            sampler = samplers[channel['sampler']]
            times = self.accessor(sampler['input']).ravel()
            values = self.accessor(sampler['output'])
            channels.append((target['node'], path, times, values, sampler.get('interpolation', 'LINEAR')))
        if not channels:
            raise ValueError('The animation clip has no transform channels.')
        start = min(float(channel[2][0]) for channel in channels)
        end = max(float(channel[2][-1]) for channel in channels)
        count = max(1, math.ceil((end - start) * fps))
        if count > limit:
            raise ValueError(f'Clip produces {count} frames per direction. Lower FPS to fit the {limit}-frame limit.')
        for frame in range(count):
            document = deepcopy(self.document)
            document.pop('animations', None)
            for node_number, path, times, values, interpolation in channels:
                value = sample(times, values, start + frame / fps, interpolation, path == 'rotation')
                if path == 'rotation':
                    value = normalized(value)
                document['nodes'][node_number][path] = value.tolist()
            self.skin(document)
            yield self.encode(document)

    def skin(self, document):
        nodes = document.get('nodes', [])
        parents = {child: index for index, node in enumerate(nodes)
                   for child in node.get('children', [])}
        matrices = {}

        def world(index):
            if index not in matrices:
                matrix = local_matrix(nodes[index])
                if index in parents:
                    matrix = world(parents[index]) @ matrix
                matrices[index] = matrix
            return matrices[index]

        for index, node in enumerate(nodes):
            if 'skin' not in node or 'mesh' not in node:
                continue
            skin = document['skins'][node.pop('skin')]
            joints = skin['joints']
            inverse = (self.accessor(skin['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)
                       if 'inverseBindMatrices' in skin else np.tile(np.eye(4), (len(joints), 1, 1)))
            joint_matrices = np.linalg.inv(world(index)) @ np.asarray([world(joint) for joint in joints]) @ inverse
            mesh = deepcopy(document['meshes'][node['mesh']])
            for primitive in mesh['primitives']:
                attrs = primitive['attributes']
                if 'JOINTS_1' in attrs:
                    raise ValueError('Animation supports up to four skin influences per vertex.')
                positions = self.accessor(attrs['POSITION'])
                indices = self.accessor(attrs['JOINTS_0'])
                weights = self.accessor(attrs['WEIGHTS_0'])
                points = np.column_stack((positions, np.ones(len(positions))))
                deformed = sum(
                    np.einsum('nij,nj->ni', joint_matrices[indices[:, i]], points) * weights[:, i:i+1]
                    for i in range(indices.shape[1])
                )
                attrs['POSITION'] = self.append_positions(document, deformed[:, :3])
                attrs.pop('JOINTS_0')
                attrs.pop('WEIGHTS_0')
            node['mesh'] = len(document['meshes'])
            document['meshes'].append(mesh)

    @staticmethod
    def append_positions(document, positions):
        data = positions.astype('<f4').tobytes()
        buffers, views, accessors = (document.setdefault(key, []) for key in ('buffers', 'bufferViews', 'accessors'))
        views.append({'buffer': len(buffers), 'byteLength': len(data)})
        buffers.append({'uri': 'data:application/octet-stream;base64,' + base64.b64encode(data).decode(),
                        'byteLength': len(data)})
        accessors.append({'bufferView': len(views)-1, 'componentType': 5126, 'type': 'VEC3',
                          'count': len(positions), 'min': positions.min(axis=0).tolist(),
                          'max': positions.max(axis=0).tolist()})
        return len(accessors)-1

    def encode(self, document):
        data = json.dumps(document, separators=(',', ':')).encode()
        if self.file_type == 'gltf':
            return data
        data += b' ' * (-len(data) % 4)
        body = struct.pack('<II', len(data), 0x4E4F534A) + data
        if self.binary:
            body += struct.pack('<II', len(self.binary), 0x004E4942) + self.binary
        return struct.pack('<4sII', b'glTF', 2, len(body) + 12) + body
