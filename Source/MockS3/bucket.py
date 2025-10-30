# Comment 1: We must manage the bucket name globaly -
# to simulate it correctly - to prevent two mock servers going up and sharing the names of buckets
# Comment 1.1 - For Assignment purposes I will use an internal API for naming - But well maybe I am going to far :(, also it is not 
# a great soultion - probobly a structured DB would work. 
# Comment 2: We must DNS the different mocks to simulate regions ( Not sure if needed for this assignment )
import enum
import os
from pathlib import Path
import time
from flask import json, send_file
from requests import HTTPError
from .config import settings as Settings
import sqlite3
try:
    from Source.CSVProcessor.api_client import BaseAPIClient
except Exception:
    # API client not present in this environment (tests). Provide a minimal stub that raises
    class BaseAPIClient:
        def __init__(self, url):
            self.url = url
        def post(self, *args, **kwargs):
            raise NotImplementedError("BaseAPIClient is not available in this environment")
import shutil
import uuid

class BucketNamesManager():
    def __init__(self):
        # Use the configured data directory for the names DB so it works inside containers
        self._url = Settings.unified_name_manager_url
        self._region = Settings.region
        self._client = BaseAPIClient(self._url)
        db_path = Settings.data_dir / "names.db"
        # Ensure parent directory exists
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute('PRAGMA journal_mode=WAL;')
        self._cursor = self._conn.cursor()
        self._cursor.execute('''
            CREATE TABLE IF NOT EXISTS names (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE
            )
        ''')
        self._conn.commit()
    
    def __del__(self):
        self._cursor.close()
        self._conn.close()

    def sign_up(self,name) -> bool:
        try:
            # Note: single-element tuple must include a trailing comma
            self._cursor.execute("INSERT INTO names (name) VALUES (?)", (name,))
            self._conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
            
    def names(self):
        self._cursor.execute("SELECT name FROM names;")
        rows = self._cursor.fetchall()
        names = []
        for row in rows:
            names.append(row[0])
        return names
    
class BucketManagerRc(enum.Enum):
    ACK = 0
    BUCKET_ALREADY_EXISTS = 1
    GENERAL_ERROR = 2
    BUCKET_NOT_FOUND = 3
    OBJECT_NOT_FOUND = 4

