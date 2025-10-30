from __future__ import annotations

import io
import json
import time

import pytest

from typing import TYPE_CHECKING

import pytest

from pytest_print import Formatter

if TYPE_CHECKING:
    from pytest_print import PrettyPrinter, PrettyPrinterFactory
from Source.MockS3 import main as mocks3_main
from Source.MockS3.bucket import BucketManager
from Source.CSVProcessor import main as csv_main
from Source.CSVProcessor.tasks import pull as pull_mod
from Source.CSVProcessor.tasks import process as process_mod

@pytest.fixture(scope="session")
def pretty(create_pretty_printer: PrettyPrinterFactory) -> PrettyPrinter:
    formatter = Formatter(
      indentation=" I ",
      head=" H ",
      space=" S ",
      icon="🧹",
      timer_fmt="[{elapsed:.5f}]",
     )
    return create_pretty_printer(formatter=formatter)

class FakeResponse:
    def __init__(self, flask_resp):
        self._resp = flask_resp
        self.status_code = flask_resp.status_code
        self.text = flask_resp.get_data(as_text=True)

    def json(self):
        try:
            return self._resp.get_json()
        except Exception:
            return {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=8192):
        data = self._resp.get_data()
        for i in range(0, len(data), chunk_size):
            yield data[i:i+chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeRequests:
    def __init__(self, mock_client, base_url):
        self._client = mock_client
        self._base = base_url.rstrip('/')

    def put(self, url, headers=None, data=None, json=None, timeout=None):
        path = url.replace(self._base, '')
        # ensure leading slash
        if not path.startswith('/'):
            path = '/' + path
        resp = self._client.put(path, headers=headers or {}, data=data)
        return FakeResponse(resp)

    def get(self, url, stream=False, timeout=None, headers=None):
        path = url.replace(self._base, '')
        if not path.startswith('/'):
            path = '/' + path
        resp = self._client.get(path, headers=headers or {})
        return FakeResponse(resp)


@pytest.mark.integration
def test_batch_processing_integration(tmp_path, monkeypatch,pretty: PrettyPrinter):
    pretty("Starting test")
    # Set up isolated MockS3 storage
    data_root = tmp_path / 'mock_storage'
    bm = BucketManager(root_path=str(data_root))
    monkeypatch.setattr(mocks3_main, 'BUCKET_MANAGER', bm)

    mock_client = mocks3_main.app.test_client()
    csv_client = csv_main.app.test_client()

    # Patch CSVProcessor settings to point to mock base and patch requests used in modules
    base = str(csv_main.Settings.bucket_url)
    fake_reqs = FakeRequests(mock_client, base)
    monkeypatch.setattr(csv_main, 'requests', fake_reqs)
    monkeypatch.setattr(pull_mod, 'requests', fake_reqs)
    monkeypatch.setattr(process_mod, 'requests', fake_reqs)

    # Make task delays synchronous in tests
    monkeypatch.setattr(process_mod, 'process_chunk', process_mod.process_chunk)
    monkeypatch.setattr(process_mod, 'upload_metadata', process_mod.upload_metadata)

    def sync_delay(payload):
        return process_mod.process_chunk.run(None, payload)

    def sync_upload(path_key, metadata):
        return process_mod.upload_metadata.run(None, path_key, metadata)

    monkeypatch.setattr(process_mod.process_chunk, 'delay', sync_delay)
    monkeypatch.setattr(process_mod.upload_metadata, 'delay', sync_upload)

    # Helper to upload a CSV via CSVProcessor /upload endpoint
    def upload_csv(content, filename='data.csv'):
        data = {
            'file': (io.BytesIO(content.encode('utf-8')), filename)
        }
        resp = csv_client.post('/upload', data=data, content_type='multipart/form-data')
        assert resp.status_code == 202
        return resp.get_json().get('Metadata', {})

    # Ensure the destination bucket exists so uploads succeed
    mock_client.put('/bucket/my-bucket')

    # Good CSV -> processed
    good_csv = """sensor_id,timestamp,value
sensor-A,2025-10-01T08:12:03Z,23.5
sensor-B,2025-10-01T08:12:07Z,19.87
"""
    md = upload_csv(good_csv, 'good.csv')
    file_id = md.get('ID')
    if not file_id:
        # Fallback: fetch metadata directly from MockS3 for the known upload key
        headers = {
            "Authorization": f"Credential={csv_main.Settings.mock_access_key},Signature=lookup",
            "x-amz-date": "",
        }
        mr = mock_client.get('/bucket/my-bucket/folder/file.txt/metadata', headers=headers)
        assert mr.status_code == 200
        file_id = mr.get_json().get('id')
    assert file_id

    # Trigger polling which will process the queued messages
    pull_mod.poll_sqs.run(None)

    # Query metadata by id
    tries = 3
    while tries > 0:
        mresp = csv_client.get(f'/metadata/{file_id}')
        pretty(f"Metadata response status: {mresp.status_code}, content: {mresp.text}")
        assert mresp.status_code == 200
        body = mresp.get_json()
        if "status" not in body.get('metadata', {}):
            time.sleep(1)
            pretty("Waiting for processing...")
            pretty(body)
            tries -= 1
            continue
        status = body['metadata']['custom']['status']
        if status in ('processed', 'failed'):
            break
        time.sleep(0.1)  # wait a bit before retrying
        tries -= 1
    assert mresp.status_code == 200
    body = mresp.get_json()
    pretty(body)
    assert body['metadata']['custom']['status'] == 'processed'

    # Partial CSV -> partial
    partial_csv = """sensor_id,timestamp,value
sensor-A,2025-10-01T08:12:03Z,23.5
malformed row without commas
sensor-B,2025-10-01T08:12:07Z,19.87
"""
    md2 = upload_csv(partial_csv, 'partial.csv')
    fid2 = md2.get('ID')
    assert fid2
    pull_mod.poll_sqs.run(None)
      # Query metadata by id
    tries = 3
    while tries > 0:
        r2 = csv_client.get(f'/metadata/{fid2}')
        assert r2.status_code == 200
        body = r2.get_json()
        if "status" not in body.get('metadata', {}):
            time.sleep(1)
            pretty("Waiting for processing...")
            pretty(body)
            tries -= 1
            continue
        status = body['metadata']['custom']['status']
        if status in ('processed', 'failed'):
            break
        time.sleep(0.1)  # wait a bit before retrying
        tries -= 1
    assert r2.status_code == 200
    assert r2.get_json()['metadata']['custom']['status'] in ('partial', 'processed')

    # Bad CSV -> fail (empty file)
    bad_csv = """
"""
    md3 = upload_csv(bad_csv, 'bad.csv')
    fid3 = md3.get('ID')
    assert fid3
    pull_mod.poll_sqs.run(None)
          # Query metadata by id
    tries = 3
    while tries > 0:
        r3 = csv_client.get(f'/metadata/{fid3}')
        assert r3.status_code == 200
        body = r3.get_json()
        if "status" not in body.get('metadata', {}):
            time.sleep(1)
            pretty("Waiting for processing...")
            pretty(body)
            tries -= 1
            continue
        status = body['metadata']['custom']['status']
        if status in ('processed', 'failed'):
            break
        time.sleep(0.1)  # wait a bit before retrying
        tries -= 1
    # empty CSV should mark failed
    assert r3.status_code == 200
    pretty(r3.get_json())
    assert r3.get_json()['metadata']['custom']['status'] == 'failed'
