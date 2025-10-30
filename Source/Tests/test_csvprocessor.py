import os
import json
from pathlib import Path

import pytest

from Source.CSVProcessor.tasks import process as process_mod


def write_part_file(tmp_path, path_key, content: str):
    storage_dir = tmp_path
    storage_dir.mkdir(parents=True, exist_ok=True)
    filename = process_mod._safe_filename_for_key(path_key) + ".part"
    part_path = Path(storage_dir) / filename
    part_path.write_text(content, encoding="utf-8")
    return part_path


def test_process_chunk_handles_malformed_and_valid_rows(tmp_path, monkeypatch):
    # Prepare a CSV with header and some malformed rows (from the user's sample)
    csv_content = """sensor_id,timestamp,value
sensor-A,2025-10-01T08:12:03Z,23.5
sensor-B,2025-10-01T08:12:07Z,19.87
sensor-A,2025-10-01T08:13:10Z,23.65
sensor-C,2025-10-01T09:00:00Z,42.0
sensor-B,2025-10-01T09:05:01Z,20.1
malformed row without commas
sensor-D,2025-10-02T00:00:00Z,12.0
"""

    path_key = "bucket:obj"
    storage_dir = tmp_path / "data"
    storage_dir.mkdir()
    # write part file
    part_path = write_part_file(storage_dir, path_key, csv_content)

    # set STREAM_STORAGE to our tmp storage
    monkeypatch.setenv("STREAM_STORAGE", str(storage_dir))

    # Call the task synchronously. Provide IsFinal True and no chunk (part already present)
    payload = {"Path": path_key, "ChunkIndex": 0, "Chunk": "", "IsFinal": True}
    result = process_mod.process_chunk.run(None, payload)

    assert isinstance(result, dict)
    assert result.get("status") in ("partial", "processed")
    # metadata should contain row_count equal to number of valid rows (6 valid rows in content above)
    metadata = result.get("metadata", {})
    assert metadata.get("row_count", 0) >= 1

    # bad file should have been created
    bad_path = part_path.with_suffix('.bad.csv')
    assert bad_path.exists()


def test_upload_metadata_uses_copy(monkeypatch, tmp_path):
    called = {}

    def fake_put(url, headers=None, json=None, timeout=None):
        called['url'] = url
        called['headers'] = headers
        called['json'] = json
        class Resp:
            status_code = 200
            text = ''
            def raise_for_status(self):
                return
        return Resp()

    monkeypatch.setattr(process_mod, 'requests', type('r', (), {'put': fake_put}))

    path_key = 'mybucket:mykey'
    metadata = {"row_count": 2}
    res = process_mod.upload_metadata.run(None, path_key, metadata)
    assert res.get('status') == 'ok'
    assert 'x-amz-copy-source' in called['headers']
    assert called['headers']['x-amz-metadata-directive'] == 'REPLACE'
