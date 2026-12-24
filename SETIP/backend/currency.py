"""Conservative currency/amount heuristics for receipts; no FX conversion."""
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from babel.numbers import get_currency_precision, list_currencies

# Explicit codes and unambiguous symbols. Bare $, ¥/￥ and kr are ambiguous.
CODES = 'VND USD EUR GBP JPY CNY KRW THB SGD AUD CAD HKD TWD MYR IDR PHP INR NZD CHF SEK NOK DKK ISK PLN CZK HUF RON BGN TRY AED SAR QAR KWD BHD OMR JOD EGP ZAR BRL MXN ARS CLP COP PEN RUB UAH ILS PKR BDT LKR NPR KHR LAK MMK MOP MNT KZT UZS GEL MAD TND NGN KES GHS XOF XAF XPF'.split()
ALIASES = {'US$':'USD','S$':'SGD','SG$':'SGD','A$':'AUD','AU$':'AUD','C$':'CAD','CA$':'CAD','HK$':'HKD','NT$':'TWD','NZ$':'NZD','R$':'BRL','MX$':'MXN','₫':'VND','đ':'VND','VNĐ':'VND','€':'EUR','£':'GBP','₩':'KRW','฿':'THB','₹':'INR','₱':'PHP','₽':'RUB','₺':'TRY','₪':'ILS','Rp':'IDR','RM':'MYR','円':'JPY','元':'CNY','zł':'PLN','Kč':'CZK'}
# Bound letter-based aliases to tokens, including when touching a number.
TOKEN = re.compile(r'(?<![A-Za-z])(?:' + '|'.join(re.escape(s) for s in sorted([*CODES,*ALIASES],key=len,reverse=True)) + r')(?![A-Za-z])', re.I)
AMBIGUOUS = re.compile(r'[$¥￥]|(?<![A-Za-z])kr(?![A-Za-z])',re.I)
VALID = frozenset(list_currencies()) - {'XXX','XTS'}

def normalize(value):
    return unicodedata.normalize('NFKC',value).replace('\u202f',' ').replace('\xa0',' ')

def codes_in(text):
    codes = set()
    for match in TOKEN.finditer(normalize(text)):
        token = match.group()
        alias = next((v for k,v in ALIASES.items() if k.casefold()==token.casefold()), None)
        if alias:
            codes.add(alias)
        elif token.isupper() or token.casefold()=='vnd':
            # Avoid ordinary words such as "try" or "pen" being interpreted as ISO codes.
            codes.add(token.upper())
    return codes

def currency_for(candidate, document):
    local = codes_in(candidate)
    if len(local)==1:
        return next(iter(local))
    if local:
        return None
    all_codes = codes_in(document)
    if len(all_codes)!=1:
        return None
    code = next(iter(all_codes))
    # Do not attach an unrelated explicit code to a contradictory symbol.
    if '$' in candidate and code not in {'USD','SGD','AUD','CAD','HKD','TWD','NZD','MXN','BRL','ARS','CLP','COP'}:
        return None
    if re.search(r'[¥￥]',candidate) and code not in {'JPY','CNY'}:
        return None
    if re.search(r'\bkr\b',candidate,re.I) and code not in {'SEK','NOK','DKK','ISK'}:
        return None
    return code

def parse_amount(text, currency=None):
    text = normalize(text).strip()
    text = TOKEN.sub('',text)
    text = AMBIGUOUS.sub('',text).strip()
    if not re.fullmatch(r'\d+(?:[., \'’]\d+)*',text):
        return None
    # Space and apostrophe grouping must be thousands groups.
    if re.search(r"[ '’]",text):
        if not re.fullmatch(r"\d{1,3}(?:[ '’]\d{3})+(?:[.,]\d{1,4})?",text):
            return None
        text = re.sub(r"[ '’]",'',text)
    digits = get_currency_precision(currency) if currency else None
    if '.' in text and ',' in text:
        decimal_sep = '.' if text.rfind('.') > text.rfind(',') else ','
        group_sep = ',' if decimal_sep=='.' else '.'
        left,right = text.rsplit(decimal_sep,1)
        if not re.fullmatch(r'\d{1,3}(?:'+re.escape(group_sep)+r'\d{3})+',left) or not right.isdigit():
            return None
        if len(right) > (digits if digits is not None else 4):
            return None
        text = left.replace(group_sep,'')+'.'+right
    elif '.' in text or ',' in text:
        sep = '.' if '.' in text else ','
        pieces = text.split(sep)
        if len(pieces)>2:
            if not (1<=len(pieces[0])<=3 and all(len(x)==3 for x in pieces[1:])):
                return None
            text = ''.join(pieces)
        else:
            left,right = pieces
            if len(right)==3 and 1<=len(left)<=3:
                # 1.234 KWD could be 1.234 or 1234; leave for review.
                if digits==3 or digits is None:
                    return None
                text = left+right
            elif 0<len(right)<=(digits if digits is not None else 4):
                text = left+'.'+right
            else:
                return None
    try:
        value = Decimal(text)
        if not value.is_finite() or value<0 or value>10**12:
            return None
        if digits is not None and value != value.quantize(Decimal(1).scaleb(-digits)):
            return None
        return value
    except InvalidOperation:
        return None
