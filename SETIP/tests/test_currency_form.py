from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('name') == 'currency':
            self.fields.append((tag, attrs))

class CurrencyFormTests(unittest.TestCase):
    def test_plain_currency_text_fields(self):
        for name in ('upload.html', 'transactions.html'):
            with self.subTest(page=name):
                parser = FormParser()
                parser.feed((ROOT / 'frontend' / name).read_text())
                self.assertEqual(len(parser.fields), 1)
                tag, attrs = parser.fields[0]
                self.assertEqual(tag, 'input')
                self.assertEqual(attrs.get('type'), 'text')
                self.assertNotIn('list', attrs)
                self.assertNotIn('value', attrs)
                self.assertIn('required', attrs)
