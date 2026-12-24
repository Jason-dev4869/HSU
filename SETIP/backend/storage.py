import os
from pathlib import Path
from functools import lru_cache
from .database import DATA_DIR, is_cloud

@lru_cache(maxsize=1)
def bucket():
    from google.cloud import storage
    name = os.environ['GCS_BUCKET']
    return storage.Client(project=os.getenv('GOOGLE_CLOUD_PROJECT', 'aidtnp-w10')).bucket(name)

def save_receipt(expense_id: str, content: bytes, mime: str) -> str:
    suffix = '.png' if mime == 'image/png' else '.jpg'
    key = f'receipts/{expense_id}{suffix}'
    if is_cloud():
        bucket().blob(key).upload_from_string(content, content_type=mime, if_generation_match=0)
    else:
        path = DATA_DIR / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return key

def delete_receipt(key):
    if is_cloud():
        bucket().blob(key).delete()
    else:
        (DATA_DIR / key).unlink(missing_ok=True)


def read_receipt(key):
    if is_cloud():
        return bucket().blob(key).download_as_bytes()
    return (DATA_DIR / key).read_bytes()


class StorageConnectionError(Exception):
    """Sanitized cloud storage failure for API clients."""


def storage_error_message(exc):
    name = type(exc).__name__
    hints = {
        'DefaultCredentialsError': 'ADC missing. Run gcloud auth application-default login.',
        'RefreshError': 'ADC expired or invalid. Sign in again.',
        'Forbidden': 'Permission denied. Check bucket IAM, Billing and the ADC account.',
        'PermissionDenied': 'Permission denied. Check bucket IAM and the ADC account.',
        'NotFound': 'Bucket or object not found. Check GCS_BUCKET.',
        'BadRequest': 'Storage request rejected. Check project, bucket and billing configuration.',
        'ModuleNotFoundError': 'Install google-cloud-storage from requirements.txt.',
    }
    return f'Cloud Storage: {name}. {hints.get(name, "See server logs or run python check_storage.py.")}'


def connection_status():
    """Perform an actual list request, without requiring bucket metadata privileges."""
    mode = 'gcp' if is_cloud() else 'local'
    result = {'backend': mode, 'project': os.getenv('GOOGLE_CLOUD_PROJECT'),
              'bucket': os.getenv('GCS_BUCKET') if mode == 'gcp' else None}
    if mode == 'local':
        return result | {'connected': None, 'message': 'Local SQLite; no Cloud Storage requests.'}
    try:
        next(iter(bucket().list_blobs(max_results=1, timeout=5, retry=None)), None)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('Cloud Storage list probe failed')
        return result | {'connected': False, 'message': storage_error_message(exc)}
    return result | {'connected': True, 'message': 'Cloud Storage list request succeeded (write not tested).'}


def cloud_operation(fn):
    """Preserve expected ledger errors, expose sanitized unexpected storage failures."""
    from functools import wraps
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (KeyError, StorageConnectionError):
            raise
        except Exception as exc:
            from .database import ConflictError
            if not is_cloud() or isinstance(exc, ConflictError):
                raise
            import logging
            logging.getLogger(__name__).exception('Cloud Storage operation failed: %s', fn.__name__)
            raise StorageConnectionError(storage_error_message(exc)) from exc
    return wrapped

# Wrap public receipt operations; database entry points are wrapped in main.py.
save_receipt = cloud_operation(save_receipt)
read_receipt = cloud_operation(read_receipt)
delete_receipt = cloud_operation(delete_receipt)
