import unittest,struct,tempfile
import json
from pathlib import Path
from PIL import Image
from demakeit import main
from vox import load_vox,triangles

class VoxTests(unittest.TestCase):
    def test_two_voxels(self):
        def chunk(tag,data): return tag+struct.pack('<II',len(data),0)+data
        body=chunk(b'XYZI',struct.pack('<I',2)+bytes([0,0,0,1,1,0,0,1]))+chunk(b'RGBA',bytes([255,0,0,255])*256)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.vox'
            p.write_bytes(b'VOX '+struct.pack('<I',150)+b'MAIN'+struct.pack('<II',0,len(body))+body)
            v=load_vox(p)
            self.assertEqual(len(v),2)
            self.assertEqual(len(triangles(v)),20)
            output = Path(d) / 'sprites'
            main(['sprite', str(p), str(output), '--size', '16', '--directions', '4'])
            manifest = json.loads((output / 'manifest.json').read_text())
            self.assertEqual([frame['azimuth'] for frame in manifest['frames']], [0, 90, 180, 270])
            for frame in manifest['frames']:
                with Image.open(output / frame['file']) as image:
                    self.assertEqual(image.size, (16, 16))
                    self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 0))
                    self.assertIn((255, 0, 0, 255), [color for _, color in image.getcolors()])
