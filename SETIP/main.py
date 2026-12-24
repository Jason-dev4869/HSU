import base64
import io
import logging
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Depends, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from PIL import Image, UnidentifiedImageError
from backend.config import ROOT, ENV_FILE, load_settings
from backend import database, storage, ocr
from backend.parser import summarize_invoice
from backend.orientation import normalize_exif
from backend.schema import Expense, CATEGORIES
from backend.classifier import classify_hybrid

load_settings()
log = logging.getLogger(__name__)
WEB = ROOT / 'frontend'
VERSION = '0.4.2'
MAX_BYTES = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000
security = HTTPBasic(auto_error=False)

if os.getenv('DATA_BACKEND', 'local') not in {'local', 'gcp'}:
    raise RuntimeError('DATA_BACKEND must be local or gcp')
if os.getenv('K_SERVICE') and (not os.getenv('DEMO_PASSWORD') or not database.is_cloud()):
    raise RuntimeError('Cloud Run requires DEMO_PASSWORD and DATA_BACKEND=gcp')
if database.is_cloud() and not os.getenv('GCS_BUCKET'):
    raise RuntimeError('GCS_BUCKET is required in gcp mode')

def authorize(credentials: HTTPBasicCredentials | None = Depends(security)):
    password = os.getenv('DEMO_PASSWORD', '')
    if password and (not credentials or not secrets.compare_digest(credentials.username.encode(), b'demo') or not secrets.compare_digest(credentials.password.encode(), password.encode())):
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Basic'})

app = FastAPI(title='Smart Expense Tracker', version=VERSION, dependencies=[Depends(authorize)], docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=WEB), name='static')
logging.getLogger('uvicorn.error').info('SmartExpense %s | root=%s | env=%s | backend=%s | bucket=%s', VERSION, ROOT, ENV_FILE, os.getenv('DATA_BACKEND'), os.getenv('GCS_BUCKET') if database.is_cloud() else '(local)')

@app.middleware('http')
async def protect_writes(request: Request, call_next):
    # Basic credentials may be sent automatically by browsers. A custom header
    # prevents cross-origin form submissions; no CORS permissions are enabled.
    if os.getenv('DEMO_PASSWORD') and request.url.path.startswith('/api/') and request.method in {'POST', 'PUT', 'DELETE', 'PATCH'}:
        if request.headers.get('X-Smart-Expense') != '1':
            return JSONResponse(status_code=403, content={'detail': 'Missing application request header'})
    response = await call_next(request)
    if request.url.path.startswith('/api/') or request.url.path.startswith('/static/') or request.url.path in {'/', '/upload', '/transactions'}:
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Smart-Expense-Version'] = VERSION
    return response

@app.get('/')
def dashboard():
    return FileResponse(WEB / 'index.html', headers={'Cache-Control': 'no-cache'})

@app.get('/upload')
def upload_page():
    return FileResponse(WEB / 'upload.html', headers={'Cache-Control': 'no-cache'})

@app.get('/transactions')
def transactions():
    return FileResponse(WEB / 'transactions.html', headers={'Cache-Control': 'no-cache'})

@app.get('/api/status')
def app_status():
    result = storage.connection_status()
    return {'version': VERSION, **result}

@app.get('/api/categories')
def categories():
    return CATEGORIES

async def read_receipt(file: UploadFile):
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, 'Maximum image size: 8 MB')
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.width * image.height > Image.MAX_IMAGE_PIXELS or image.format not in {'JPEG', 'PNG'}:
                raise ValueError('Invalid dimensions or format')
            mime = 'image/png' if image.format == 'PNG' else 'image/jpeg'
            image.verify()
    except (UnidentifiedImageError, ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, 'Please upload a valid PNG or JPEG image (max 25 MP)')
    return content, mime

@app.exception_handler(storage.StorageConnectionError)
def storage_error_handler(request, exc):
    return JSONResponse(status_code=503, content={'detail': str(exc)})

@app.exception_handler(database.ConflictError)
def conflict_handler(request, exc):
    return JSONResponse(status_code=409, content={'detail': str(exc)})

