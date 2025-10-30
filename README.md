CSVProcessor + MockS3
======================

This repository contains two small services used for a lab / homework:

- MockS3 — a Flask-based minimal S3-like mock used to store objects and metadata.
- CSVProcessor — a service that uploads CSVs to MockS3, uses a poller to receive notifications and processes CSVs in chunked Celery tasks. Process results are written back to MockS3 as metadata.

This README explains how to install, run (locally or with Docker Compose), and exercise the services and tests.

Quick overview
--------------
- Project root: repository contains `Source/MockS3` and `Source/CSVProcessor` services and `docker-compose.yml` for containerized development.
- Config: `Configurations/.mockS3.env` and `Configurations/.csvprocessor.env` hold environment defaults loaded by the pydantic settings in each service.
- CLI helpers: `cli/` contains small scripts to upload a CSV and wait for results (PowerShell, bash, batch).
- UI: a tiny `streamlit` app available at `Source/UI/streamlit_app.py` for quick uploads and monitoring. (not tested much :()

Prerequisites
-------------
- Python 3.10+ (3.11 recommended)
- pip
- UV - Much better then pip 
- (Optional) Docker & Docker Compose if you want to run containers
- For the bash CLI: `curl` and `jq`
- For the Streamlit UI: `streamlit` (will be installed via requirements if using Python environment)

Install (local, non-container)
-----------------------------
1. Create a virtual environment and activate it (PowerShell shown):

```powershell
uv venv init
.\.venv\Scripts\Activate.ps1   # PowerShell
```

2. Install the Python dependencies for each service:

```powershell
pip install -r Source/MockS3/requirements.txt
pip install -r Source/CSVProcessor/requirements.txt
# If you want the UI or CLI extras:
pip install streamlit requests pytest pytest-print
```

3. Ensure `Configurations/.mockS3.env` and `Configurations/.csvprocessor.env` exist — they include the environment values used by the pydantic settings. Defaults are provided in the repository.

Run services locally (dev)
--------------------------
- Start MockS3 (runs a Flask test server):

```powershell
python -m Source.MockS3.main
# by default it listens on host/port from Configurations/.mockS3.env (default 0.0.0.0:5000)
```

- Start CSVProcessor (Flask API + Celery configuration):

```powershell
python -m Source.CSVProcessor.main
# defaults from Configurations/.csvprocessor.env (default 0.0.0.0:5001)
```

- Start a Celery worker (optional if not running tasks synchronously):

```powershell
# from repository root
# ensure CELERY_BROKER_URL and CELERY_RESULT_BACKEND point to a running Redis instance
celery -A Source.CSVProcessor.celery_app.celery worker --loglevel=info
```

Run with Docker Compose
-----------------------
A `docker-compose.yml` is included to run Redis (broker), MockS3, CSVProcessor and a Celery worker.

To build and start everything:

```powershell
docker-compose up --build -d
```

To follow logs:

```powershell
docker-compose logs -f
```

To stop and remove containers:

```powershell
docker-compose down
```

Relevant endpoints
------------------
MockS3 (Flask mock)
- GET  /buckets
  - List available buckets
- PUT  /bucket/<bucket>
  - Create bucket
- GET  /bucket/<bucket>
  - List objects in a bucket (returns JSON with Objects list)
- PUT  /bucket/<bucket>/<key>
  - Upload object. Supports streaming body. Accepts header `x-mock-notify-queue` to notify the queue on upload.
  - Also supports S3-like CopyObject via `x-amz-copy-source` header and `x-amz-metadata-directive` (COPY or REPLACE).
- GET  /bucket/<bucket>/<key>
  - Download object (streamed)
- GET  /bucket/<bucket>/<key>/metadata
  - Read object metadata (JSON)
- DELETE /bucket/<bucket>/<key>
  - Delete object
- SQS endpoints (mocked in-process):
  - GET /sqs/<queue_name>/receive — receive queued messages (returns a Messages array)

CSVProcessor (API)
- POST /upload
  - Form multipart upload. Field name: `file`. The API uploads the file to MockS3 (under a fixed bucket/key in this demo) and returns a JSON response with a `Metadata` object that may contain the `ID` of the uploaded object.
  - Example curl (bash):
    curl -F "file=@my.csv" http://127.0.0.1:5001/upload
- POST /trigger-pull
  - Manually trigger the poller that reads the mock SQS queue and dispatches Celery tasks.
- GET /metadata/<file_id>
  - Search MockS3 for an object with metadata `id` == file_id and return the stored processing metadata. Useful to poll for processing completion.

How the pipeline works (short)
------------------------------
1. Client uploads CSV to CSVProcessor `/upload`.
2. CSVProcessor PUTs the file into MockS3 and (optionally) notifies a mock SQS queue.
3. A poller (`poll_sqs`) polls `/sqs/<queue>/receive` for queued messages. When a message is found it streams the object and sends base64-encoded chunks to a Celery `process_chunk` task.
4. The processor assembles chunks into a `.part` file, parses CSV, writes a `.bad.csv` for malformed rows (if any), computes stats, and uploads metadata back to MockS3 using CopyObject-style REPLACE metadata.

Endpoints specification (summary)
--------------------------------
MockS3
- PUT /bucket/{bucket}
  - Create bucket. Returns 201 on success.
- GET /buckets
  - Returns JSON: {"Buckets": ["bucket1", ...]}
- PUT /bucket/{bucket}/{key}
  - Upload object or CopyObject if `x-amz-copy-source` header present.
  - Headers used:
    - x-mock-notify-queue: name of queue to notify on upload
    - x-amz-meta-* : user metadata to store
    - x-amz-copy-source: "/source-bucket/source-key" (to copy)
    - x-amz-metadata-directive: COPY or REPLACE
- GET /bucket/{bucket}/{key}/metadata
  - Returns JSON metadata previously stored. Example shape:
    {
      "id": "<uuid>",
      "upload_time": 1234567890.0,
      "size": 123,
      "custom": {"author": "Elad"},
      ...
    }

CSVProcessor
- POST /upload
  - Form field `file` (multipart). Returns 202 and JSON describing the upload and any Metadata ID if available.
- POST /trigger-pull
  - Triggers the poller (returns 202).
- GET /metadata/{file_id}
  - Scan buckets and objects (MockS3) and return the metadata entry with `id == file_id`.

Running tests
-------------
Unit and integration tests are provided under `tests/`.
Run them with pytest from the repo root:

```powershell
pytest -q
```

CLI & UI
--------
- CLI helpers: `cli/upload_csv.ps1` (PowerShell), `cli/upload_csv.bat` (batch), `cli/upload_csv.sh` (bash).
  - They upload a CSV to the processor, print the returned ID, poll `/metadata/<id>` and print the result when available.
- Streamlit UI: run `streamlit run UI/streamlit_app.py` and open the provided URL. The UI lets you upload CSVs and poll for status (small demo app — not production-ready).

Troubleshooting notes
---------------------
- If you run everything inside Docker Compose, services talk to each other using the service names defined in `docker-compose.yml` (e.g., `mock_s3`, `csvprocessor`, `redis`).
- If uploads appear not to trigger processing, check the mock SQS queue logs and ensure the `x-mock-notify-queue` header is present and matches the queue the poller reads (default `mock_queue`).
- Tests monkeypatch the HTTP `requests` module with a simplified shim. Some tests rely on that behavior — if you change the FakeRequests shim, adjust the code paths that parse headers vs JSON body for metadata uploads.

Contributing / next steps
-------------------------
- Improve the SQS mock by exposing a consistent HTTP contract (or use real Redis/queue for integration tests).
- Add robust authentication and signature checks if you want stronger mock S3 semantics.
- Add CI (GitHub Actions) to run tests and optionally build the docker images.
- Some features of AWS are partially mocked :(, Need to improve them further. 

I/S Notes
---------------
- I have used celery with Redis as a broker to create concurrency
- The baseline model is prefork, but you can configure others to the worker like Gevent. 
- The bottom line is a pub-sub model of taks. 
- For real life cases consider using an actual Message Queue like Kafka or Rabbit.
- This vaugely simulate the AWS auth and other functions - Not great. But for Mock it will do. 

License & Notes
---------------
This is a small demo/homework project. Use and modify as needed for local development and testing.
