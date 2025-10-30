#!/bin/sh
set -e

if [ "$DEV" = "1" ] || [ "$DEV" = "true" ]; then
  echo "Starting MockS3 in development mode (flask run)"
  export FLASK_APP=Source.MockS3.main
  exec flask run --host=0.0.0.0 --port=${PORT:-5000}
else
  echo "Starting MockS3 with gunicorn"
  exec gunicorn --bind 0.0.0.0:${PORT:-5000} Source.MockS3.main:app
fi
