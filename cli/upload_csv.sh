#!/usr/bin/env bash
set -euo pipefail

FILE="${1:-}"
BASE_URL="${2:-http://127.0.0.1:5001}"

if [ -z "$FILE" ]; then
  echo "Usage: $0 <file.csv> [base_url]"
  exit 2
fi
if [ ! -f "$FILE" ]; then
  echo "File not found: $FILE" >&2
  exit 2
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "curl is required but not installed." >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "jq is required but not installed." >&2
  exit 1
fi

echo "Uploading '$FILE' to $BASE_URL/upload..."
RESP=$(curl -sS -F "file=@${FILE}" "$BASE_URL/upload") || { echo "Upload failed" >&2; exit 3; }

ID=$(echo "$RESP" | jq -r '.Metadata.ID // .Metadata.id // empty')
if [ -z "$ID" ]; then
  echo "Upload did not return an ID. Response:" >&2
  echo "$RESP" | jq . || true
  exit 4
fi

echo "Received file id: $ID"
echo "Waiting for processing..."

spinner='|/-\\'
i=0
META=''
while true; do
  META=$(curl -sS "$BASE_URL/metadata/$ID" || true)
  status=$(echo "$META" | jq -r '.metadata.status // empty' 2>/dev/null || true)
  if [ -n "$status" ]; then
    echo "\nProcessing finished: $status"
    break
  fi
  printf "\r%c Waiting..." "${spinner:$((i%${#spinner})):1}"
  sleep 0.5
  i=$((i+1))
done

echo "\nResult metadata:"
echo "$META" | jq .

exit 0
