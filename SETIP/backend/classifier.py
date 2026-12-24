"""Weighted bilingual keyword baseline. No training or external NLP API."""
import re
from unidecode import unidecode

KEYWORDS = {
    'Food & Dining': ('nha hang|lau ca|tra sua|ca phe|coffee|chicken|restaurant|pho|com ga|bun bo|pizza|fast food|banh mi|highlands|lotteria|kfc|jollibee', 'do an|nuoc uong|tra dao|mon an|com|bun|mi|meal|dine in'),
    'Groceries': ('sieu thi|winmart|coopmart|co opmart|bach hoa xanh|grocery|supermarket|lotte mart|aeon mart|circle k|gs25', 'rau|trung|sua tuoi|thit heo|thit bo|gao|vegetables|milk|eggs'),
    'Shopping': ('thoi trang|fashion|quan ao|giay dep|uniqlo|shopee|lazada|dien may xanh|the gioi di dong', 'ao thun|quan jean|my pham|phu kien|clothing|shoes'),
    'Transportation': ('grabcar|grabbike|taxi|xang|gui xe|parking|petrolimex|be bike|be car|ve xe|tram thu phi', 'cuoc phi|nhien lieu|fuel|bus fare'),
    'Healthcare': ('nha thuoc|pharmacy|benh vien|phong kham|long chau|pharmacity|an khang', 'thuoc|kham benh|vitamin|medical'),
    'Education': ('fahasa|nha sach|hoc phi|bookstore|truong hoc|khoa hoc', 'sach|vo viet|but bi|giao trinh|textbook'),
    'Entertainment': ('cinema|rap phim|karaoke|cgv|lotte cinema|galaxy cinema|khu vui choi', 've xem phim|bap rang|movie ticket|game'),
}

def _matches(text, words):
    return sum(bool(re.search(r'\b' + re.escape(word) + r'\b', text)) for word in words.split('|'))

def classify(text: str, vendor: str | None = None) -> str:
    text = unidecode(text).lower()
    vendor = unidecode(vendor or '').lower()
    scores = {category: 4 * _matches(vendor, strong) + 2 * _matches(text, strong) + _matches(text, weak)
              for category, (strong, weak) in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 and list(scores.values()).count(scores[best]) == 1 else 'Others'

# Cloud Natural Language V2: managed content classification, mapped to ledger categories.
import logging
import os
from functools import lru_cache

log = logging.getLogger(__name__)
CATEGORY_MAP = {
    '/Food & Drink/Food & Grocery Retailers': 'Groceries',
    '/Food & Drink/Food & Grocery Delivery/Grocery Delivery Services': 'Groceries',
    '/Food & Drink/Restaurants': 'Food & Dining',
    '/Food & Drink/Food & Grocery Delivery/Restaurant Delivery Services': 'Food & Dining',
    '/Shopping': 'Shopping',
    '/Autos & Vehicles': 'Transportation',
    '/Travel/Transportation': 'Transportation',
    '/Health': 'Healthcare',
    '/Jobs & Education/Education': 'Education',
    '/Arts & Entertainment': 'Entertainment',
}

@lru_cache(maxsize=1)
def get_nlp_client():
    from google.api_core.client_options import ClientOptions
    from google.cloud import language_v2
    return language_v2.LanguageServiceClient(client_options=ClientOptions(quota_project_id=os.getenv('GOOGLE_CLOUD_PROJECT','aidtnp-w10')))


def cloud_categories(text):
    from google.cloud import language_v2
    document = language_v2.Document(content=text[:20000],type_=language_v2.Document.Type.PLAIN_TEXT)
    return get_nlp_client().classify_text(request={'document':document},timeout=12)


def classify_hybrid(text, vendor=None):
    """Return category and provenance; fallback on unsupported/uncertain API result."""
    fallback = classify(text,vendor)
    if os.getenv('NLP_ENABLED','true').lower() not in {'1','true','yes'} or not text.strip():
        return fallback, {'source':'weighted-keywords','reason':'disabled or empty text'}
    try:
        response = cloud_categories(text)
        categories = [{'name':c.name,'confidence':float(c.confidence)} for c in response.categories]
        meta = {'language':response.language_code,'language_supported':bool(response.language_supported),'categories':categories}
        threshold = float(os.getenv('NLP_MIN_CONFIDENCE','0.55'))
        for item in sorted(categories,key=lambda x:x['confidence'],reverse=True):
            if item['confidence']<threshold: break
            for prefix,category in sorted(CATEGORY_MAP.items(),key=lambda x:len(x[0]),reverse=True):
                if item['name']==prefix or item['name'].startswith(prefix+'/'):
                    if response.language_supported:
                        return category, meta | {'source':'cloud-nlp-v2','confidence':item['confidence']}
                    # Unsupported language: accept only when independent fallback agrees.
                    if fallback==category and fallback!='Others':
                        return category, meta | {'source':'cloud-nlp-v2-corroborated','confidence':item['confidence']}
        return fallback, meta | {'source':'weighted-keywords','reason':'no sufficiently reliable mapped category'}
    except Exception as exc:
        log.warning('Cloud NLP unavailable; using fallback (%s)',type(exc).__name__)
        return fallback, {'source':'weighted-keywords','reason':'Cloud NLP unavailable'}
