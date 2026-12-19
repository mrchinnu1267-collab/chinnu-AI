$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$desktop = Join-Path $root "apps\desktop"

# Start Python Brain if port 8765 is not listening
$brainUp = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if (-not $brainUp) {
    Start-Process -FilePath $py -ArgumentList "-m", "ai_windows.cli", "serve" -WorkingDirectory (Join-Path $root "backend") -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

# Start Frontend preview/dev if port 1420 is not listening
$uiUp = Get-NetTCPConnection -LocalPort 1420 -State Listen -ErrorAction SilentlyContinue
if (-not $uiUp) {
    Start-Process -FilePath "npm.cmd" -ArgumentList "run", "preview", "--", "--port", "1420" -WorkingDirectory $desktop -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

# Prefer native Rust Tauri executable if built
$nativeExe = Join-Path $root "apps\desktop\src-tauri\target\release\ai-windows-desktop.exe"
if (Test-Path $nativeExe) {
    Start-Process -FilePath $nativeExe
    exit 0
}

# Open Chinnu in standalone app-mode window (Edge or Chrome)
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
$chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
if (Test-Path $chrome) {
    Start-Process -FilePath $chrome -ArgumentList "--app=http://localhost:1420"
} elseif (Test-Path $edge) {
    Start-Process -FilePath $edge -ArgumentList "--app=http://localhost:1420"
} else {
    Start-Process "http://localhost:1420"
}