class BucketManager():
    def __init__(self, root_path: str | Path | None = None):
        # Default to Settings.data_dir so the caller can use BucketManager() without args
        if root_path is None:
            root_path = Settings.data_dir
        self._root_path = Path(root_path)
        if not self._root_path.exists():
            self._root_path.mkdir(parents=True, exist_ok=True)

    def list_buckets(self):
        return BucketNamesManager().names()
    
    def create_bucket(self,bucket) -> BucketManagerRc:
        path: Path = self._root_path / bucket
        if path.exists():
            return BucketManagerRc.BUCKET_ALREADY_EXISTS
        try:
            # Attempt to sign up the name with the global name manager if available.
            # If sign_up returns False it means the name is already known; do not
            # abort local bucket creation for tests or single-node runs.
            try:
                _ = BucketNamesManager().sign_up(bucket)
            except Exception:
                # ignore name manager errors
                pass
        except Exception:
            # ignore any unexpected errors from the name manager call
            pass
        path.mkdir(parents=True,exist_ok=False)
        return BucketManagerRc.ACK
    
    def find_bucket(self,bucket) -> bool :
        path: Path = self._root_path / bucket
        return path.exists()
    
    def list_objects(self,bucket):
        path: Path = self._root_path / bucket
        if not path.exists():
            return {"Objects": [], "Bucket": "Not found"}
        objects = []
        for root, dirs, files in os.walk(path):
            for f in files:
                full_path = Path(root) / f
                key = str(full_path.relative_to(path))
                if not key.endswith('.metadata.json'):
                    objects.append(key)
        return {"Objects": objects, "Bucket": bucket}

    def upload_object(self, bucket: str, key: str, data: bytes, metadata: dict) -> BucketManagerRc:
        path: Path = self._root_path / bucket
        if not path.exists():
            return BucketManagerRc.BUCKET_NOT_FOUND
        object_path: Path = path / key
        metadata_path: Path = object_path.with_suffix(".metadata.json")
        object_path.parent.mkdir(parents=True, exist_ok=True)
        # Write binary object
        with open(object_path, "wb") as object_file:
            object_file.write(data)
        # Write metadata JSON
        with open(metadata_path, "w", encoding="utf-8") as metadata_file:
            json.dump(metadata, metadata_file)
        return BucketManagerRc.ACK

    def upload_object_stream(self, bucket: str, key: str, stream, metadata: dict, chunk_size: int = 8192) -> BucketManagerRc:
        """Write an incoming binary stream to disk in chunks and save metadata.

        stream: file-like object that yields bytes when read()
        metadata: dict with at least content_type, id, etc. Size will be updated here.
        """
        path: Path = self._root_path / bucket
        if not path.exists():
            return BucketManagerRc.BUCKET_NOT_FOUND
        object_path: Path = path / key
        metadata_path: Path = object_path.with_suffix(".metadata.json")
        object_path.parent.mkdir(parents=True, exist_ok=True)

        total = 0
        # Stream-write to file
        with open(object_path, "wb") as object_file:
            while True:
                chunk = stream.read(chunk_size)
                if not chunk:
                    break
                # Some WSGI servers may return strings for text bodies; ensure bytes
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                object_file.write(chunk)
                total += len(chunk)

        # Update metadata size and write metadata file
        metadata = dict(metadata) if metadata else {}
        metadata["size"] = total
        with open(metadata_path, "w", encoding="utf-8") as metadata_file:
            json.dump(metadata, metadata_file)

        return BucketManagerRc.ACK

    def get_object_path(self, bucket, key):
        path: Path = self._root_path / bucket / key
        return path
    
    def get_metadata_path(self, bucket, key):
        path: Path = self._root_path / bucket / key
        metadata_path: Path = path.with_suffix(".metadata.json")
        return metadata_path
    
    def load_metadata(self, bucket, key):
        headers = {}
        path: Path = self._root_path / bucket
        if not path.exists():
            return {"Content-Type": "application/octet-stream"}
        object_path: Path = path / key
        metadata_path: Path = object_path.with_suffix(".metadata.json")
        if metadata_path.exists():
            with open(metadata_path, encoding="utf-8") as metadata_file:
                metadata = json.load(metadata_file)
                headers["Content-Type"] = metadata.get("content_type", "application/octet-stream")
                headers["Content-Length"] = str(metadata.get("size", 0))
                headers["upload-time"] = metadata.get("upload_time", time.time())
                headers["id"] = str(metadata.get("id", "NA"))
                for k, v in metadata.get("custom", {}).items():
                    headers[k] = v
            return headers
        return None
    
    def delete_object(self,bucket,key):
        path: Path = self._root_path / bucket / key
        if not path.exists():
            return BucketManagerRc.OBJECT_NOT_FOUND
        os.remove(path)
        return BucketManagerRc.ACK

    def copy_object(self, src_bucket: str, src_key: str, dest_bucket: str, dest_key: str, metadata: dict | None = None, metadata_directive: str = 'COPY') -> BucketManagerRc:
        """Copy an object within the mock store.

        This simulates S3's CopyObject. To keep this simple and efficient for the
        mock, the function will copy the object file (using a fast filesystem copy)
        and either copy or replace metadata depending on metadata_directive.

        metadata_directive: 'COPY' (default) will copy the source object's metadata
        if present. 'REPLACE' will write the provided `metadata` dict as the
        destination object's metadata.
        """
        src_path = self._root_path / src_bucket / src_key
        if not src_path.exists():
            return BucketManagerRc.OBJECT_NOT_FOUND

        dest_bucket_path = self._root_path / dest_bucket
        # Auto-create destination bucket if missing
        if not dest_bucket_path.exists():
            rc_create = self.create_bucket(dest_bucket)
            if rc_create not in (BucketManagerRc.ACK, BucketManagerRc.BUCKET_ALREADY_EXISTS):
                return BucketManagerRc.GENERAL_ERROR

        dest_path = dest_bucket_path / dest_key
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        # If keys are identical and caller only wants to replace metadata, skip copying data
        dest_meta_path = dest_path.with_suffix('.metadata.json')
        src_meta_path = src_path.with_suffix('.metadata.json')
        try:
            # If caller requests metadata REPLACE and the copy is within the same bucket
            # and same key, perform metadata-only update (no data copy). For copies
            # across buckets we must copy the object data as well.
            if metadata_directive == 'REPLACE' and metadata is not None and src_key == dest_key and src_bucket == dest_bucket:
                # Ensure source exists and then write/replace destination metadata only
                meta = dict(metadata)
                meta.setdefault('upload_time', time.time())
                with open(dest_meta_path, 'w', encoding='utf-8') as mf:
                    json.dump(meta, mf)
                return BucketManagerRc.ACK

            # Otherwise copy the object file. Try hard link first, fallback to copy.
            try:
                os.link(src_path, dest_path)
            except Exception:
                shutil.copy2(src_path, dest_path)

            # Handle metadata: COPY or REPLACE
            if metadata_directive == 'REPLACE' and metadata is not None:
                meta = dict(metadata)
                meta.setdefault('upload_time', time.time())
                with open(dest_meta_path, 'w', encoding='utf-8') as mf:
                    json.dump(meta, mf)
            else:
                if src_meta_path.exists():
                    shutil.copy2(src_meta_path, dest_meta_path)
                else:
                    if metadata is not None:
                        meta = dict(metadata)
                        meta.setdefault('upload_time', time.time())
                        with open(dest_meta_path, 'w', encoding='utf-8') as mf:
                            json.dump(meta, mf)
        except Exception:
            return BucketManagerRc.GENERAL_ERROR

        return BucketManagerRc.ACK


    

