import time
import unittest
from urllib.request import Request,urlopen
from viewfinder import CameraState, Server, make_handler
from test_recovery import Supply
from tempfile import TemporaryDirectory
from pathlib import Path
import threading

class DemandPreviewTest(unittest.TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.camera=Supply()
        self.state=CameraState(self.camera,Path(self.directory.name),480,62,12,12,0,"fast",
                               demand_preview=True,low_power=True,stall_seconds=.18,reopen_min=.06,reopen_max=.25)
        self.server=Server(("127.0.0.1",0), make_handler(self.state,"demand-preview-private-token"))
        self.network=threading.Thread(target=self.server.serve_forever,daemon=True,args=(.03,))
        self.network.start()
        self.host=f"http://127.0.0.1:{self.server.server_port}"
        self.until(lambda:self.state.seq>0)
    def tearDown(self):
        self.state.stop.set(); self.state.worker.join(1)
        self.server.shutdown(); self.server.server_close(); self.network.join(1)
        self.directory.cleanup()
    def until(self,predicate,timeout=3.5):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if predicate():return
            time.sleep(.015)
        self.fail("time out")
    def frame(self,after=0):
        req=Request(self.host+f"/frame?after={after}",headers={"X-View-Key":"demand-preview-private-token"})
        with urlopen(req,timeout=2) as resp:
            self.assertEqual(resp.status,200)
            self.assertEqual(resp.read(2),b"\xff\xd8")
            return int(resp.headers["X-Sequence"]),float(resp.headers["X-Read-Age-Ms"])
    def test_idle_keeps_sensor_reading_and_wakes_fresh(self):
        seq=self.state.seq; reads=self.state.input_frames
        time.sleep(.7)
        self.assertEqual(self.state.seq,seq)
        self.assertGreater(self.state.input_frames,reads+10)
        self.assertTrue(self.state.status()["preview_idle"])
        n,age=self.frame()
        self.assertGreater(n,seq)
        self.assertLess(age,500)
        n2,_=self.frame(n)
        self.assertGreater(n2,n)
        self.until(lambda:self.state.status()["preview_idle"])
        time.sleep(.1)
        stop=self.state.seq
        time.sleep(.2)
        self.assertEqual(self.state.seq,stop)
        self.assertGreater(self.frame()[0],stop)
    def test_idle_device_loss_and_recovery(self):
        old=self.state.seq
        self.camera.mode="missing"
        self.until(lambda:self.state.reconnecting)
        self.camera.mode="on"
        self.until(lambda:self.state.seq>old and not self.state.reconnecting)
        self.assertIsNone(self.state.error)
    def test_still_works_in_idle(self):
        result=self.state.job("still")
        self.assertTrue((Path(self.directory.name)/result["filename"]).is_file())
        self.assertFalse(self.camera.applied[-1].still)

if __name__=="__main__": unittest.main()
