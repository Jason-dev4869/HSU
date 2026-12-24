import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
import main
from backend import storage

class StorageStatusTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    @patch.dict('os.environ', {'DATA_BACKEND':'local','DEMO_PASSWORD':''})
    def test_local(self):
        data = self.client.get('/api/status').json()
        self.assertEqual(data['backend'], 'local')
        self.assertIsNone(data['connected'])
        self.assertEqual(data['version'], '0.4.2')

    @patch.dict('os.environ', {'DATA_BACKEND':'gcp','GCS_BUCKET':'smart-expense-tracker-bucket','DEMO_PASSWORD':''})
    @patch('backend.storage.bucket')
    def test_cloud_probe(self, factory):
        cloud = factory.return_value
        cloud.list_blobs.return_value = iter([])
        data = self.client.get('/api/status').json()
        self.assertTrue(data['connected'])
        self.assertEqual(data['bucket'], 'smart-expense-tracker-bucket')
        cloud.list_blobs.assert_called_once_with(max_results=1, timeout=5, retry=None)

    @patch.dict('os.environ', {'DATA_BACKEND':'gcp','GCS_BUCKET':'smart-expense-tracker-bucket','DEMO_PASSWORD':''})
    @patch('backend.storage.bucket', side_effect=RuntimeError('private details'))
    def test_cloud_probe_failure(self, factory):
        with self.assertLogs('backend.storage', level='ERROR'):
            data = self.client.get('/api/status').json()
        self.assertFalse(data['connected'])
        self.assertNotIn('private details',data['message'])

    def test_no_store(self):
        for url in ['/', '/upload', '/transactions','/static/js/app.js']:
            r=self.client.get(url)
            self.assertEqual(r.status_code,200)
            self.assertIn('no-store',r.headers['cache-control'])
            self.assertEqual(r.headers['x-smart-expense-version'],'0.4.2')
