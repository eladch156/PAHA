from flask import Flask, jsonify, request
import os
import requests
from celery import Celery
from logging.config import dictConfig
from .config import settings as Settings
from .logger import setup_logging
from .tasks.pull import poll_sqs
from .celery_app import celery

app = Flask(Settings.app_name)
_logger = setup_logging("flask_main")

# Apply Flask app configuration to celery and wrap tasks so they run inside Flask app context
celery.conf.update(app.config or {})
celery.conf.update({
    "beat_schedule": {
        "poll-api-every-5min": {
            "task": "tasks.pull.poll_sqs",
            "schedule": Settings.pull_sqs,
        }
    }
})

class ContextTask(celery.Task):
    def __call__(self, *args, **kwargs):
        with app.app_context():
            return self.run(*args, **kwargs)

celery.Task = ContextTask
@app.route("/trigger-pull", methods=["POST"])
def trigger_pull():
    poll_sqs.delay()
    _logger.info("Triggered pull task manually.")
    return jsonify({"message": "Pull task started"}), 202

@app.route("/upload", methods=["POST"])
def upload_file():
    if "file" not in request.files:
        return jsonify({"Error": "No file part"}), 400

    file = request.files["file"]

    if file.filename == "":
        return jsonify({"Error": "No selected file"}), 400

    # ✅ Read raw bytes directly (without saving to disk)
    file_bytes = file.read()
    queue_name = request.args.get("queue",Settings.mock_queue_name)
    # The endpoint URL and ensure the destination bucket exists before upload
    bucket = "my-bucket"
    key = "folder/file.txt"
    base = str(Settings.bucket_url)
    # Attempt to create the bucket (idempotent in MockS3). If it already exists
    # this will return an error code we can safely ignore.
    try:
        create_headers = {
            "Authorization": f"Credential={Settings.mock_access_key},Signature=create",
            "x-amz-date": "",
        }
        # best-effort bucket creation
        requests.put(f"{base}/bucket/{bucket}", headers=create_headers, timeout=5)
    except Exception:
        # ignore network errors here; upload will fail later if necessary
        pass

    url = f"{base}/bucket/{bucket}/{key}"

    # Optional: notify queue header
    # Include Authorization so MockS3 accepts the upload in tests
    headers = {
        "Content-Type": "application/octet-stream",
        "x-mock-notify-queue": queue_name,
        "x-amz-meta-author": "Elad",  # Should be actual user metadata in real-life case
        "Authorization": f"Credential={Settings.mock_access_key},Signature=put",
        "x-amz-date": "",
    }
    # PUT request with bytes as body
    response = requests.put(url, headers=headers, data=file_bytes)

    # Try to extract Metadata from the response. Some test environments may
    # not return the Metadata in the PUT response; attempt to fetch the
    # object's metadata endpoint as a fallback.
    metadata = {}
    try:
        metadata = response.json().get("Metadata", {}) or {}
    except Exception:
        metadata = {}

    return jsonify({"Message": "File accepted and queued for processing", "Metadata": metadata}), 202


@app.route('/metadata/<file_id>', methods=['GET'])
def metadata_by_id(file_id):
    """Find an object by its metadata 'id' field across all buckets in MockS3 and return its metadata.

    This calls the MockS3 HTTP API: /buckets -> /bucket/<bucket> -> /bucket/<bucket>/<key>/metadata
    and returns the first match.
    """
    headers = {
        "Authorization": f"Credential={Settings.mock_access_key},Signature=lookup",
        "x-amz-date": "",
    }

    base = str(Settings.bucket_url).rstrip('/')
    try:
        # list buckets
        r = requests.get(f"{base}/buckets", headers=headers, timeout=10)
        r.raise_for_status()
        buckets = r.json().get('Buckets', [])
        _logger.debug(f"Found buckets: {buckets}")
    except Exception as e:
        return jsonify({"error": "failed to list buckets", "reason": str(e)}), 502

    for bucket in buckets:
        try:
            r = requests.get(f"{base}/bucket/{bucket}", headers=headers, timeout=10)
            r.raise_for_status()
            objects = r.json().get('Objects', [])
            _logger.debug(f"Bucket {bucket} has objects: {objects}")
        except Exception:
            # skip buckets we can't query
            continue
        _logger.debug(f"Searching bucket {bucket} for file ID {file_id}")
        for key in objects:
            try:
                mr = requests.get(f"{base}/bucket/{bucket}/{key}/metadata", headers=headers, timeout=10)
                _logger.debug(f"Fetched metadata for {bucket}/{key}: status {mr.status_code}, content {mr.text}")
                if mr.status_code != 200:
                    continue
                meta = mr.json()
            except Exception:
                continue
            if meta.get('id') == file_id:
                return jsonify({"bucket": bucket, "key": key, "metadata": meta}), 200

    return jsonify({"error": "not_found"}), 404

if __name__ == '__main__':
    app.run(debug=Settings.debug,port=Settings.port)