import unittest
from demakeit import load_obj,bake

class TestBake(unittest.TestCase):
    def test_cube(self):
        v,f=load_obj('examples/cube.obj')
        frames=list(bake(v,f,32,8))
        self.assertEqual(len(frames),8)
        for im in frames:
            self.assertEqual(im.size,(32,32))
            self.assertIsNotNone(im.getbbox())
            self.assertEqual(im.getpixel((0,0)),(0,0,0,0))
