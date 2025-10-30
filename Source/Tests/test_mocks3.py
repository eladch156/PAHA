import json
import os
import tempfile
from pathlib import Path

import pytest

from Source.MockS3 import main as mocks3_main
from Source.MockS3.bucket import BucketManager


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Use a temporary root for the BucketManager so tests are isolated
    data_root = tmp_path / "mock_storage"
    bm = BucketManager(root_path=str(data_root))
    monkeypatch.setattr(mocks3_main, "BUCKET_MANAGER", bm)
    app = mocks3_main.app
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_create_and_list_bucket(client):
    rv = client.put("/bucket/test-bucket")
    assert rv.status_code == 201

    rv = client.get("/buckets")
    assert rv.status_code == 200
    data = rv.get_json()
    assert "test-bucket" in data.get("Buckets", [])


def test_upload_download_and_metadata(client):
    # create bucket
    client.put("/bucket/data-bucket")

    # upload object
    headers = {
        "Authorization": "Credential=SomethingRandom,Signature=aaaa",
        "x-amz-date": "",
        "Content-Type": "application/octet-stream",
    }
    payload = b"hello world"
    rv = client.put("/bucket/data-bucket/myfile.txt", headers=headers, data=payload)
    assert rv.status_code == 200

    # download
    rv = client.get("/bucket/data-bucket/myfile.txt", headers=headers)
    assert rv.status_code == 200
    assert rv.data == payload

    # metadata
    rv = client.get("/bucket/data-bucket/myfile.txt/metadata", headers=headers)
    assert rv.status_code == 200
    meta = rv.get_json()
    assert meta.get("id") is not None


def test_copy_object_replace_metadata_and_delete(client):
    # create source and upload
    client.put("/bucket/src-bucket")
    headers = {
        "Authorization": "Credential=SomethingRandom,Signature=aaaa",
        "x-amz-date": "",
        "Content-Type": "application/octet-stream",
    }
    rv = client.put("/bucket/src-bucket/object.txt", headers=headers, data=b"data")
    assert rv.status_code == 200

    # copy to dest bucket that does not exist (should be auto-created)
    copy_headers = {
        "Authorization": "Credential=SomethingRandom,Signature=aaaa",
        "x-amz-copy-source": "/src-bucket/object.txt",
        "x-amz-metadata-directive": "REPLACE",
        "x-amz-meta-note": "copied",
        "Content-Type": "application/json",
    }
    rv = client.put("/bucket/dest-bucket/object.txt", headers=copy_headers)
    assert rv.status_code == 200

    # metadata should be available
    rv = client.get("/bucket/dest-bucket/object.txt/metadata", headers=headers)
    assert rv.status_code == 200
    meta = rv.get_json()
    assert meta.get("custom").get("note") == "copied"

    # delete
    rv = client.delete("/bucket/dest-bucket/object.txt", headers=headers)
    assert rv.status_code == 200
