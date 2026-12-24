import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from pydantic import ValidationError
from backend.parser import summarize_invoice
from backend.schema import Expense
from backend.classifier import classify_hybrid

class CurrencyTests(unittest.TestCase):
    def test_foreign(self):
        for value,code,expected in [('USD 1,234.56','USD','1234.56'),('1.234,56 €','EUR','1234.56'),('GBP 12.50','GBP','12.50'),('JP¥ 1200 JPY','JPY','1200'),('S$ 18.90','SGD','18.90'),('159.000đ','VND','159000'),('CHF 1’234.50','CHF','1234.50'),('12,50 EUR','EUR','12.50')]:
            with self.subTest(value=value):
                # JPY printed explicitly; a bare yen symbol is ambiguous.
                result=summarize_invoice('Coffee Shop\nDate: 2026-12-23\nGrand Total: '+value.replace('JP¥','¥'))
                self.assertEqual(result.currency,code)
                self.assertEqual(result.total_amount,Decimal(expected))
                self.assertEqual(str(result.date),'2026-12-23')
    def test_unknown(self):
        for value in ['$12.50','¥1200','150000','12 kr']:
            result=summarize_invoice('Coffee Shop\nDate: 2026-12-23\nTotal: '+value)
            self.assertIsNone(result.currency)
            with self.assertRaises(ValidationError): Expense.model_validate(result.model_dump())
    def test_currency_context(self):
        result=summarize_invoice('Coffee Shop\nCurrency: CAD\nDate: 12/23/2026\nTotal: $12.50')
        self.assertEqual(result.currency,'CAD'); self.assertEqual(result.total_amount,Decimal('12.50'))
    def test_ambiguous_date(self):
        result=summarize_invoice('Coffee Shop\nDate: 01/02/2026\nTotal: USD 12.50')
        self.assertIsNone(result.date)
    def test_precision(self):
        values=dict(vendor_name='Shop',date='2026-12-23',expense_category='Shopping',currency='JPY',total_amount='10.50')
        with self.assertRaises(ValidationError): Expense.model_validate(values)
        values.update(currency='usd',total_amount='10.50')
        result=Expense.model_validate(values)
        self.assertEqual(result.model_dump(mode='json')['total_amount'],'10.50')
        self.assertEqual(result.currency,'USD')

class NLPTests(unittest.TestCase):
    @patch.dict('os.environ',{'NLP_ENABLED':'true','NLP_MIN_CONFIDENCE':'0.55'})
    @patch('backend.classifier.cloud_categories')
    def test_mapping(self,mock):
        mock.return_value=SimpleNamespace(language_code='en',language_supported=True,categories=[SimpleNamespace(name='/Food & Drink/Restaurants/Fast Food',confidence=.9)])
        category,info=classify_hybrid('receipt text')
        self.assertEqual(category,'Food & Dining');self.assertEqual(info['source'],'cloud-nlp-v2')
    @patch.dict('os.environ',{'NLP_ENABLED':'true'})
    @patch('backend.classifier.cloud_categories',side_effect=RuntimeError('unavailable'))
    def test_fallback(self,mock):
        category,info=classify_hybrid('TEXAS CHICKEN','Texas Chicken')
        self.assertEqual(category,'Food & Dining');self.assertEqual(info['source'],'weighted-keywords')
    @patch.dict('os.environ',{'NLP_ENABLED':'true'})
    @patch('backend.classifier.cloud_categories')
    def test_unsupported(self,mock):
        mock.return_value=SimpleNamespace(language_code='vi',language_supported=False,categories=[SimpleNamespace(name='/Health',confidence=.99)])
        category,info=classify_hybrid('TEXAS CHICKEN','Texas Chicken')
        self.assertEqual(category,'Food & Dining');self.assertEqual(info['source'],'weighted-keywords')
