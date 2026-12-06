import base64
from io import BytesIO
import json
import unittest
from zipfile import ZipFile

import numpy as np
from PIL import Image
import trimesh

from gltf_motion import Motion
from studio import bake_asset, inspect_asset


def animated_model(skinned):
    accessors, views, buffers = [], [], []

    def accessor(data, dtype, component, shape):
        raw = np.asarray(data, dtype=dtype)
        views.append({'buffer': len(buffers), 'byteLength': raw.nbytes})
        buffers.append({
            'uri': 'data:application/octet-stream;base64,' + base64.b64encode(raw.tobytes()).decode(),
            'byteLength': raw.nbytes,
        })
        accessors.append({'bufferView': len(views)-1, 'componentType': component,
                          'count': len(raw), 'type': shape, 'min': raw.min(axis=0).tolist(),
                          'max': raw.max(axis=0).tolist()})
        if shape == 'SCALAR':
            accessors[-1].update(min=[float(raw.min())], max=[float(raw.max())])
        return len(accessors)-1

    attributes = {'POSITION': accessor([[-1, -1, 0], [1, -1, 0], [0, 1, 0]], '<f4', 5126, 'VEC3')}
    nodes = [{'mesh': 0}]
    if skinned:
        nodes[0]['skin'] = 0
        nodes.append({'name': 'Joint'})
        attributes['JOINTS_0'] = accessor([[0, 0, 0, 0]]*3, 'u1', 5121, 'VEC4')
        attributes['WEIGHTS_0'] = accessor([[1, 0, 0, 0]]*3, '<f4', 5126, 'VEC4')
    times = accessor([0, 1], '<f4', 5126, 'SCALAR')
    offsets = accessor([[0, 0, 0], [2, 0, 0]], '<f4', 5126, 'VEC3')
    document = {
        'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': list(range(len(nodes)))}],
        'nodes': nodes, 'meshes': [{'primitives': [{'attributes': attributes}]}],
        'buffers': buffers, 'bufferViews': views, 'accessors': accessors,
        'animations': [{'name': 'Move', 'samplers': [{'input': times, 'output': offsets}],
                        'channels': [{'sampler': 0, 'target': {'node': int(skinned), 'path': 'translation'}}]}],
    }
    if skinned:
        document['skins'] = [{'joints': [1]}]
    return json.dumps(document).encode()


class StudioPipelineTests(unittest.TestCase):
    def test_composed_scene_keeps_model_offsets_and_checked_textures(self):
        geometry = trimesh.creation.box().export(file_type='glb')
        texture = BytesIO()
        Image.new('RGBA', (16, 16), '#ae2040').save(texture, format='PNG')
        files = {'a.glb': geometry, 'b.glb': geometry, 'texture.png': texture.getvalue()}
        parts = [{'path': 'a.glb', 'offset': [0, 0, 0]},
                 {'path': 'b.glb', 'offset': [3, 2, 1]},
                 {'path': 'texture.png', 'offset': [0, 0, 2]}]
        options = {'composition': parts}
        report = inspect_asset('sprite-scene.glb', files, options)
        self.assertEqual(report['triangles'], 26)
        self.assertEqual(report['textured_triangles'], 2)
        self.assertEqual(report['bounds'][1], [3.5, 2.5, 2])
        result = bake_asset('sprite-scene.glb', files, 'isometric', 32, 4, options=options)
        self.assertEqual(len(result['frames']), 4)
        self.assertEqual(result['composition'], parts)

    def test_glb_and_gltf_sample_rigid_and_skinned_motion_with_fixed_anchor(self):
        for skinned in (False, True):
            source = animated_model(skinned)
            motion = Motion(source, 'gltf', None)
            motion.file_type = 'glb'
            for extension, data in [('gltf', source), ('glb', motion.encode(motion.document))]:
                with self.subTest(extension=extension, skinned=skinned):
                    name = 'motion.' + extension
                    files = {name: data}
                    self.assertEqual(inspect_asset(name, files)['clips'], ['Move'])
                    result = bake_asset(name, files, 'side', 64, 1,
                                        options={'clip': 0, 'fps': 4, 'ground': True, 'aseprite': True,
                                                 'anchor_x': 30, 'anchor_y': 50})
                    self.assertEqual(len(result['frames']), 4)
                    self.assertEqual([frame['duration_ms'] for frame in result['frames']], [250]*4)
                    self.assertEqual({tuple(frame['anchor']) for frame in result['frames']}, {(30, 50)})
                    boxes = []
                    for frame in result['frames']:
                        with Image.open(BytesIO(base64.b64decode(frame['png']))) as image:
                            boxes.append(image.getbbox())
                    self.assertTrue(all(a[0] < b[0] for a, b in zip(boxes, boxes[1:])))
                    with ZipFile(BytesIO(base64.b64decode(result['zip']))) as bundle:
                        output = json.loads(bundle.read('aseprite.json'))
                        self.assertEqual(output['meta']['frameTags'][0]['to'], 3)

    def test_atlas_grid_and_styled_comparison(self):
        image = Image.new('RGBA', (32, 16), '#aa0022')
        image.paste('#1050aa', (16, 0, 32, 16))
        buffer = BytesIO()
        image.save(buffer, format='PNG')
        result = bake_asset('grid.png', {'grid.png': buffer.getvalue()}, 'original', 32, 1,
                            options={'grid': [16, 16], 'palette': ['#ffffff'], 'compare': True})
        self.assertEqual([frame['source_box'] for frame in result['frames']],
                         [(0, 0, 16, 16), (16, 0, 16, 16)])
        with Image.open(BytesIO(base64.b64decode(result['original']))) as original:
            self.assertEqual(original.getpixel((0, 0)), (170, 0, 34, 255))
        with Image.open(BytesIO(base64.b64decode(result['frames'][0]['png']))) as styled:
            self.assertEqual(styled.getpixel((0, 0)), (255, 255, 255, 255))

    def test_tiled_map_preserves_instances_and_elevation(self):
        scene = trimesh.Scene()
        for name, position in [('floor', (0, 0, 0)), ('upper', (0, 3, 0)), ('side', (4, 0, 2))]:
            scene.add_geometry(trimesh.creation.box(), node_name=name,
                               transform=trimesh.transformations.translation_matrix(position))
        result = bake_asset('scene.glb', {'scene.glb': scene.export(file_type='glb')}, 'top', 64, 1,
                            options={'scene': True, 'scale': 10})
        with ZipFile(BytesIO(base64.b64decode(result['zip']))) as bundle:
            exported = json.loads(bundle.read('scene.tmj'))
            objects = {obj['name']: obj for layer in exported['layers'] for obj in layer['objects']}
            self.assertEqual(len(exported['layers']), 2)
            self.assertEqual(objects['upper']['x'], objects['floor']['x'])
            self.assertEqual(objects['side']['x'] - objects['floor']['x'], 40)
            self.assertEqual(objects['side']['y'] - objects['floor']['y'], 20)
            self.assertEqual(len(exported['tilesets'][0]['tiles']), 3)
