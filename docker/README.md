Docker & Docker Compose notes
=============================

This project ships a `docker-compose.yml` to run Redis (broker), the MockS3 service, the CSVProcessor service and a Celery worker in containers.

Files and locations
- `docker-compose.yml` — orchestrates services and a shared volume for object storage.
- `Source/MockS3/Dockerfile` and `Source/CSVProcessor/Dockerfile` — service Dockerfiles.
- `Configurations/.mockS3.env` and `Configurations/.csvprocessor.env` — environment files consumed by the services.

Basic commands

Build and start (detached):

```bash
docker-compose up --build -d
```

Follow logs:

```bash
docker-compose logs -f
```

Stop and remove containers:

```bash
docker-compose down
```

Environment and configuration

- By default `docker-compose.yml` uses `env_file:` entries pointing to the `Configurations/` files. Edit those files to change ports, data paths, or credentials.
- To override a single environment variable at runtime, you can pass `-e VAR=value` to `docker run` or set values in an `.env` file read by Docker Compose.

Example env overrides

```bash
# Example: run docker-compose with a different MockS3 port
export MOCKS3_PORT=6000
# then run docker-compose (ensure Compose file reads this var)
docker-compose up -d
```

Volumes

- The MockS3 service stores objects on a named volume (or a bind mount, depending on the compose file) so data survives container restarts. Change `volumes:` in `docker-compose.yml` if you want a different host path.

Networking

- Inside Docker Compose, services can reach each other by service name. For example, the CSVProcessor container can reach MockS3 at `http://mock_s3:5000` if `mock_s3` is the compose service name.

Debugging tips

- If uploads do not trigger processing, check the `x-mock-notify-queue` header (the poller reads a queue name; they must match).
- To get a shell in a container:

```bash
docker-compose exec csvprocessor /bin/sh
# or for MockS3
docker-compose exec mock_s3 /bin/sh
```

Security note

- The mock services intentionally have permissive auth checks for testing. Do not use these defaults in production environments.
