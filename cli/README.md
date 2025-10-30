CLI helper scripts
==================

This folder contains three small helper scripts that upload a CSV to the CSVProcessor service, poll until processing completes, and then print the resulting metadata.

Files
- `upload_csv.ps1` — PowerShell script (Windows PowerShell / PowerShell Core). Uses `Invoke-RestMethod` for multipart upload and polls the `/metadata/{id}` endpoint.
- `upload_csv.bat` — Simple batch wrapper that invokes PowerShell for the HTTP and JSON work (works from cmd.exe).
- `upload_csv.sh` — Bash script using `curl` and `jq` (POSIX / Linux / macOS).

Examples

PowerShell (>= Windows PowerShell / PowerShell Core):

```powershell
# From repository root
cd .\cli
# Upload and poll until processing completes
.\upload_csv.ps1 -FilePath "..\tests\fixtures\good.csv" -BaseUrl "http://127.0.0.1:5001"
```

Bash (linux / macOS):

```bash
cd cli
# Requires `jq` to parse JSON
./upload_csv.sh ../tests/fixtures/good.csv http://127.0.0.1:5001
```

Batch (cmd.exe):

```
cd cli
upload_csv.bat ..\tests\fixtures\good.csv http://127.0.0.1:5001
```

Notes
- The scripts assume the CSVProcessor API is reachable at the provided base URL (default: http://127.0.0.1:5001).
- The bash script requires `jq`. The batch script calls PowerShell under the hood for robust upload and JSON parsing.
- All scripts show a spinner while polling and exit with non-zero codes on error.
