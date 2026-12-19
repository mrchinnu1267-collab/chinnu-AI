$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $root "scripts\launch-chinnu.ps1"
$icon = Join-Path $root "apps\desktop\src-tauri\icons\icon.ico"

$wsh = New-Object -ComObject WScript.Shell
$desktopPath = [Environment]::GetFolderPath("Desktop")
$startMenuPath = Join-Path ([Environment]::GetFolderPath("Programs")) "Chinnu AI.lnk"
$startupPath = Join-Path ([Environment]::GetFolderPath("Startup")) "Chinnu AI Background.lnk"
$pyExe = Join-Path $root "backend\.venv\Scripts\python.exe"

foreach ($lnkPath in @((Join-Path $desktopPath "Chinnu AI.lnk"), $startMenuPath)) {
    $sc = $wsh.CreateShortcut($lnkPath)
    $sc.TargetPath = "powershell.exe"
    $sc.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$launcher`""
    $sc.WorkingDirectory = $root
    if (Test-Path $icon) {
        $sc.IconLocation = $icon
    }
    $sc.Description = "Chinnu — AI WINDOWS Voice Desktop Assistant"
    $sc.Save()
    Write-Host "Installed shortcut: $lnkPath"
}

$watchdog = Join-Path $root "scripts\chinnu-watchdog.ps1"
$bgSc = $wsh.CreateShortcut($startupPath)
$bgSc.TargetPath = "powershell.exe"
$bgSc.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$watchdog`""
$bgSc.WorkingDirectory = $root
$bgSc.WindowStyle = 7
if (Test-Path $icon) {
    $bgSc.IconLocation = $icon
}
$bgSc.Description = "Chinnu AI Always-On Background Voice Listener"
$bgSc.Save()
Write-Host "Installed Windows Startup background service: $startupPath"
