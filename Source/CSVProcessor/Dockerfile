
FROM python:3.11-slim

WORKDIR /app

# Copy Source and configuration files so imports resolve (project uses `Source.*` imports)
COPY Source /app/Source
COPY Configurations /app/Configurations

RUN pip install --no-cache-dir -r /app/Source/CSVProcessor/requirements.txt

ENV PYTHONPATH=/app

# Add entrypoint for dev mode
COPY Source/CSVProcessor/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

EXPOSE 5001

ENTRYPOINT ["/app/entrypoint.sh"]

