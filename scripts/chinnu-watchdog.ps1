$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$backendDir = Join-Path $root "backend"

while ($true) {
    $listening = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    if (-not $listening) {
        $proc = Start-Process -FilePath $py -ArgumentList "-m", "ai_windows.cli", "serve" -WorkingDirectory $backendDir -WindowStyle Hidden -PassThru
        if ($proc) {
            $proc.WaitForExit()
        }
    }
    Start-Sleep -Seconds 2
}
