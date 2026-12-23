from types import SimpleNamespace
import unittest
from viewfinder import read_gain_unit

class GainUnits(unittest.TestCase):
    def test_descriptor(self):
        mk=lambda unit: SimpleNamespace(get_device=lambda: SimpleNamespace(
              get_feature=lambda _: SimpleNamespace(get_unit=lambda:unit)))
        for raw, expected in [("dB","dB"),("x","factor"),("dBi","native"),("","native"),(None,"native"),("%","native")]:
            self.assertEqual(read_gain_unit(mk(raw)),expected)

    def test_xml_missing_old_gir(self):
        def unit(xml):
            return read_gain_unit(SimpleNamespace(get_device=lambda:SimpleNamespace(get_genicam_xml=lambda:(xml,len(xml)))))
        self.assertEqual(unit(b'<Root xmlns="x"><Float Name="Gain"><Unit>dB</Unit></Float></Root>'),"dB")
        self.assertEqual(unit(b'<Root><Float Name="Other"><Unit>dB</Unit></Float></Root>'),"native")
        self.assertEqual(unit(b'<broken/>'),"native")
