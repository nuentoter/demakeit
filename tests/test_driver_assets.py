from collections import defaultdict
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from driver_assets import export_model, list_assets, packages
from textured import load_scene


def driver_archive():
    texture = BytesIO()
    Image.new('RGBA', (4, 4), (40, 80, 120, 255)).save(texture, format='DDS')
    package = bytearray(1536) + texture.getvalue()
    struct.pack_into('<17I', package, 0, 1, 7, 1, 128, 1, 512, 1, 590, 0, 0,
                     0, 1024, 3, 6, 800, 1, 768)
    struct.pack_into('<3f', package, 136, 1, 1, 1)
    struct.pack_into('<2I', package, 128 + 164, 512, 1)
    struct.pack_into('<I', package, 512, 590)
    struct.pack_into('<H', package, 512 + 68, 1)
    struct.pack_into('<6I', package, 590, 6, 0, 0, 3, 0, 0)
    struct.pack_into('<2H', package, 590 + 48, 0, 7)
    struct.pack_into('<4I', package, 768, 3, 180, 832, 60)
    struct.pack_into('<3H', package, 800, 0, 1, 2)
    for index, point in enumerate(((1, 0, 0), (-1, 0, 0), (0, 1, 0))):
        struct.pack_into('<3f', package, 832 + index * 60, *point)
    struct.pack_into('<4s17I', package, 1024, b'PCMP', 3, 1, 72, 1, 88, 1, 92,
                     0, 0, 0, 0, 1, 120, 1, 124, 512, 0)
    struct.pack_into('<2I', package, 1096, 88, 1)
    struct.pack_into('<I', package, 1112, 92)
    struct.pack_into('<2I', package, 1124, 120, 1)
    struct.pack_into('<I', package, 1144, 124)
    struct.pack_into('<8I', package, 1148, 17, 18, 0, 0, 0, 0, 0, 0)
    return (struct.pack('<4sIII', b'CHNK', len(package) + 32, 1, 3) +
            struct.pack('<4sIII', b'MDXN', 32, 1, len(package)) + package)


class DriverAssetsTests(unittest.TestCase):
    def test_chunk_inventory_and_textured_static_export(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.sp'
            path.write_bytes(driver_archive())
            sources = list(packages(path))
            model, texture = list_assets('fixture.sp', sources)
            self.assertTrue(model.path.endswith('/model.glb'))
            self.assertEqual(texture.metadata()['metadata']['width'], 4)
            with Image.open(BytesIO(texture.image_bytes())) as image:
                self.assertEqual(image.getpixel((0, 0)), (40, 80, 120, 255))
            dependencies = defaultdict(list, {7: sources})
            mesh = load_scene(BytesIO(export_model(model, dependencies)), file_type='glb')
            self.assertEqual(len(mesh), 1)
            self.assertEqual(max(point[1] for point in mesh[0][0]), 1)
            self.assertEqual(mesh[0][3].getpixel((0, 0)), (40, 80, 120, 255))

    def test_bad_chunk_is_not_indexed_as_a_game_archive(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'unrelated.sp'
            path.write_bytes(b'CHNK' + b'\0' * 32)
            self.assertEqual(list(packages(path)), [])
