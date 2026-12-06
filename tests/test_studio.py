from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

from PIL import Image
import trimesh

from studio import archive_assets, bake_asset


class StudioExportTests(unittest.TestCase):
    def test_nested_zip_passes_material_and_texture_to_obj(self):
        texture = BytesIO()
        color = (23, 126, 89, 255)
        Image.new('RGBA', (2, 2), color).save(texture, format='PNG')
        package = BytesIO()
        name = 'kit/models/model.obj'
        with ZipFile(package, 'w') as archive:
            archive.writestr(name, '\n'.join([
                'mtllib model.mtl', 'v -1 -1 0', 'v 1 -1 0', 'v 0 1 0',
                'vt 0 0', 'vt 1 0', 'vt 0.5 1', 'usemtl body', 'f 1/1 2/2 3/3',
            ]))
            archive.writestr('kit/models/model.mtl', 'newmtl body\nKd 1 1 1\nmap_Kd ../textures/body.png\n')
            archive.writestr('kit/textures/body.png', texture.getvalue())
        data = package.getvalue()
        self.assertEqual(archive_assets(data), [name, 'kit/textures/body.png'])
        result = bake_asset(name, archive_assets(data, name), 'side', 32, 1)
        with Image.open(BytesIO(b64decode(result['frames'][0]['png']))) as sprite:
            self.assertEqual(sprite.getpixel((16, 16)), color)

    def test_zip_rejects_paths_outside_archive(self):
        package = BytesIO()
        with ZipFile(package, 'w') as archive:
            archive.writestr('../outside.obj', '')
        with self.assertRaisesRegex(ValueError, 'unsafe member path'):
            archive_assets(package.getvalue())

    def test_additional_mesh_and_image_formats(self):
        mesh = trimesh.creation.box()
        for extension in ('ply', 'stl', 'off'):
            with self.subTest(extension=extension):
                name = f'box.{extension}'
                data = mesh.export(file_type=extension)
                if isinstance(data, str):
                    data = data.encode()
                result = bake_asset(name, {name: data}, 'isometric', 32, 1)
                self.assertEqual(result['triangles'], 12)
        for extension, format_name in [('jpg', 'JPEG'), ('bmp', 'BMP'), ('tga', 'TGA'), ('webp', 'WEBP')]:
            with self.subTest(extension=extension):
                name = f'icon.{extension}'
                data = BytesIO()
                Image.new('RGB', (8, 8), (64, 128, 192)).save(data, format=format_name)
                result = bake_asset(name, {name: data.getvalue()}, 'original', 32, 1)
                self.assertEqual(len(result['frames']), 1)

    def test_minecraft_parent_and_texture_resolve_from_uploads(self):
        texture = BytesIO()
        color = (48, 89, 170, 255)
        Image.new('RGBA', (16, 16), color).save(texture, format='PNG')
        files = {
            'model.json': b'{"parent":"example:block/base","textures":{"all":"example:block/check"}}',
            'base.json': b'{"parent":"minecraft:block/cube_all"}',
            'check.png': texture.getvalue(),
        }
        result = bake_asset('model.json', files, 'isometric', 32, 1)
        self.assertEqual(result['triangles'], 12)
        with Image.open(BytesIO(b64decode(result['frames'][0]['png']))) as sprite:
            self.assertEqual(sprite.getpixel((16, 16)), color)
        del files['check.png']
        with self.assertRaisesRegex(ValueError, 'Add Minecraft texture check.png'):
            bake_asset('model.json', files, 'isometric', 32, 1)

    def test_atlas_crop_preserves_color_and_alpha(self):
        atlas = Image.new('RGBA', (64, 32), (255, 0, 0, 255))
        atlas.paste((31, 92, 145, 128), (32, 0, 64, 32))
        source = BytesIO()
        atlas.save(source, format='PNG')
        files = {'atlas.png': source.getvalue()}
        result = bake_asset('atlas.png', files, 'original', 32, 1, (32, 0, 32, 32))
        with Image.open(BytesIO(b64decode(result['frames'][0]['png']))) as sprite:
            self.assertEqual(sprite.getpixel((0, 0)), (31, 92, 145, 128))
        self.assertEqual(result['source_box'], (32, 0, 32, 32))
        with self.assertRaisesRegex(ValueError, 'must fit'):
            bake_asset('atlas.png', files, 'original', 32, 1, (33, 0, 32, 32))

    def test_sprite_sheet_matches_direction_frames(self):
        cube = Path(__file__).resolve().parents[1] / 'examples' / 'cube.obj'
        result = bake_asset(cube.name, {cube.name: cube.read_bytes()}, 'isometric', 32, 8)
        with ZipFile(BytesIO(b64decode(result['zip']))) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            with Image.open(BytesIO(archive.read('sheet.png'))) as sheet:
                self.assertEqual(sheet.size, (128, 64))
                for frame in manifest['frames']:
                    x, y, w, h = frame['sheet_box']
                    with Image.open(BytesIO(archive.read(frame['file']))) as sprite:
                        self.assertEqual(sheet.crop((x, y, x + w, y + h)).tobytes(), sprite.tobytes())
