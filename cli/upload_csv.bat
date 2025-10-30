@echo off
REM Usage: upload_csv.bat file.csv [base_url]
setlocal enabledelayedexpansion

nSET FILE=%~1
IF "%FILE%"=="" (
  echo Usage: %~nx0 file.csv [base_url]
  exit /b 2
)
SET BASE_URL=%~2
IF "%BASE_URL%"=="" SET BASE_URL=http://127.0.0.1:5001

necho Uploading '%FILE%' to %BASE_URL%/upload...

nREM Use PowerShell to POST the multipart form and return the ID (robust JSON parsing)
for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "try { $r=Invoke-RestMethod -Uri '%BASE_URL%/upload' -Method Post -Form @{ file = Get-Item -LiteralPath '%FILE%' }; if ($r.Metadata.ID) { Write-Output $r.Metadata.ID } elseif ($r.Metadata.id) { Write-Output $r.Metadata.id } } catch { Write-Error 'UPLOADFAILED'; exit 3 }"`) do set ID=%%I

nif not defined ID (
  echo Failed to get ID from upload response.
  exit /b 4
)

echo Received file id: %ID%
echo Waiting for processing...

nREM Poll metadata using PowerShell, show a spinner
set SP=|/-\
set /a SI=0
:pollloop
for /f "usebackq delims=" %%M in (`powershell -NoProfile -Command "try { $m=Invoke-RestMethod -Uri '%BASE_URL%/metadata/%ID%' -Method Get -ErrorAction SilentlyContinue; if ($m -and $m.metadata -and $m.metadata.status) { Write-Output $m.metadata.status; exit 0 } } catch {}; exit 1"`) do set STATUS=%%M
if defined STATUS (
  echo Processing finished: %STATUS%
  goto :printmeta
)
set /a IDX=SI %% 4
for /f "tokens=%IDX% delims=\" %%S in ("%SP%") do set CH=%%S
echo | set /p=!CH! Waiting... 
ping -n 1 -w 500 127.0.0.1 >nul
set /a SI+=1
goto :pollloop

n:printmeta
echo Result metadata:
powershell -NoProfile -Command "Invoke-RestMethod -Uri '%BASE_URL%/metadata/%ID%' | ConvertTo-Json -Depth 6"
endlocal
exit /b 0
