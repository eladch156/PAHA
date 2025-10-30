import queue
import re
import time
import uuid
import os
from flask import Flask, json, jsonify, request, send_file, Response, stream_with_context
from Source.MockS3.bucket import BucketManager, BucketManagerRc
from Source.MockS3.logger import setup_logging
from .config import settings as Settings
import threading

_logger = setup_logging("mock_s3_main")

app = Flask(Settings.app_name)

DATA_DIR=Settings.data_dir

'''
This an awful hack - But you gotta do what you can under time limit :(, I simulate the required headers to access the Bucket
This doesn't really do auth - Simply looks from a constant key from the configuration
'''
@app.before_request
def check_aws_signature():
    auth_header = request.headers.get("Authorization")
    date_header = request.headers.get("x-amz-date")
    # Allow unauthenticated creation of buckets and listing buckets for tests
    # Use the resolved endpoint name which is more robust than path matching
    if request.endpoint in ('create_bucket', 'list_buckets'):
        return None

    if auth_header is None:
        return jsonify({"error": "Missing Authorization header"}), 401

    # Accept either AWS4-style Credential=KEY/... or simple Credential=KEY,Signature=...
    match = re.search(r"Credential=([^,\/]+)", auth_header)
    if not match:
        return jsonify({"error": "Malformed Authorization"}), 400

    access_key = match.group(1)
    if access_key != Settings.mock_access_key:
        return jsonify({"error": "Invalid access key"}), 403

    # x-amz-date is optional in the mock; accept missing or empty values (tests often omit it)
    if date_header is None:
        _logger.debug("x-amz-date header is missing but accepted in mock")
    # You can also simulate signature check if desired:
    if "Signature=" not in auth_header:
        return jsonify({"error": "Missing signature"}), 400

BUCKET_MANAGER = BucketManager()
sqs_queues = {}
sqs_lock = threading.Lock()

def send_message(queue_name, body):
    sqs_lock.acquire()
    try:
        _logger.info(f"send_message: queue_name='{queue_name}' body='{body}'")
        q = sqs_queues.setdefault(queue_name, queue.Queue())
        q.put(body)
    finally:
        sqs_lock.release()


@app.route("/sqs/<queue_name>/receive", methods=["GET"])
def receive_message(queue_name):
    sqs_lock.acquire()
    try:
        q: queue.Queue = sqs_queues.setdefault(queue_name, queue.Queue())
        block = request.args.get("block",True)
        timeout = request.args.get("timeout",None)
        msg = q.get(block=block,timeout=timeout)
        return jsonify({"Messages": [{"Body": msg, "MessageId": "mock-id"}]})
    except queue.Empty:
        return jsonify({"Messages": []})
    finally:
        sqs_lock.release()

@app.route("/buckets", methods=["GET"])
def list_buckets():
    """List all buckets"""
    try:
        buckets = BUCKET_MANAGER.list_buckets()
    except:
        return jsonify({"Message": f"Bucket names for this region were not found"}), 400
    return jsonify({"Buckets": buckets})


@app.route("/bucket/<bucket>", methods=["PUT"])
def create_bucket(bucket):
    """Create a new bucket"""
    response_dict = {
        BucketManagerRc.BUCKET_ALREADY_EXISTS: (jsonify({"Error": "Bucket already exists"}), 400),
        BucketManagerRc.GENERAL_ERROR: (jsonify({"Error": "General server error"}), 500),
        BucketManagerRc.ACK: (jsonify({"Message": f"Bucket '{bucket}' created"}), 201)
    }
    obj , rc = response_dict[BUCKET_MANAGER.create_bucket(bucket)]
    return obj, rc


@app.route("/bucket/<bucket>", methods=["GET"])
def list_objects(bucket):
    """List all objects in a bucket"""
    if not BUCKET_MANAGER.find_bucket(bucket):
        return jsonify({"Error": "Bucket not found"}), 404
    response = BUCKET_MANAGER.list_objects(bucket)
    return response, 200


