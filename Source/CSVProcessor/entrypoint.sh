#!/bin/sh
set -e

if [ "$DEV" = "1" ] || [ "$DEV" = "true" ]; then
  echo "Starting CSVProcessor in development mode (flask run)"
  export FLASK_APP=Source.CSVProcessor.main
  exec flask run --host=0.0.0.0 --port=${PORT:-5001}
else
  echo "Starting CSVProcessor with gunicorn"
  exec gunicorn --bind 0.0.0.0:${PORT:-5001} Source.CSVProcessor.main:app
fi
