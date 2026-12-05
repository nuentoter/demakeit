import unittest,struct,tempfile
from pathlib import Path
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
