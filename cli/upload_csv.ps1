param(
    [Parameter(Mandatory=$true)]
    [string]$FilePath,
    [string]$BaseUrl = "http://127.0.0.1:5001"
)

if (-not (Test-Path $FilePath)) {
    Write-Error "File not found: $FilePath"
    exit 2
}

Write-Host "Uploading '$FilePath' to $BaseUrl/upload..."
try {
    $resp = Invoke-RestMethod -Uri "$BaseUrl/upload" -Method Post -Form @{ file = Get-Item $FilePath } -TimeoutSec 60
} catch {
    Write-Error "Upload failed: $_"
    exit 3
}

# Try common ID locations
$id = $null
if ($resp -and $resp.Metadata) {
    if ($resp.Metadata.ID) { $id = $resp.Metadata.ID }
    elseif ($resp.Metadata.id) { $id = $resp.Metadata.id }
}

if (-not $id) {
    Write-Warning "Upload did not return an ID. Response: $($resp | ConvertTo-Json -Depth 3)"
    exit 4
}

Write-Host "Received file id: $id"
Write-Host "Waiting for processing..."

$spinner = "|/-\\"
$si = 0
$meta = $null
while ($true) {
    try {
        $meta = Invoke-RestMethod -Uri "$BaseUrl/metadata/$id" -Method Get -ErrorAction SilentlyContinue
    } catch {
        $meta = $null
    }
    $status = $null
    if ($meta -and $meta.metadata) { $status = $meta.metadata.status }
    if ($status) {
        Write-Host "`r`nProcessing finished: $status"
        break
    }
    # Spinner
    Write-Host -NoNewline ("`r" + $spinner[$si % $spinner.Length] + " Waiting...")
    Start-Sleep -Milliseconds 400
    $si++
}

# Pretty-print metadata
Write-Host "\nResult metadata:"
if ($meta) {
    $meta | ConvertTo-Json -Depth 6 | Write-Host
} else {
    Write-Warning "No metadata returned for id $id"
}

exit 0
