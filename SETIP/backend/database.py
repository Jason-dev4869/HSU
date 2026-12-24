"""Expense ledger: SQLite locally, one JSON object per expense in GCS."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / 'data'
PREFIX = 'expenses/'

class ConflictError(Exception):
    pass

def is_cloud():
    return os.getenv('DATA_BACKEND', 'local') == 'gcp'

def connect():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / 'expenses.sqlite3')
    conn.execute('CREATE TABLE IF NOT EXISTS expenses (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    return conn

def _blob(expense_id):
    from .storage import bucket
    return bucket().blob(f'{PREFIX}{expense_id}.json')

def _encode(record):
    return json.dumps(record, ensure_ascii=False, indent=2)

def _cloud_read(expense_id):
    from google.api_core.exceptions import NotFound, PreconditionFailed
    blob = _blob(expense_id)
    try:
        blob.reload()
        generation = blob.generation
        return json.loads(blob.download_as_bytes(if_generation_match=generation)), generation
    except NotFound:
        raise KeyError(expense_id) from None
    except PreconditionFailed:
        raise ConflictError('Record changed; reload and retry.') from None

def get_expense(expense_id):
    if is_cloud():
        return _cloud_read(expense_id)[0]
    with closing(connect()) as conn:
        row = conn.execute('SELECT payload FROM expenses WHERE id=?', (expense_id,)).fetchone()
    if row is None:
        raise KeyError(expense_id)
    return json.loads(row[0])

def save_expense(record):
    if is_cloud():
        from google.api_core.exceptions import PreconditionFailed
        try:
            _blob(record['expense_id']).upload_from_string(_encode(record), content_type='application/json', if_generation_match=0)
        except PreconditionFailed:
            raise ConflictError('Record already exists.') from None
    else:
        with closing(connect()) as conn, conn:
            try:
                conn.execute('INSERT INTO expenses VALUES (?, ?)', (record['expense_id'], _encode(record)))
            except sqlite3.IntegrityError:
                raise ConflictError('Record already exists.') from None
    return record

def list_expenses():
    if is_cloud():
        from .storage import bucket
        from google.api_core.exceptions import NotFound, PreconditionFailed
        records = []
        for blob in bucket().list_blobs(prefix=PREFIX):
            if not blob.name.endswith('.json'):
                continue
            expense_id = blob.name[len(PREFIX):-5]
            try:
                records.append(json.loads(blob.download_as_bytes(if_generation_match=blob.generation)))
            except NotFound:
                continue
            except PreconditionFailed:
                try:
                    records.append(get_expense(expense_id))
                except KeyError:
                    continue
    else:
        with closing(connect()) as conn:
            records = [json.loads(row[0]) for row in conn.execute('SELECT payload FROM expenses')]
    return sorted(records, key=lambda item: (item['date'], item['created_at']), reverse=True)

def update_expense(expense_id, values):
    if is_cloud():
        from google.api_core.exceptions import PreconditionFailed, NotFound
        record, generation = _cloud_read(expense_id)
        record.update(values)
        try:
            _blob(expense_id).upload_from_string(_encode(record), content_type='application/json', if_generation_match=generation)
        except (PreconditionFailed, NotFound):
            raise ConflictError('Record changed; reload and retry.') from None
    else:
        with closing(connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM expenses WHERE id=?', (expense_id,)).fetchone()
            if row is None:
                raise KeyError(expense_id)
            record = json.loads(row[0])
            record.update(values)
            conn.execute('UPDATE expenses SET payload=? WHERE id=?', (_encode(record), expense_id))
    return record

def delete_expense(expense_id):
    if is_cloud():
        from google.api_core.exceptions import PreconditionFailed, NotFound
        record, generation = _cloud_read(expense_id)
        try:
            _blob(expense_id).delete(if_generation_match=generation)
        except (PreconditionFailed, NotFound):
            raise ConflictError('Record changed; reload and retry.') from None
    else:
        with closing(connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT payload FROM expenses WHERE id=?', (expense_id,)).fetchone()
            if row is None:
                raise KeyError(expense_id)
            record = json.loads(row[0])
            conn.execute('DELETE FROM expenses WHERE id=?', (expense_id,))
    return record
