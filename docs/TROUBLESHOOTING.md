# Troubleshooting Guide

- **Backend Offline in UI**: Ensure the Python brain is running on `127.0.0.1:8765` (`backend\.venv\Scripts\python.exe -m ai_windows.cli serve`).
- **PowerShell `npm.ps1` execution policy error**: Use `npm.cmd` instead of `npm` in PowerShell.
- **Ollama not detected**: Verify Ollama is running at `http://127.0.0.1:11434` and test connection in **AI Models**.
- **Emergency Stop stuck**: Click **Clear Emergency Stop** in the Home dashboard or call `POST /api/emergency-stop/clear`.
