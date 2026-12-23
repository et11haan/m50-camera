import io
import json
from pathlib import Path
import threading
import unittest
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode
import zipfile
from viewfinder import make_handler, Server, BATCH_MAX_BYTES, CameraState
from test_recovery import Supply


class TestBatch(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.out=Path(self.tmp.name)
        self.feed=Supply()
        self.state=CameraState(self.feed,self.out,480,62,12,12,0,"fast",low_power=True)
        self.key="synthetic-test-key"
        self.server=Server(("127.0.0.1",0),make_handler(self.state,self.key))
        self.network=threading.Thread(target=self.server.serve_forever,args=(.01,),daemon=True)
        self.network.start()
        self.host=f"http://127.0.0.1:{self.server.server_port}"
        self.originals={"M50-123.png":b"fake pixels 1","M50-456.png":b"fake pixels 2"}
        for name,data in self.originals.items(): (self.out/name).write_bytes(data)
    def tearDown(self):
        self.state.stop.set()
        self.state.worker.join(1)
        self.state.health.join(1)
        self.server.shutdown()
        self.server.server_close()
        self.network.join(1)
        self.tmp.cleanup()
    def post(self,path,body,*,auth=True,form=False):
        headers={"Content-Type":"application/x-www-form-urlencoded" if form else "application/json"}
        if auth:headers["X-View-Key"]=self.key
        req=Request(self.host+path,headers=headers,data=(urlencode(body) if form else json.dumps(body)).encode())
        try:
            with urlopen(req,timeout=2) as rsp: return rsp.status,rsp.headers,rsp.read()
        except HTTPError as e:return e.code,e.headers,e.read()
    def test_single_use_exactly_selected_originals(self):
        names=list(self.originals)[::-1]
        self.assertEqual(self.post("/batch-ticket",{"photos":names},auth=False)[0],403)
        self.assertEqual(self.post("/batch-download",{"ticket":"bogus"},auth=False,form=True)[0],403)
        code,h,b=self.post("/batch-ticket",{"photos":names})
        self.assertEqual(code,200)
        t={"ticket":json.loads(b)["ticket"]}
        code,h,b=self.post("/batch-download",t,auth=False,form=True)
        self.assertEqual(code,200)
        self.assertEqual(h["Content-Disposition"],'attachment; filename="M50-photos.zip"')
        self.assertEqual(int(h["Content-Length"]),len(b))
        self.assertEqual(h["Cache-Control"],"no-store")
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            self.assertEqual(z.namelist(),names)
            self.assertEqual({n:z.read(n) for n in names},self.originals)
            self.assertTrue(all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist()))
        self.assertEqual(self.post("/batch-download",t,auth=False,form=True)[0],403)
        self.assertEqual(set(p.name for p in self.out.iterdir()),set(names))
    def test_selection_limits_and_traversal(self):
        name=next(iter(self.originals))
        for names in ([],[name,name],[name]*25,[True],[None],[name]*24+["M50-132.png"]):
            self.assertEqual(self.post("/batch-ticket",{"photos":names})[0],400)
        self.assertEqual(self.post("/batch-ticket",{"photos":["../"+name]})[0],404)
        with (self.out/name).open("wb") as f: f.truncate(BATCH_MAX_BYTES+1)
        self.assertEqual(self.post("/batch-ticket",{"photos":[name]})[0],413)
    def test_fixed_fps_presets_do_not_reconfigure_camera(self):
        self.assertEqual(self.post("/settings",{"preset":"detail"})[0],200)
        for preset,width in [("fast",480),("balanced",640),("detail",800)]:
            code,_,b=self.post("/settings",{"preset":preset})
            self.assertEqual(code,200)
            status=json.loads(b)
            self.assertEqual(status["width"],width)
            self.assertEqual(status["fps"],12)
            self.assertTrue(status["low_power"])
        self.assertEqual(len(self.feed.applied),1)
