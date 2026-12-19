$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "1. Running Python backend tests..."
& "$root\backend\.venv\Scripts\python.exe" -m pytest "$root\backend\tests" -v

Write-Host "2. Building React frontend..."
Push-Location "$root\apps\desktop"
npm.cmd run build
Write-Host "3. Building Tauri Windows bundle (NSIS & MSI)..."
npm.cmd run tauri build
Pop-Location
