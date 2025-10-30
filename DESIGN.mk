**What is a bucket**
Buckets:
- A bucket is like a "container" (like a folder at the top level).
- Each bucket has a globally unique name (my-bucket-name).
- You can control permissions, logging, encryption, versioning, and region per bucket.
Objects
Files are stored as objects inside buckets.
Each object has:
- A key (the "path"/name of the object, e.g., images/photo.jpg)
- A value (the actual binary file data)
- Metadata (content type, size, custom headers, etc.)
Keys & Prefixes
Keys are strings. Prefixes (like folders) are just parts of the key name — S3 doesn’t actually have folders; it simulates them with /.
Regions
You choose a region when creating a bucket (e.g., eu-central-1).
Data is stored and replicated within that region.

I had to simulate the fact that Bucket Name is global - To do so I used a shared Sqlite DB, that can be shared using volumes
This is not great, but it is better then nothing. 

Concept	Scope	Example
Bucket	Regional	Stored in one AWS region
Bucket name	Global	Must be unique across all AWS
Data	Regional	Lives where you created the bucket
API	Global	Works with all buckets in all regions
Management (Console/CLI)	Global	Unified view of all buckets
Endpoint	Regional	https://bucket.s3.<region>.amazonaws.com

There is two possible implementions for S3 AWS events for new objects -
SNS is a publisher/subscriber system. A topic receives messages, subscribers are notified automatically.
SQS is basiclly the AWS version of Queue - You send messages - Cosnumer polls 
SQS for this assignement was simpler - So I simulated it using a send / receive endpoint 
This is the closet I guess to real life we can do as Lambda simulation is a bit a pain.

Due to time constraints I implemented streaming - but it is not great for large files. And does not support resume / partial downloads.
I assume In S3 AWS SDK this is handled automaticaly.
To simulate the AWS S3 behavior I added a metadata file for each object stored - this is a json file that stores the metadata for each object.
Copy object operation - Is simply updating the metadata file with new key / bucket name.
