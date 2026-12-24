"""Shared configuration for the web application and diagnostic command."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / '.env'

def load_settings():
    # Explicit path; real environment variables take precedence (e.g. Cloud Run).
    load_dotenv(ENV_FILE, override=False)
    os.environ.setdefault('DATA_BACKEND', 'gcp')
    os.environ.setdefault('GOOGLE_CLOUD_PROJECT', 'aidtnp-w10')
    os.environ.setdefault('GCS_BUCKET', 'smart-expense-tracker-bucket')
