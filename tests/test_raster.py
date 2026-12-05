import unittest
from PIL import Image
from raster import render

class RasterTests(unittest.TestCase):
    def test_depth_order(self):
        a=([(-1,-1,0),(1,-1,0),(0,1,0)],None,(255,0,0,255),None)
        b=([(-1,-1,1),(1,-1,1),(0,1,1)],None,(0,255,0,255),None)
        first=render([a,b],32,0,0)
        second=render([b,a],32,0,0)
        self.assertEqual(first.tobytes(),second.tobytes())
        self.assertEqual(first.getpixel((16,16)),(0,255,0,255))
    def test_texture(self):
        t=([(-1,-1,0),(1,-1,0),(0,1,0)],[(0,0),(1,0),(.5,1)],(255,255,255,255),Image.new("RGBA",(2,2),(10,20,30,255)))
        self.assertEqual(render([t],32,0,0).getpixel((16,16)),(10,20,30,255))
