from io import BytesIO
from PIL import Image, ImageDraw
from viewfinder import source_focus_png
from test_batch import TestBatch as BatchFixture
from urllib.request import Request,urlopen
import unittest

class FocusTransport(BatchFixture):
    def test_mask_is_negotiated_aligned_and_disabled_when_clip_only(self):
        def frame(suffix):
            req=Request(self.host+"/frame?"+suffix,headers={"X-View-Key":self.key})
            with urlopen(req,timeout=2) as r: return r.headers,r.read()
        h,jpeg=frame("after=0")
        self.assertEqual(h["Content-Type"],"image/jpeg")
        self.assertEqual(h["X-Focus-Bytes"],"0")
        sequence=h["X-Sequence"]
        for _ in range(5):
            h,wire=frame("after="+sequence+"&focus=source")
            sequence=h["X-Sequence"]
            if int(h["X-Focus-Bytes"]): break
        n=int(h["X-Focus-Bytes"])
        self.assertGreater(n,0)
        self.assertEqual(h["Content-Type"],"application/octet-stream")
        with Image.open(BytesIO(wire[:-n])) as jpeg, Image.open(BytesIO(wire[-n:])) as png:
            self.assertEqual(jpeg.size,png.size)
            self.assertEqual(jpeg.format,"JPEG")
            self.assertEqual(png.format,"PNG")
            self.assertEqual(png.info["transparency"],0)
        self.assertEqual(self.post("/overlay",{"mode":"exposure"})[0],200)
        for _ in range(8):
            h,_=frame("after="+sequence+"&focus=source")
            sequence=h["X-Sequence"]
            if h["X-Focus-Bytes"]=="0": break
        self.assertEqual(h["X-Focus-Bytes"],"0")


class FocusMask(unittest.TestCase):
    def test_thin_edge_survives_source_then_resize_without_border(self):
        image=Image.new("L",(192,80),28)
        ImageDraw.Draw(image).line((88,7,88,72),fill=225,width=1)
        mask=Image.open(BytesIO(source_focus_png(image,(48,20))))
        self.assertEqual(mask.size,(48,20))
        self.assertEqual(mask.getpixel((22,10)),1)
        self.assertEqual(mask.getpixel((0,0)),0)
        self.assertEqual(mask.getpixel((22,0)),0)
