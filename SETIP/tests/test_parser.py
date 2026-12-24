import unittest
from backend.parser import summarize_invoice, parse_amount

class ParserTests(unittest.TestCase):
    def test_amount(self):
        for s in ['159000','159.000đ','159,000 VND','159 000 ₫']:
            self.assertEqual(parse_amount(s),159000)
        self.assertIsNone(parse_amount('VAT 8%'))
    def test_receipt(self):
        result=summarize_invoice('TEXAS CHICKEN\nNgày: 23/12/2026\nTạm tính: 145.000\nTổng thanh toán: 159.000đ\nKhách đưa: 200.000\nTiền thừa: 41.000')
        self.assertEqual(result.vendor_name,'TEXAS CHICKEN')
        self.assertEqual(str(result.date),'2026-12-23')
        self.assertEqual(result.total_amount,159000)
        self.assertEqual(result.currency,'VND')
        self.assertEqual(result.expense_category,'Food & Dining')
    def test_missing(self):
        result=summarize_invoice('')
        self.assertIsNone(result.total_amount)
        self.assertIsNone(result.vendor_name)
        self.assertIsNone(result.date)
