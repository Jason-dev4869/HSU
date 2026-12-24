"""Verify the app's actual GCS credentials, list permission and optional object CRUD."""
import argparse
import json
import sys
from uuid import uuid4
from backend.config import ENV_FILE, load_settings
from backend import storage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Create, read, update and delete one temporary diagnostic object.')
    args = parser.parse_args()
    load_settings()
    print(f'Configuration: {ENV_FILE}')
    state = storage.connection_status()
    print(json.dumps(state, indent=2))
    if state['connected'] is not True:
        return 1
    if not args.write:
        return 0
    name = f'_diagnostics/{uuid4()}.json'
    blob = storage.bucket().blob(name)
    created = False
    generation = None
    ok = True
    try:
        blob.upload_from_string('{"test":1}', content_type='application/json', if_generation_match=0, timeout=15)
        created = True
        generation = blob.generation
        assert json.loads(blob.download_as_bytes(if_generation_match=generation, timeout=15)) == {'test':1}
        blob.upload_from_string('{"test":2}', content_type='application/json', if_generation_match=generation, timeout=15)
        generation = blob.generation
        assert json.loads(blob.download_as_bytes(if_generation_match=generation, timeout=15)) == {'test':2}
        print('Create / read / update: OK')
    except Exception as exc:
        print(storage.storage_error_message(exc), file=sys.stderr)
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        ok = False
    finally:
        if created and generation is not None:
            try:
                blob.delete(if_generation_match=generation, timeout=15)
                print('Delete: OK')
            except Exception as exc:
                print(f'Cleanup failed for {name}: {exc}', file=sys.stderr)
                ok = False
        elif not ok:
            print(f'If a write had an uncertain outcome, check {name} in the bucket.', file=sys.stderr)
    return 0 if ok else 1

if __name__ == '__main__':
    sys.exit(main())
