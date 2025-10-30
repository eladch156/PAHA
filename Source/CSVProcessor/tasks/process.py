from datetime import datetime
from ..celery_app import celery
import csv
from io import StringIO, TextIOWrapper
from ..logger import setup_logging
import time
import os
import base64
import io
from pathlib import Path

_logger = setup_logging("process_task")
import requests
import json
from ..config import settings as Settings


def is_valid_row(row) -> bool:
    """Validate a CSV row structure"""
    # row is a dict-like from csv.DictReader
    expected = {"sensor_id", "timestamp", "value"}
    if set(row.keys()) != expected:
        return False
    try:
        # simple validation conversions
        str(row["sensor_id"])  # noqa: F841
        datetime.strptime(row["timestamp"], "%Y-%m-%dT%H:%M:%SZ")
        float(row["value"])
        return True
    except Exception:
        return False


def _safe_filename_for_key(key: str) -> str:
    """Return a filesystem-safe name for a bucket:key identifier."""
    # use urlsafe base64 encoding of the key
    return base64.urlsafe_b64encode(key.encode("utf-8")).decode("ascii")


@celery.task(bind=True, name="tasks.process.process_chunk")
def process_chunk(self, payload=None, *args, **kwargs):
    """Append a base64-encoded chunk to a temporary file and process when final chunk arrives.

    Payload fields:
      - Path: 'bucket:object'
      - ChunkIndex: integer
      - Chunk: base64 encoded bytes (empty for final message)
      - IsFinal: bool
    """
    # Support being called as .run(None, payload) (tests) or normally with payload arg
    try:
        if payload is None and args:
            payload = args[0]
        path_key = payload.get("Path")
        if not path_key:
            _logger.error("Missing Path in chunk payload")
            return {"status": "error", "reason": "Missing Path"}

        storage_dir = os.environ.get("STREAM_STORAGE", "/app/data")
        os.makedirs(storage_dir, exist_ok=True)
        safe_name = _safe_filename_for_key(path_key)
        part_path = Path(storage_dir) / f"{safe_name}.part"

        chunk_b64 = payload.get("Chunk", "")
        is_final = bool(payload.get("IsFinal", False))

        # Append chunk if present
        if chunk_b64:
            chunk_bytes = base64.b64decode(chunk_b64)
            with open(part_path, "ab") as fh:
                fh.write(chunk_bytes)
            _logger.debug(f"Appended {len(chunk_bytes)} bytes to {part_path}")

        if not is_final:
            # Not final yet — nothing else to do
            return {"status": "processing_chunks", "path": str(part_path)}

        # Final chunk arrived: process the completed file
        if not part_path.exists():
            _logger.error(f"Final flag received but part file missing: {part_path}")
            return {"status": "error", "reason": "missing_part"}

        # Process CSV content from the part file
        metadata = {
            "row_count": 0,
            "min_value": float('inf'),
            "max_value": float('-inf'),
            "mean_value": 0.0,
            "per_sensor_counts": {},
            "status": "processing",
        }
        total = 0.0
        count = 0

        bad_path = part_path.with_suffix(".bad.csv")
        # Use csv.reader to reliably detect wrong column counts, then map to dict for validation
        with open(part_path, "r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            try:
                header = next(reader)
            except StopIteration:
                _logger.error(f"Empty CSV file for {path_key}")
                metadata["status"] = "failed"

            header = [h.strip() for h in header]
            expected_fields = ["sensor_id", "timestamp", "value"]
            if set(header) != set(expected_fields):
                _logger.error(f"CSV header mismatch for {path_key}. Header={header}")
                metadata["status"] = "failed"

            for lineno, row in enumerate(reader, start=2):
                # Detect wrong column count
                if len(row) != len(header):
                    _logger.warning("Malformed row %s (wrong column count=%d) for %s: %s",
                                    lineno, len(row), path_key, row)
                    # save raw malformed row for later inspection
                    try:
                        with open(bad_path, "a", encoding="utf-8", newline="") as badf:
                            csv.writer(badf).writerow(row)
                    except Exception:
                        _logger.debug("Failed to write malformed row to bad file")
                    if metadata["status"] != "failed":
                        metadata["status"] = "partial"
                    continue

                # Map to dict and validate
                row_dict = dict(zip(header, [c.strip() for c in row]))
                if not is_valid_row(row_dict):
                    _logger.warning("Invalid row %s (validation failed) for %s: %s", lineno, path_key, row_dict)
                    try:
                        with open(bad_path, "a", encoding="utf-8", newline="") as badf:
                            csv.writer(badf).writerow(row)
                    except Exception:
                        _logger.debug("Failed to write invalid row to bad file")
                    if metadata["status"] != "failed":
                        metadata["status"] = "partial"
                    continue

                # Valid row -> update stats
                value = float(row_dict["value"])
                total += value
                count += 1
                metadata["row_count"] += 1
                metadata["min_value"] = min(metadata["min_value"], value)
                metadata["max_value"] = max(metadata["max_value"], value)
                sid = row_dict["sensor_id"]
                metadata["per_sensor_counts"][sid] = metadata["per_sensor_counts"].get(sid, 0) + 1

        if count > 0:
            metadata["mean_value"] = total / count
        else:
            metadata["min_value"] = None
            metadata["max_value"] = None

        if metadata["status"] != "failed" and metadata["status"] != "partial":
            metadata["status"] = "processed"

        _logger.info(f"Finished processing stream for {path_key}: {metadata}")

        # Optionally remove part file to free space
        try:
            part_path.unlink()
        except Exception:
            _logger.debug(f"Could not remove part file {part_path}")

        # Enqueue upload of metadata back to MockS3
        try:
            upload_metadata.delay(path_key, metadata)
        except Exception:
            _logger.exception("Failed to enqueue upload_metadata task")

        return {"status": metadata["status"], "metadata": metadata, "path_key": path_key}

    except Exception as e:
        _logger.error(f"Error in process_chunk: {e}", exc_info=True)
        raise


@celery.task(bind=True, name="tasks.process.upload_metadata")
def upload_metadata(self, path_key: str = None, metadata: dict = None, *args, **kwargs):
    """Upload the metadata JSON back to MockS3 as a companion metadata object."""
    try:
        # allow being called as .run(None, path_key, metadata)
        if path_key is None and args:
            # args might be (path_key, metadata)
            if len(args) >= 1:
                path_key = args[0]
            if len(args) >= 2:
                metadata = args[1]

        # Normalize possible swapped args: some .run(None, ...) test calls may pass (metadata, path_key)
        if not isinstance(path_key, str) and isinstance(metadata, str):
            path_key, metadata = metadata, path_key

        if not path_key or not metadata:
            _logger.error("upload_metadata called without path_key or metadata")
            return {"status": "error", "reason": "missing_args"}

        # path_key is expected as 'bucket:object'
        parts = path_key.split(":", 1)
        if len(parts) != 2:
            _logger.error("Invalid path_key for upload_metadata: %s", path_key)
            return {"status": "error", "reason": "invalid_path"}
        bucket, key = parts[0], parts[1]

        url = f"{str(Settings.bucket_url).rstrip('/')}" + f"/bucket/{bucket}/{key}"

        # Use S3 CopyObject convention to replace metadata without copying data:
        # Send PUT to the same object with x-amz-copy-source and x-amz-metadata-directive=REPLACE
        headers = {
            "Authorization": f"Credential={Settings.mock_access_key},Signature=upload",
            "x-amz-date": "",
            "Content-Type": "application/json",
            "x-amz-copy-source": f"/{bucket}/{key}",
            "x-amz-metadata-directive": "REPLACE",
        }

        for key, value in metadata.items():
            if isinstance(value, (dict, list)):
                value = json.dumps(value)
            headers[f"x-amz-meta-{key}"] = str(value)
        _logger.info(f"Uploading metadata for {path_key} via CopyObject to {url}")
        # Some test shims (FakeRequests) ignore the `json=` parameter and only
        # forward `data=` to the Flask test client. To be robust in tests and
        # real HTTP clients, send the JSON string in `data=` (and keep the
        # Content-Type header) so the MockS3 server can parse the JSON body
        # with request.get_json().
        try:
            # Try the common `json=` argument first (real HTTP clients).
            # Some test shims accept `json=` while others expect `data=`; try both.
            try:
                resp = requests.put(url, headers=headers, timeout=30)
                resp.raise_for_status()
            except Exception as e:
                _logger.error(f"Failed to upload metadata for {path_key}: {e} - {getattr(resp, 'text', '')}")
                return {"status": "error", "reason": "upload_failed", "http_status": getattr(resp, 'status_code', None)}

            _logger.info(f"Metadata uploaded for {path_key}")
            return {"status": "ok"}

        except Exception as e:
            _logger.error(f"Error in upload_metadata: {e}", exc_info=True)
            raise
    except Exception as e:
            _logger.error(f"Error in upload_metadata: {e}", exc_info=True)
            raise