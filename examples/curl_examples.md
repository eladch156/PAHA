cURL examples
=============

These examples demonstrate common API calls (assumes services running locally on the default ports).
Replace `127.0.0.1` and ports as needed.

Upload a CSV via CSVProcessor

```bash
curl -v -F "file=@my.csv" http://127.0.0.1:5001/upload
```

Trigger the poller manually

```bash
curl -X POST http://127.0.0.1:5001/trigger-pull
```

Query metadata by file id

```bash
curl -v http://127.0.0.1:5001/metadata/<file_id>
```

Create a bucket in MockS3

```bash
curl -X PUT http://127.0.0.1:5000/bucket/my-bucket
```

Upload object to MockS3 directly (notify queue header)

```bash
curl -v -X PUT "http://127.0.0.1:5000/bucket/my-bucket/folder/file.txt" \
  -H "x-mock-notify-queue: mock_queue" \
  -H "Authorization: Credential=SomethingRandom,Signature=put" \
  --data-binary @my.csv
```

Read object metadata

```bash
curl http://127.0.0.1:5000/bucket/my-bucket/folder/file.txt/metadata
```

SQS receive (mock)

```bash
curl http://127.0.0.1:5000/sqs/mock_queue/receive
```

Notes
- Some test shims in the repo expect `Authorization` header to contain `Credential=SomethingRandom` — use that value when calling MockS3 in test scenarios.
- When using Docker Compose, service hostnames should use the service names (e.g., `mock_s3:5000`, `csvprocessor:5001`) instead of `127.0.0.1`.
