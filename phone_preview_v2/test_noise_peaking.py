import random
from io import BytesIO
from PIL import Image, ImageDraw, ImageFilter
from viewfinder import source_focus_png
import unittest


class NoiseFilterTest(unittest.TestCase):
    def test_reject_noise_keep_sharp_features(self):
        rng=random.Random(19)
        image=Image.frombytes("L",(500,400),bytes(max(0,min(255,round(rng.gauss(125,12)))) for _ in range(200000)))
        d=ImageDraw.Draw(image)
        d.rectangle((50,50,160,175),fill=226)
        d.line((230,30,230,310),fill=236,width=1)
        old=image.filter(ImageFilter.FIND_EDGES)
        tuned=Image.open(BytesIO(source_focus_png(image,image.size)))
        region=(270,10,495,392)
        old_hits=sum(old.crop(region).histogram()[42:])
        new_hits=tuned.crop(region).histogram()[1]
        self.assertLess(new_hits,old_hits*.05)
        self.assertGreater(tuned.crop((230,31,231,310)).histogram()[1],275)
        self.assertGreater(tuned.crop((51,50,159,52)).histogram()[1],95)
        self.assertEqual(tuned.crop((0,0,500,2)).histogram()[1],0)

    def test_matched_contrast_sharp_and_blurred_different_brightness(self):
        modes=("sensitive","normal","strict")
        for base,step in [(18,100),(75,100),(20,180),(13,220)]:
            # Matched contrast and luminance for sharp/blurred comparisons.
            im=Image.new("L",(200,160),base)
            ImageDraw.Draw(im).rectangle((100,0,199,159),fill=base+step)
            score=lambda pic,mode:Image.open(BytesIO(source_focus_png(pic,pic.size,mode))).crop((85,10,115,150)).histogram()[1]
            sharp=[score(im,mode) for mode in modes]
            defocused=[score(im.filter(ImageFilter.GaussianBlur(1.6)),mode) for mode in modes]
            self.assertEqual(sorted(sharp,reverse=True),sharp)
            self.assertEqual(sorted(defocused,reverse=True),defocused)
            self.assertGreater(sharp[1],110)
            self.assertLess(defocused[1],sharp[1]*.1)
            very_bright=im.filter(ImageFilter.GaussianBlur(1.0))
            if step==220:
                self.assertGreater(score(very_bright,"normal"),100)
                self.assertEqual(score(very_bright,"strict"),0)
