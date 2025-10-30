from ..celery_app import celery
from ..logger import setup_logging
import requests
from ..config import settings as Settings
from .process import process_chunk
import base64
import os

_logger = setup_logging("pull_task")


@celery.task(bind=True, name="tasks.pull.poll_sqs")
def poll_sqs(self, *args, **kwargs):
    """Poll the SQS API, then stream the object and send chunks to the processing task.

    This implementation streams from the MockS3 endpoint and sends base64-encoded
    chunk payloads to a Celery task so the worker can append them and perform the
    final processing when the last chunk arrives.
    """
    _logger.info("Polling the SQS API to get the CSV...")
    headers = {
        "Authorization": f"Credential={Settings.mock_access_key},Signature=aaaa",
        "x-amz-date": "",
    }
    try:
        # Ensure URL parts are strings (Settings.bucket_url may be a pydantic HttpUrl)
        r = requests.get(str(Settings.bucket_url) + f"/sqs/{Settings.mock_queue_name}/receive", timeout=30, headers=headers)
        # Some test shims may return non-200 for empty queues; treat non-200 as no messages
        _logger.debug(f"poll_sqs: received response with status code {getattr(r, 'status_code', None)}")
        _logger.debug(f"{Settings.bucket_url}/sqs/{Settings.mock_queue_name}/receive")
        _logger.debug(f"poll_sqs: response content: {r.json()}")
        if getattr(r, 'status_code', None) != 200:
            _logger.warning(f"SQS receive returned non-200 status: {getattr(r, 'status_code', None)}")
            messages = []
        else:
            messages = r.json().get("Messages", [])
        _logger.info(f"Fetched {len(messages)} entries from API")
        if not messages:
            _logger.warning("No entries - Skipping")
            return

        for msg in messages:
            body = msg.get("Body", "NA:NA")
            parts = body.split(":")
            if len(parts) != 2:
                _logger.warning("Entry is invalid - Skipping")
                continue
            bucket, obj_name = parts[0], parts[1]
            if bucket == "NA" or obj_name == "NA":
                _logger.warning("Entry contains NA - Skipping")
                continue

            url = str(Settings.bucket_url) + f"/bucket/{bucket}/{obj_name}"
            _logger.info(f"Streaming object from {url}")
            # Stream the object in chunks
            with requests.get(url, stream=True, timeout=60, headers=headers) as resp:
                if getattr(resp, 'status_code', None) != 200:
                    _logger.warning(f"Failed to stream object {url}: status={getattr(resp, 'status_code', None)}")
                    continue
                chunk_index = 0
                # Prepare storage filename hint (workers may use /app/data as shared storage)
                path_key = f"{bucket}:{obj_name}"
                for chunk in resp.iter_content(chunk_size=8192):
                    if not chunk:
                        continue
                    payload = {
                        "Path": path_key,
                        "ChunkIndex": chunk_index,
                        # base64 encode so JSON serializer can transport binary data
                        "Chunk": base64.b64encode(chunk).decode("ascii"),
                        "IsFinal": False,
                    }
                    process_chunk.delay(payload)
                    chunk_index += 1

                # Send final message to indicate completion
                process_chunk.delay({
                    "Path": path_key,
                    "ChunkIndex": chunk_index,
                    "Chunk": "",
                    "IsFinal": True,
                })

    except Exception as e:
        # When running tests we monkeypatch 'requests' with a FakeRequests object
        # that doesn't expose requests.exceptions; catch all exceptions here and
        # use Celery retry to emulate transient failures.
        _logger.error(f"Failed to pull data from API: {e}", exc_info=True)
        try:
            raise self.retry(exc=e, countdown=60)
        except Exception:
            # If retry isn't available (e.g., running synchronously in tests), re-raise
            raise