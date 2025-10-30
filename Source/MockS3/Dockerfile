
FROM python:3.11-slim

WORKDIR /app

# Copy the full Source tree so imports like `from Source...` work as-is
COPY Source /app/Source
COPY Configurations /app/Configurations

RUN pip install --no-cache-dir -r /app/Source/MockS3/requirements.txt

ENV PYTHONPATH=/app

# Add a tiny entrypoint script that can switch to dev mode when DEV=1
COPY Source/MockS3/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

EXPOSE 5000

ENTRYPOINT ["/app/entrypoint.sh"]

