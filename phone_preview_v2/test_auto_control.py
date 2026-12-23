import unittest
from PIL import Image
from viewfinder import Settings
from auto_control import meter, next_controls


class AutoTest(unittest.TestCase):
    def test_meter(self):
        self.assertEqual(meter(Image.new("L",(64,48),220)),(220,0.0))
        self.assertEqual(meter(Image.new("L",(64,48),255)),(255,1.0))

    def test_all_toggle_combinations(self):
        for shutter in (False,True):
            for gain in (False,True):
                with self.subTest(shutter=shutter,gain=gain):
                    s=Settings(exposure=12.,gain=35,fps=24)
                    for p in (45,230):
                        cur=s
                        for _ in range(25):
                            cur=next_controls(cur,p,0,shutter,gain)
                        self.assertEqual(cur.exposure==s.exposure,not shutter)
                        self.assertEqual(cur.gain==s.gain,not gain)
                        self.assertLessEqual(cur.exposure,32)
                        self.assertLessEqual(cur.gain,100)
                        self.assertGreaterEqual(cur.gain,0)
                        self.assertEqual(cur.fps,s.fps)

    def test_dark_prefers_shutter_bright_prefers_lower_gain(self):
        s=Settings(exposure=12.,gain=25,fps=24)
        dark=next_controls(s,70,0,True,True)
        bright=next_controls(s,220,0,True,True)
        self.assertGreater(dark.exposure,s.exposure)
        self.assertEqual(dark.gain,s.gain)
        self.assertLess(bright.gain,s.gain)
        self.assertEqual(bright.exposure,s.exposure)

    def test_software_scene_settling(self):
        for sensitivity in (3.2, 38,77):
            s=Settings(exposure=12.,gain=0,fps=24)
            for _ in range(65):
                p=min(255,round(sensitivity*s.exposure*(1+s.gain/48)))
                s=next_controls(s,p,0,True,True)
            measured=sensitivity*s.exposure*(1+s.gain/48)
            self.assertGreaterEqual(measured,145)
            self.assertLessEqual(measured,195)


if __name__=="__main__":unittest.main()
