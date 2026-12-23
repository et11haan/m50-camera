import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from urllib.request import urlopen,Request
from urllib.error import HTTPError

from PIL import Image
from viewfinder import CameraState, Server, make_handler


class Supply:
    def __init__(self):
        self.mode="on"; self.opens=[]; self.applied=[]; self.closed=0
        self.restore_failure=False

    def __call__(self):
        self.opens.append(time.monotonic())
        if self.mode=="missing": raise RuntimeError("USB is absent")
        return Fake(self)


class Fake:
    def __init__(self, supply):
        self.s=supply
        self.still=False
        self.image=Image.new("L",(64,48),125)

    def apply(self, settings):
        if self.s.mode=="missing": raise RuntimeError("USB is absent")
        if self.still and not settings.still and self.s.restore_failure:
            self.s.restore_failure=False
            self.s.mode="missing"
            raise RuntimeError("Preview restore failed")
        self.still=settings.still
        self.s.applied.append(settings)
        return settings

    def read(self):
        if self.s.mode in ("missing","exception"):
            raise RuntimeError("USB read exception")
        if self.s.mode=="none": return None
        time.sleep(.025)
        return self.image

    def close(self): self.s.closed+=1


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.out=Path(self.directory.name)
        self.camera=Supply()
        self.state=CameraState(self.camera,self.out,480,62,12,12,0,"fast",
                               stall_seconds=.16,reopen_min=.06,reopen_max=.25)
        self.server=Server(("127.0.0.1",0), make_handler(self.state,"recovery-test-private-abc"))
        self.network=threading.Thread(target=self.server.serve_forever,daemon=True,args=(.03,))
        self.network.start()
        self.host=f"http://127.0.0.1:{self.server.server_port}"
        self.until(lambda:self.state.seq>0)

    def tearDown(self):
        self.state.stop.set()
        self.state.worker.join(.6)
        self.assertFalse(self.state.worker.is_alive())
        self.server.shutdown()
        self.server.server_close()
        self.network.join(.6)
        self.directory.cleanup()

    def until(self,predicate,timeout=2.0):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if predicate(): return
            time.sleep(.01)
        self.fail(f"did not see expected state: {self.state.status()}")

    def http(self,path,body=None):
        h={"X-View-Key":"recovery-test-private-abc"}
        req=Request(self.host+path,headers=h,data=json.dumps(body).encode() if body is not None else None)
        try:
            with urlopen(req,timeout=.8) as r:
                b=r.read()
                return r.status, (json.loads(b) if "application/json" in r.headers["Content-Type"] else b)
        except HTTPError as e:return e.code,json.load(e)

    def test_no_frames_reopen_preserves_live_settings_and_sequence(self):
        self.assertEqual(self.http("/settings",{"exposure":8.3,"gain":32})[0],200)
        seq=self.state.seq
        self.camera.mode="none"
        self.until(lambda:self.state.reconnecting)
        self.assertIn("No frames received",self.state.error)
        self.assertEqual(self.http("/frame?after="+str(seq))[0],503)
        self.camera.mode="on"
        self.until(lambda: not self.state.reconnecting and self.state.seq>seq)
        val=self.http("/status")[1]
        self.assertIsNone(val["error"])
        self.assertEqual((val["exposure"],val["gain"],val["fps"]),(8.3,32,12))
        self.assertGreaterEqual(self.camera.closed,1)
        self.assertGreaterEqual(val["reopen_attempts"],1)

    def test_exception_device_absent_backoff_status_and_replug(self):
        seq=self.state.seq
        self.camera.mode="missing"
        self.until(lambda: self.state.reconnecting and self.state.reopen_attempts>=5)
        code,status=self.http("/status")
        self.assertEqual(code,200)
        self.assertTrue(status["reconnecting"])
        self.assertIn("USB is absent",status["error"])
        # Retry intervals grow even though every USB open fails instantly.
        a,b,c,d,e,f=self.camera.opens[:6]
        self.assertGreater(b-a,.045)
        self.assertGreater(c-b,.10)
        self.assertGreater(d-c,.20)
        self.assertTrue(.20<e-d<.40)
        self.assertTrue(.20<f-e<.40)
        self.assertEqual(self.http("/settings",{"gain":10})[0],503)
        self.camera.mode="on"
        self.until(lambda:self.state.seq>seq and self.state.error is None)
        self.assertEqual(self.http("/frame?after="+str(seq))[0],200)

    def test_old_process_generation_resets_lower_sequence(self):
        req=Request(self.host+"/frame?after=120000&stream=pre-restart",headers={"X-View-Key":"recovery-test-private-abc"})
        with urlopen(req,timeout=.8) as r:
            self.assertEqual(r.status,200)
            self.assertEqual(r.headers["X-Stream-Id"],self.state.stream_id)
            self.assertLess(int(r.headers["X-Sequence"]),120000)
            self.assertEqual(r.read(2),b"\xff\xd8")

    def test_saved_capture_survives_preview_restore_failure(self):
        self.camera.restore_failure=True
        code,j=self.http("/capture",{})
        self.assertEqual(code,200)
        name=j["filename"]
        self.until(lambda:self.state.reconnecting)
        self.assertTrue((self.out/name).is_file())
        self.assertEqual(self.http("/gallery")[1]["photos"],[name])
        code,data=self.http("/photo/"+name)
        self.assertEqual(code,200)
        self.assertEqual(data[:8],b"\x89PNG\r\n\x1a\n")
        self.camera.mode="on"
        self.until(lambda:self.state.error is None)
        self.assertEqual(self.http("/gallery")[1]["photos"],[name])


if __name__=="__main__":unittest.main()

