from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image

from viewfinder import USB3VisionCamera, camera_temperature, oled_pixels, pi_temperature


class FakeNode:
    def __init__(self,value):
        self.value=value
    def is_feature_available(self,name):
        if name != "DeviceTemperature":raise AssertionError(name)
        return True
    def get_float(self,name):
        if name != "DeviceTemperature":raise AssertionError(name)
        return self.value
    def get_string(self,name):
        if name != "DeviceTemperatureSelector":raise AssertionError(name)
        return "Sensor"


class HealthDisplayTest(unittest.TestCase):
    def test_pi_only_typed_zone_no_other_sensor_guess(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            def f(name,kind,temp):
                z=p/name;z.mkdir()
                (z/"type").write_text(kind)
                (z/"temp").write_text(temp)
            f("thermal_zone0","gpu-thermal","32100")
            self.assertEqual(pi_temperature(p),(None,None))
            f("thermal_zone2","soc_thermal","41200")
            self.assertEqual(pi_temperature(p),(41.2,"soc_thermal"))
            f("thermal_zone3","cpu-thermal","52329")
            self.assertEqual(pi_temperature(p),(52.3,"cpu-thermal"))
            (p/"thermal_zone3"/"temp").write_text("unavailable")
            self.assertEqual(pi_temperature(p),(41.2,"soc_thermal"))

    def test_generic_camera_no_guess_and_typed_read_only(self):
        self.assertEqual(camera_temperature(object()),(None,None))
        cam=object.__new__(USB3VisionCamera);cam.camera=FakeNode(51.24)
        self.assertEqual(camera_temperature(cam),(51.2,"DeviceTemperature:Sensor"))
        cam.camera=FakeNode(float("nan"))
        self.assertEqual(camera_temperature(cam),(None,None))

    def test_small_oled_letters_keep_optical_marks(self):
        im=Image.new("L",(128,64),95)
        unknown=oled_pixels(im)
        known=oled_pixels(im,51,62)
        self.assertEqual(len(known),1024)
        def bit(p,x,y):return (p[(y//8)*128+x] >> (y%8))&1
        self.assertTrue(bit(known,53,23))
        self.assertTrue(bit(known,2,58))
        self.assertTrue(bit(known,2,62))
        self.assertFalse(bit(known,3,60))
        self.assertEqual(known[:896],unknown[:896])
        self.assertNotEqual(known[896:],unknown[896:])
        self.assertTrue(all(b==0 for b in oled_pixels(None,51,62)[:896]))


if __name__=="__main__":unittest.main()
