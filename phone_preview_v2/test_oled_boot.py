import tempfile,time,unittest,threading
from pathlib import Path
from PIL import Image
from oled_boot import lines_for,parse_frame,raster
from viewfinder import publish_oled_frame
class BootOLED(unittest.TestCase):
    def test_low_power_priority(self):
        critical,lines=lines_for(1,4.91,42,'192.168.50.10',True,'active',2)
        self.assertTrue(critical);self.assertIn('LOW VOLTAGE!',lines)
        self.assertIn('NO FORCED RESET',lines)
        self.assertTrue(lines_for(0,4.71,42,'WAIT',False,'wait',2)[0])
        self.assertTrue(lines_for(0,4.79,42,'WAIT',False,'wait',2)[0])
    def test_history_not_active(self):
        critical,lines=lines_for(0x10000,4.95,42,'192.168.50.10',False,'active',2)
        self.assertFalse(critical);self.assertTrue(any('UV SEEN' in x for x in lines))
        self.assertNotIn('RESET IF HALTED',lines)
    def test_unknown_not_assumed_stable(self):
        critical,lines=lines_for(None,None,None,'WAIT',False,'wait',2)
        self.assertIn('5V --',lines[1]);self.assertTrue(critical)
    def test_raster_exact(self):
        raw=raster(['LINUX STARTING','5V 4.95V','USB CAMERA WAIT','APP WAIT','NET WAIT'])
        self.assertEqual(len(raw),1024);self.assertGreater(sum(x.bit_count() for x in raw),100)
    def test_frame_validation(self):
        now=100.;raw=bytes(range(256))*4
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'frame.bin'
            for stamp,body,expected in [(99.5,raw,raw),(97.0,raw,None),(101.,raw,None),(99.5,b'x',None),(float('nan'),raw,None)]:
                path.write_bytes(f'{stamp}\n'.encode()+body);self.assertEqual(parse_frame(path,now),expected)
    def test_publisher_clears_missing_camera(self):
        class State:
            cv=threading.Condition();stop=threading.Event();frame=(1,time.monotonic(),0,b'',Image.new('L',(128,64)))
            camera_temperature=(24,None);pi_temperature=(42,None);reconnecting=False;error=None;oled_enabled=True
        state=State()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'frame.bin';t=threading.Thread(target=publish_oled_frame,args=(state,path));t.start()
            try:
                for _ in range(30):
                    if path.exists():break
                    time.sleep(.03)
                self.assertIsNotNone(parse_frame(path,time.monotonic()))
                state.reconnecting=True
                for _ in range(30):
                    if not path.exists():break
                    time.sleep(.03)
                self.assertFalse(path.exists())
            finally:state.stop.set();t.join(timeout=1)
if __name__=='__main__':unittest.main()
