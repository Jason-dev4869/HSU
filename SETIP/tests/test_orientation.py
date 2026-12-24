import base64
import io
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image
from backend import ocr
from backend.orientation import normalize_exif, rotation_from_annotation


def make_image():
    img = Image.new('RGB', (30, 60), 'white')
    img.paste('red', (0, 0, 10, 10))
    return img


def encode(img, fmt='PNG', **kwargs):
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def annotation(angles, text='receipt text'):
    boxes = {
        0: [(0,0),(20,0),(20,8),(0,8)],
        90: [(20,0),(20,20),(12,20),(12,0)],
        180: [(20,20),(0,20),(0,12),(20,12)],
        270: [(0,20),(0,0),(8,0),(8,20)],
    }
    words = [NS(symbols=[1,2,3,4], bounding_box=NS(vertices=[NS(x=x,y=y) for x,y in boxes[angle]])) for angle in angles]
    return NS(text=text, pages=[NS(blocks=[NS(paragraphs=[NS(words=words)])])])


class OrientationTests(unittest.TestCase):
    def test_votes(self):
        for angle in (0,90,180,270):
            with self.subTest(angle=angle):
                self.assertEqual(rotation_from_annotation(annotation([angle]*4)),angle)
        self.assertEqual(rotation_from_annotation(annotation([90,90])),0)
        self.assertEqual(rotation_from_annotation(annotation([90,0,90,0])),0)
        self.assertEqual(rotation_from_annotation(annotation([])),0)

    def test_exif(self):
        img=make_image().transpose(Image.Transpose.ROTATE_90)
        exif=img.getexif(); exif[274]=6
        content,mime,changed=normalize_exif(encode(img,'JPEG',exif=exif),'image/jpeg')
        self.assertTrue(changed)
        with Image.open(io.BytesIO(content)) as out:
            self.assertEqual(out.size,(30,60))
            self.assertNotIn(274,out.getexif())

    def test_rotations(self):
        original=make_image()
        for angle,transform in [(90,Image.Transpose.ROTATE_270),(180,Image.Transpose.ROTATE_180),(270,Image.Transpose.ROTATE_90)]:
            with self.subTest(angle=angle):
                content=encode(original.transpose(transform))
                with patch('backend.ocr.annotate',side_effect=[annotation([angle]*4),annotation([0]*4,'upright')]) as call:
                    result=ocr.extract_receipt(content,'image/png')
                self.assertEqual(call.call_count,2)
                self.assertEqual(result.rotation,angle)
                self.assertTrue(result.reocr)
                self.assertEqual(result.text,'upright')
                with Image.open(io.BytesIO(result.content)) as out:
                    self.assertEqual(out.tobytes(),original.tobytes())

    def test_upright_single_call(self):
        content=encode(make_image())
        with patch('backend.ocr.annotate',return_value=annotation([0]*4)) as call:
            result=ocr.extract_receipt(content,'image/png')
        self.assertEqual(call.call_count,1)
        self.assertFalse(result.changed)
        self.assertEqual(result.content,content)

    def test_second_ocr_failure_uses_initial_text(self):
        with patch('backend.ocr.annotate',side_effect=[annotation([180]*4),RuntimeError('mock')]):
            with self.assertLogs('backend.ocr',level='WARNING'):
                result=ocr.extract_receipt(encode(make_image()),'image/png')
        self.assertEqual(result.text,'receipt text')
        self.assertTrue(result.changed)
        self.assertFalse(result.reocr)
