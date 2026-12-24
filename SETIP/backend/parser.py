"""Receipt parsing baseline; missing/ambiguous information requires review."""
import re
import unicodedata
from datetime import datetime
from unidecode import unidecode
from .schema import ExpenseDraft
from .classifier import classify
from .currency import parse_amount as _parse_amount, currency_for


def normalize_text(text: str) -> str:
    text = unicodedata.normalize('NFKC', text)
    return re.sub(r'\n+', '\n', re.sub(r'[ \t]+', ' ', text)).strip()


def normalize_for_search(text: str) -> str:
    return unidecode(normalize_text(text)).lower()


def parse_amount(text, currency=None):
    return _parse_amount(text, currency or currency_for(text,text))


def find_date(lines, normalized, currency):
    order = sorted(range(len(lines)), key=lambda i: not bool(re.search(r'\b(ngay|date|datum|fecha|data)\b', normalized[i])))
    for i in order:
        for match in re.finditer(r'(?<!\d)\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)|(?<!\d)\d{1,2}[-/.]\d{1,2}[-/.]\d{4}(?!\d)', lines[i]):
            parts = list(map(int,re.split(r'[-/.]',match.group())))
            try:
                if len(re.split(r'[-/.]',match.group())[0])==4:
                    year,month,day=parts
                else:
                    a,b,year=parts
                    if a>12: day,month=a,b
                    elif b>12: month,day=a,b
                    elif a==b: day,month=a,b
                    elif currency=='VND' or re.search(r'\bngay\b',normalized[i]): day,month=a,b
                    else: continue  # ambiguous numeric date: do not guess locale from currency
                return datetime(year,month,day).date()
            except ValueError:
                continue
        for pattern, formats in [(r'\b[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}\b',('%b %d %Y','%B %d %Y')), (r'\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}\b',('%d %b %Y','%d %B %Y'))]:
            for match in re.finditer(pattern,lines[i]):
                for fmt in formats:
                    try: return datetime.strptime(match.group().replace(',',''),fmt).date()
                    except ValueError: pass
    return None


def summarize_invoice(text: str) -> ExpenseDraft:
    lines = [line.strip() for line in normalize_text(text).splitlines() if line.strip()]
    normalized = [normalize_for_search(line) for line in lines]
    vendor = None
    skip = r'^(hoa don|bien lai|receipt|invoice|tax invoice|dia chi|address|sdt|tel|hotline|ma so thue|ngay|date|cam on|welcome|mst)\b'
    for line, norm in zip(lines[:8],normalized[:8]):
        if re.search(r'[a-z]',norm) and not re.search(skip,norm) and len(line)<=100:
            vendor = line
            break
    total = None
    currency = currency_for('',text)
    labels = [r'\b(?:tong thanh toan|tong cong thanh toan|grand total|amount due|total payable|total due|balance due|phai tra|montant total|gesamtbetrag|importe total)\b', r'\b(?:tong tien|tong cong|total|thanh toan|summe|合計)\b']
    excluded = r'\b(?:subtotal|sub total|tam tinh|tien thua|khach dua|cash received|change|tien khach|truoc thue|total tax|tax total|total items|total savings|total discount)\b'
    for pattern in labels:
        for i in range(len(lines)-1,-1,-1):
            if re.search(excluded,normalized[i]): continue
            match = re.search(pattern,normalized[i])
            if not match: continue
            # Match against folded text without using unidecode-expanded positions.
            folded = ''.join(c for c in unicodedata.normalize('NFD',lines[i].replace('đ','d').replace('Đ','D')) if not unicodedata.combining(c)).lower()
            original_match = re.search(pattern,folded)
            tail = lines[i][original_match.end():].strip(' :=') if original_match else ''
            candidates = [tail] + lines[i+1:i+3]
            for candidate in candidates:
                candidate_currency = currency_for(tail+' '+candidate,text)
                amount = _parse_amount(candidate,candidate_currency)
                if amount is not None:
                    total,currency=amount,candidate_currency
                    break
                if candidate!=tail and re.search(r'[a-z]',normalize_for_search(candidate)):
                    break
            if total is not None: break
        if total is not None: break
    return ExpenseDraft(vendor_name=vendor,date=find_date(lines,normalized,currency),total_amount=total,currency=currency,expense_category=classify(text,vendor))
