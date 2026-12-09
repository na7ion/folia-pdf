# Start Folia so this computer and other devices on the local network can use it.
#   .\start.ps1            -> http://127.0.0.1:8600 here, http://<this PC's IP>:8600 on the network
#   .\start.ps1 -LocalOnly -> only this computer
param([switch]$LocalOnly, [int]$Port = 8600)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path "$root\web\dist\index.html")) { Push-Location "$root\web"; npm install; npm run build; Pop-Location }

# Two worker processes keep memory use modest; raise FOLIA_WORKERS for more parallel jobs.
if (-not $env:FOLIA_WORKERS) { $env:FOLIA_WORKERS = "2" }
$bind = if ($LocalOnly) { "127.0.0.1" } else { "0.0.0.0" }

Write-Host ""
Write-Host "Folia is starting. Open it at:" -ForegroundColor Cyan
Write-Host "  This computer:   http://127.0.0.1:$Port"
if (-not $LocalOnly) {
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        ForEach-Object { Write-Host "  Local network:   http://$($_.IPAddress):$Port" }
}
Write-Host "Keep this window open while Folia is in use. Press Ctrl+C to stop it." -ForegroundColor Cyan
Write-Host ""

Set-Location "$root\server"
& "$root\.venv\Scripts\python.exe" -m uvicorn app.main:app --host $bind --port $Port --no-access-log
