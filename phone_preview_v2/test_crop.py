from pathlib import Path
from io import BytesIO
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from PIL import Image,ImageChops
from viewfinder import crop_box, CameraState, Server, make_handler
from camera_source import DemoCamera


class CropTest(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(crop_box((1024,750),(0,0)),(0,0,480,352))
        self.assertEqual(crop_box((1024,750),(1,1)),(544,398,1024,750))
        self.assertEqual(crop_box((200,125),(1,1)),(0,0,200,125))

    def test_actual_jpeg_is_source_crop_not_interpolated_stream(self):
        with TemporaryDirectory() as tmp:
            camera=DemoCamera()
            state=CameraState(lambda:camera,Path(tmp),800,92,12,12,0,"detail",low_power=True)
            server=Server(("127.0.0.1",0),make_handler(state,"synthetic-crop-key"))
            thread=threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
            thread.start()
            host=f"http://127.0.0.1:{server.server_port}"
            def fetch(url):
                with urlopen(Request(host+url,headers={"X-View-Key":"synthetic-crop-key"}),timeout=3) as f:
                    return f.headers,f.read()
            try:
                with self.assertRaises(HTTPError) as err:
                    fetch("/frame?crop=nan,0&view="+"a"*24)
                self.assertEqual(err.exception.code,400)
                after=0
                for _ in range(10):
                    h,b=fetch(f"/frame?after={after}&focus=source&crop=0.2,0.2&view="+"a"*24)
                    after=int(h.get("X-Sequence",after))
                    if h.get("X-View-Region","").endswith(",1") and int(h["X-Focus-Bytes"]): break
                n=int(h["X-Focus-Bytes"])
                self.assertEqual(tuple(map(int,h["X-View-Region"].split(","))),(1024,750,0,0,480,352,1))
                pic=Image.open(BytesIO(b[:-n]))
                focus=Image.open(BytesIO(b[-n:]))
                self.assertEqual(pic.size,(480,352))
                self.assertEqual(focus.size,pic.size)
                source=camera.chart.resize((1024,750)).crop((0,0,480,352))
                diff=ImageChops.difference(pic,source).histogram()
                self.assertLess(sum(i*v for i,v in enumerate(diff))/(480*352),1.0)
                # Nonowner off doesn't cancel a current crop.
                h,_=fetch(f"/frame?after={after}&crop=off&view="+"b"*24)
                self.assertTrue(h["X-View-Region"].endswith(",1"))
                after=int(h["X-Sequence"])
                for _ in range(5):
                    h,b=fetch(f"/frame?after={after}&crop=off&view="+"a"*24)
                    after=int(h.get("X-Sequence",after))
                    if h.get("X-View-Region","").endswith(",0"):break
                self.assertEqual(Image.open(BytesIO(b)).size,(800,586))
                self.assertEqual(state.actual.fps,12)
            finally:
                state.stop.set()
                state.worker.join(1)
                state.health.join(1)
                server.shutdown();server.server_close();thread.join(1)