@app.exception_handler(KeyError)
def missing_handler(request, exc):
    return JSONResponse(status_code=404, content={'detail': 'Expense not found'})


def persist_expense(expense, content=None, mime=None, source='manual'):
    expense_id = str(uuid4())
    record = expense.model_dump(mode='json') | {
        'expense_id': expense_id, 'created_at': datetime.now(timezone.utc).isoformat(),
        'receipt_key': None, 'source': source,
    }
    if content is not None:
        record['receipt_key'] = storage.save_receipt(expense_id, content, mime)
    # GCS receipt and ledger are separate objects. If a write outcome is uncertain,
    # retain the image rather than risk deleting a receipt referenced by a saved record.
    return storage.cloud_operation(database.save_expense)(record)

@app.post('/api/parse')
def parse_receipt(file: UploadFile = File(...), auto_save: bool = Form(False)):
    # Synchronous worker: avoid blocking async event loop with OCR network calls.
    import anyio
    content, mime = anyio.from_thread.run(read_receipt, file)
    try:
        result = ocr.extract_receipt(content, mime)
        text, content, mime = result.text, result.content, result.mime
    except Exception:
        log.exception('Vision OCR failed')
        raise HTTPException(502, 'Vision OCR failed. Check ADC, API, billing and IAM; see server logs.')
    draft = summarize_invoice(text)
    category, classification = classify_hybrid(text, draft.vendor_name)
    draft.expense_category = category
    saved = None
    if auto_save:
        try:
            expense = Expense.model_validate(draft.model_dump())
        except ValidationError:
            pass
        else:
            if expense.total_amount > 0 and expense.expense_category != 'Others':
                saved = persist_expense(expense, content, mime, source='auto')
    return {'expense': draft.model_dump(mode='json'), 'ocr_text': text,
            'classifier': classification['source'], 'classification': classification, 'saved': saved,
            'orientation': {'rotation_degrees': result.rotation, 'exif_corrected': result.exif_corrected, 'reocr': result.reocr},
            'preprocessing': {'cropped': result.cropped, 'denoised': result.denoised, 'crop_box': result.crop_box, 'reverted': result.preprocessing_reverted},
            'corrected_image': {'mime': mime, 'base64': base64.b64encode(content).decode('ascii')} if result.changed else None}

@app.get('/api/expenses')
def expenses():
    return storage.cloud_operation(database.list_expenses)()

@app.post('/api/expenses', status_code=201)
def create_expense(payload: str = Form(...), file: UploadFile | None = File(None)):
    import anyio
    try:
        expense = Expense.model_validate_json(payload)
        if not expense.vendor_name.strip():
            raise ValueError('Blank vendor')
    except (ValidationError, ValueError):
        raise HTTPException(422, 'Enter a vendor, valid date and non-negative amount and valid currency code.')
    content, mime = (anyio.from_thread.run(read_receipt, file) if file else (None, None))
    if content is not None:
        content, mime, _ = normalize_exif(content, mime)
    return persist_expense(expense, content, mime)

@app.put('/api/expenses/{expense_id}')
def edit_expense(expense_id: UUID, expense: Expense):
    return storage.cloud_operation(database.update_expense)(str(expense_id), expense.model_dump(mode='json') | {
        'updated_at': datetime.now(timezone.utc).isoformat()})

@app.delete('/api/expenses/{expense_id}')
def remove_expense(expense_id: UUID):
    record = storage.cloud_operation(database.delete_expense)(str(expense_id))
    cleanup_pending = False
    if record.get('receipt_key'):
        try:
            storage.delete_receipt(record['receipt_key'])
        except Exception:
            cleanup_pending = True
            log.exception('Receipt cleanup failed')
    return {'deleted': True, 'receipt_cleanup_pending': cleanup_pending}

@app.get('/api/expenses/{expense_id}/receipt')
def receipt_image(expense_id: UUID):
    record = storage.cloud_operation(database.get_expense)(str(expense_id))
    key = record.get('receipt_key')
    if not key:
        raise HTTPException(404, 'Receipt not available')
    return Response(storage.read_receipt(key), media_type='image/png' if key.endswith('.png') else 'image/jpeg',
                    headers={'Cache-Control': 'private, no-store'})
