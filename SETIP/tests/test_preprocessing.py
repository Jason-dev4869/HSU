import io
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw
from backend import ocr
from backend.preprocessing import receipt_box, denoise_image, word_bounds, PreparedImage


def fixture():
    image = Image.new('RGB',(800,1000),(55,65,75))
    draw = ImageDraw.Draw(image)
    draw.rectangle((190,110,610,880), fill=(245,245,240))
    boxes = [(230,200,370,218),(230,400,550,419),(250,790,530,810)]
    words=[]
    for x,y,r,b in boxes:
        draw.rectangle((x,y,r,b),fill=(25,25,25))
        words.append(NS(symbols=[1,2,3,4],bounding_box=NS(vertices=[NS(x=a,y=c) for a,c in [(x,y),(r,y),(r,b),(x,b)]])))
    annotation=NS(text='Store date 2026 total 159000 VND',pages=[NS(blocks=[NS(paragraphs=[NS(words=words)])])])
    buf=io.BytesIO();image.save(buf,format='PNG')
    return image,buf.getvalue(),annotation


class PreprocessingTests(unittest.TestCase):
    def test_crop_and_preserve_text(self):
        image,content,a=fixture()
        with patch('backend.ocr.annotate',return_value=a) as call:
            result=ocr.extract_receipt(content,'image/png')
        self.assertTrue(result.cropped)
        self.assertTrue(result.changed)
        self.assertEqual(call.call_count,2)
        l,t,r,b=result.crop_box
        self.assertLessEqual(l,190);self.assertLessEqual(t,110)
        self.assertGreaterEqual(r,611);self.assertGreaterEqual(b,881)
        self.assertLess((r-l)*(b-t),800*1000*.65)
        with Image.open(io.BytesIO(result.content)) as out:
            self.assertEqual(out.size,(r-l,b-t))

    def test_crop_refuses_missing_or_outside_words(self):
        image,_,_=fixture()
        self.assertIsNone(receipt_box(image,None))
        self.assertIsNone(receipt_box(image,(10,10,780,980)))
        self.assertIsNone(receipt_box(Image.new('RGB',(800,1000),'white'),(230,200,550,810)))

    def test_denoise_reduces_noise(self):
        rng=np.random.default_rng(5)
        noisy=np.clip(220+rng.normal(0,9,(400,400)),0,255).astype('uint8')
        image=Image.fromarray(noisy).convert('RGB')
        filtered,changed=denoise_image(image)
        self.assertTrue(changed)
        self.assertLess(np.asarray(filtered)[:,:,0].std(),noisy.std())
        clean=Image.new('RGB',(400,400),'white')
        self.assertFalse(denoise_image(clean)[1])

    def test_guard_reverts_if_amount_missing(self):
        _,content,a=fixture()
        with patch('backend.ocr.annotate',side_effect=[a,NS(text='Store date 2026 total VND')]):
            result=ocr.extract_receipt(content,'image/png')
        self.assertTrue(result.preprocessing_reverted)
        self.assertFalse(result.cropped)
        self.assertEqual(result.content,content)
        self.assertEqual(result.text,a.text)

    def test_guard_reverts_if_retry_fails(self):
        _,content,a=fixture()
        with patch('backend.ocr.annotate',side_effect=[a,RuntimeError('mock failure')]):
            with self.assertLogs('backend.ocr',level='WARNING'):
                result=ocr.extract_receipt(content,'image/png')
        self.assertTrue(result.preprocessing_reverted)
        self.assertEqual(result.content,content)

    def test_disable(self):
        _,content,a=fixture()
        with patch.dict('os.environ',{'PREPROCESS_ENABLED':'false'}),patch('backend.ocr.annotate',return_value=a) as call:
            result=ocr.extract_receipt(content,'image/png')
        self.assertEqual(call.call_count,1)
        self.assertFalse(result.changed)

    def test_rotation_maps_bounds(self):
        _,_,a=fixture()
        self.assertEqual(word_bounds(a,(800,1000),(1000,800),90),(200,250,810,570))

    def test_combines_rotation_and_preprocessing(self):
        _,content,a=fixture()
        prepared=PreparedImage(content,'image/png',True,True,(0,0,100,100))
        with patch('backend.ocr.rotation_from_annotation',return_value=90),patch('backend.ocr.prepare_image',return_value=prepared),patch('backend.ocr.annotate',return_value=a) as call:
            result=ocr.extract_receipt(content,'image/png')
        self.assertEqual(call.call_count,2)
        self.assertTrue(result.cropped and result.denoised and result.rotation==90)