@app.route("/bucket/<bucket>/<path:key>", methods=["PUT"])
def upload_object(bucket, key):
    """Upload an object"""
    # Default to configured queue if header missing or empty so uploads
    # reliably notify the same queue the poller reads from in tests.
    notify_queue = request.headers.get("x-mock-notify-queue") or Settings.mock_queue_name

    # Support S3-like CopyObject via header 'x-amz-copy-source' or query param 'copy-source'
    copy_source = request.headers.get("x-amz-copy-source") or request.args.get("copy-source")
    if copy_source:
        # Normalize copy-source: strip whitespace and any surrounding quotes
        cs = copy_source.strip().strip('"')
        # Use regex to extract bucket and key allowing either / or : as separator
        m = re.match(r'^/?(?P<bucket>[^/:]+)[/:](?P<key>.+)$', cs)
        if not m:
            return jsonify({"Error": "Invalid copy-source format"}), 400
        src_bucket = m.group('bucket')
        src_key = m.group('key')
        # metadata directive: COPY or REPLACE
        md_directive = request.headers.get("x-amz-metadata-directive", "COPY").upper()
        metadata = BUCKET_MANAGER.load_metadata(bucket, key)
        if not metadata:
            metadata = {
                "content_type": request.headers.get("Content-Type", "application/octet-stream"),
                # size will be set by the streaming writer
                "size": None,
                "upload_time": time.time(),
                "id": str(file_id),
                "custom": {k.lower().replace("x-amz-meta-",""): v for k, v in request.headers.items() if k.lower().startswith("x-amz-meta-")}
            }
        if md_directive == 'REPLACE':
            # For REPLACE, extract metadata from headers
            try:
                # Normalize header-based metadata: strip the 'x-amz-meta-' prefix
                metadata["custom"] = {k.lower().replace("x-amz-meta-",""): v for k, v in request.headers.items() if k.lower().startswith("x-amz-meta-")}
            except Exception:
                hdr_meta = None

        rc = BUCKET_MANAGER.copy_object(src_bucket, src_key, bucket, key, metadata=metadata, metadata_directive=md_directive)
        response_map = {
            BucketManagerRc.OBJECT_NOT_FOUND: (jsonify({"Error": "Source object not found"}), 404),
            BucketManagerRc.BUCKET_NOT_FOUND: (jsonify({"Error": "Destination bucket not found"}), 404),
            BucketManagerRc.ACK: (jsonify({"Message": f"Object copied to '{key}' in bucket '{bucket}'"}), 200),
            BucketManagerRc.GENERAL_ERROR: (jsonify({"Error": "General server error"}), 500),
        }
        obj, status = response_map.get(rc, (jsonify({"Error": "Unknown error"}), 500))
        return obj, status

    # Ensure metadata has an id even if load_metadata returned a header-like dict
    file_id = uuid.uuid4()
    metadata = BUCKET_MANAGER.load_metadata(bucket, key)
    if not metadata:
        metadata = {
            "content_type": request.headers.get("Content-Type", "application/octet-stream"),
            # size will be set by the streaming writer
            "size": None,
            "upload_time": time.time(),
            "id": str(file_id),
            "custom": {k.lower().replace("x-amz-meta-",""): v for k, v in request.headers.items() if k.lower().startswith("x-amz-meta-")}
        }
    else:
        # load_metadata may return header-like dicts; normalize to hold our metadata keys
        metadata["upload_time"] = time.time()
        metadata.setdefault("custom", {})
        metadata["custom"].update({k.lower().replace("x-amz-meta-",""): v for k, v in request.headers.items() if k.lower().startswith("x-amz-meta-")})
        metadata["content_type"] = request.headers.get("Content-Type", metadata.get("content_type", "application/octet-stream"))
    response_dict = {
        BucketManagerRc.BUCKET_NOT_FOUND: (jsonify({"Error": "Bucket not found"}), 404),
        BucketManagerRc.ACK: (jsonify({"Message": f"Object '{key}' uploaded to bucket '{bucket}'", "Metadata": {"ID": metadata["id"], "Bucket": bucket, "Key": key}}), 200)
    }
    # Stream the incoming request body to disk in chunks to avoid loading into memory
    stream = request.stream
    rc = BUCKET_MANAGER.upload_object_stream(bucket, key, stream, metadata)
    obj, status = response_dict[rc]
    if status == 200:
        send_message(notify_queue, bucket + ":" + key)
    return obj, status


@app.route("/bucket/<bucket>/<path:key>", methods=["GET"])
def download_object(bucket, key):
    """Download an object"""
    object_path = BUCKET_MANAGER.get_object_path(bucket, key)
    object_metadata = BUCKET_MANAGER.load_metadata(bucket, key)
    if not object_path.exists():
        return jsonify({"Error": "Object not found"}), 404

    # Streaming generator
    def generate():
        with open(object_path, "rb") as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    break
                yield chunk

    headers = {}
    # Add content-length if available
    try:
        size = int(object_metadata.get("Content-Length") or object_metadata.get("size") or 0)
        if size > 0:
            headers["Content-Length"] = str(size)
    except Exception:
        pass

    # Content type
    mimetype = object_metadata.get("Content-Type", "application/octet-stream")
    # Content disposition for attachment
    headers["Content-Disposition"] = f'attachment; filename="{os.path.basename(key)}"'

    return Response(stream_with_context(generate()), mimetype=mimetype, headers=headers)

@app.route("/bucket/<bucket>/<path:key>/metadata", methods=["GET"])
def get_object_metadata(bucket, key):
    metadata_path = BUCKET_MANAGER.get_metadata_path(bucket, key)
    if not metadata_path.exists():
        return jsonify({"error": "Metadata not found"}), 404
    with open(metadata_path) as metadata_file:
        meta = json.load(metadata_file)
    return jsonify(meta)

@app.route("/bucket/<bucket>/<path:key>", methods=["DELETE"])
def delete_object(bucket, key):
    """Delete an object"""
    response_dict = {
        BucketManagerRc.OBJECT_NOT_FOUND: (jsonify({"Error": "Object not found"}), 404),
        BucketManagerRc.ACK: (jsonify({"Message": f"Object '{key}' deleted"}), 200)
    }
    obj , rc = response_dict[BUCKET_MANAGER.delete_object(bucket,key)]
    return obj,rc

if __name__ == '__main__':
    app.run(debug=Settings.debug,port=Settings.port)