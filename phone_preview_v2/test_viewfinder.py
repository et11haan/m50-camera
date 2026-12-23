import unittest
from PIL import Image, ImageDraw
from viewfinder import oled_pixels, render, valid_settings, Settings


class ViewfinderTest(unittest.TestCase):
    def test_display_size_and_warnings(self):
        im = Image.new("L", (128, 64), 128)
        d = ImageDraw.Draw(im)
        d.rectangle((6,6,10,10),fill=255)
        d.rectangle((18,6,22,10),fill=0)
        p = oled_pixels(im)
        self.assertEqual(len(p),1024)
        bit = lambda x,y: (p[(y//8)*128+x] >> (y%8)) & 1
        self.assertTrue(bit(8,8))       # X crosses center
        self.assertFalse(bit(20,8))    # Ring has no center
        self.assertTrue(bit(20,6))
        self.assertTrue(bit(53,23))   # focus box

    def test_preview_modes(self):
        im = Image.new("L",(120,80),255)
        self.assertEqual(render(im,640,"clean").size,(640,427))
        self.assertEqual(render(im,640,"clean").mode,"L")
        self.assertEqual(render(im,640,"exposure").mode,"RGB")

    def test_reject_nonfinite_controls(self):
        for v in (float("nan"),float("inf"),-1,1000):
            with self.subTest(v=v):
                with self.assertRaises(ValueError):
                    valid_settings({"exposure":v},Settings())
        self.assertEqual(valid_settings({"exposure":18},Settings()).exposure,18)


if __name__=="__main__":
    unittest.main()
