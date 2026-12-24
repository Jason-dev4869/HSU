import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
import main
from backend import database, ocr

TEXT = 'TEXAS CHICKEN\nNgày: 23/12/2026\nTổng thanh toán: 159.000đ'

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for target, value in [('backend.database.DATA_DIR', root), ('backend.storage.DATA_DIR', root)]:
            p = patch(target, value); p.start(); self.addCleanup(p.stop)
        p = patch.dict('os.environ', {'DATA_BACKEND':'local', 'DEMO_PASSWORD':'','NLP_ENABLED':'false'});p.start();self.addCleanup(p.stop)
        self.client = TestClient(main.app)
        b = io.BytesIO();Image.new('RGB',(20,20),'white').save(b, format='PNG');self.image = b.getvalue()

    def parse(self, text, auto='true'):
        with patch('backend.ocr.extract_receipt', return_value=ocr.ReceiptOCR(text,self.image,'image/png')):
            return self.client.post('/api/parse', data={'auto_save':auto}, files={'file':('receipt.png',self.image,'image/png')})

    def test_auto_save_edit_delete(self):
        response=self.parse(TEXT); self.assertEqual(response.status_code,200,response.text)
        record=response.json()['saved']; self.assertIsNotNone(record)
        expense_id=record['expense_id']; url=f'/api/expenses/{expense_id}'
        self.assertEqual(len(self.client.get('/api/expenses').json()),1)
        self.assertEqual(self.client.get(url+'/receipt').content,self.image)
        updated={'vendor_name':'Texas Chicken','date':'2026-12-23','total_amount':160000,'currency':'VND','expense_category':'Food & Dining'}
        response=self.client.put(url,json=updated); self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['total_amount'],'160000')
        self.assertEqual(self.client.get('/api/expenses').json()[0]['receipt_key'],record['receipt_key'])
        self.assertEqual(self.client.delete(url).json(),{'deleted':True,'receipt_cleanup_pending':False})
        self.assertEqual(self.client.get('/api/expenses').json(),[])
        self.assertEqual(self.client.get(url+'/receipt').status_code,404)
        self.assertFalse((database.DATA_DIR/record['receipt_key']).exists())
        self.assertEqual(self.client.delete(url).status_code,404)

    def test_incomplete_and_manual(self):
        self.assertIsNone(self.parse('TEXAS CHICKEN').json()['saved'])
        self.assertIsNone(self.parse('UNKNOWN STORE\nNgày: 23/12/2026\nTổng tiền: 150000').json()['saved'])
        response=self.parse(TEXT,'false');self.assertIsNone(response.json()['saved'])
        self.assertEqual(self.client.get('/api/expenses').json(),[])
        expense=response.json()['expense']
        result=self.client.post('/api/expenses',data={'payload':json.dumps(expense)})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(len(self.client.get('/api/expenses').json()),1)

    def test_invalid_upload_and_auth(self):
        result=self.client.post('/api/parse',files={'file':('bad.png',b'not an image','image/png')})
        self.assertEqual(result.status_code,400)
        with patch.dict('os.environ',{'DEMO_PASSWORD':'test-secret'}):
            self.assertEqual(self.client.get('/api/expenses').status_code,401)
            self.assertEqual(self.client.get('/api/expenses',auth=('demo','test-secret')).status_code,200)

    def test_multi_currency(self):
        base='Coffee Shop\nDate: 2026-12-23\nTotal: '
        result=self.parse(base+'$12.50').json()
        self.assertIsNone(result['saved']); self.assertIsNone(result['expense']['currency'])
        result=self.parse(base+'USD 12.50').json()['saved']
        self.assertEqual(result['currency'],'USD'); self.assertEqual(result['total_amount'],'12.50')
        result=self.parse(base+'EUR 8,75').json()['saved']
        self.assertEqual(result['currency'],'EUR'); self.assertEqual(result['total_amount'],'8.75')
        self.assertEqual(len(self.client.get('/api/expenses').json()),2)

    def test_corrected_preview_and_persisted_image(self):
        b=io.BytesIO();Image.new('RGB',(20,40),'red').save(b,format='PNG');corrected=b.getvalue()
        with patch('backend.ocr.extract_receipt',return_value=ocr.ReceiptOCR(TEXT,corrected,'image/png',90,False,True)):
            result=self.client.post('/api/parse',data={'auto_save':'true'},files={'file':('receipt.png',self.image,'image/png')}).json()
        self.assertEqual(result['orientation']['rotation_degrees'],90)
        self.assertEqual(base64.b64decode(result['corrected_image']['base64']),corrected)
        expense_id=result['saved']['expense_id']
        self.assertEqual(self.client.get(f'/api/expenses/{expense_id}/receipt').content,corrected)
