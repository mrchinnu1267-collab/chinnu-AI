# AI WINDOWS

**Your Windows. Your AI. Your Control.**

AI WINDOWS is a Windows-native AI computer-use desktop assistant built with **Tauri 2.x**, **React + TypeScript + Vite**, **Rust (Windows-native APIs)**, and a **Python 3.12+ FastAPI + WebSocket AI Brain**.

## Architecture

```mermaid
flowchart LR
  UI["React + Fluent UI (Tauri WebView)"] <-->|IPC| Rust["Tauri Rust Host & ai-windows-native"]
  UI <-->|"HTTP + WS (:8765)"| Brain["Python Brain (FastAPI)"]
  Rust -->|WGC/GDI, UIA, SendInput, CredMan| WinOS["Microsoft Windows 10/11"]
  Brain --> Planner["Planner + Instant Grammar"]
  Brain --> Decider["Decision Engine"]
  Brain --> Safety["Deterministic Safety Gate"]
  Brain --> Providers["OpenAI / Anthropic / Gemini / Ollama / LM Studio / vLLM"]
  Brain --> DB[("SQLite WAL + Migrations")]
  MCP["External MCP Clients"] -->|"Loopback + Bearer Token"| Brain
```

## Quick Start

1. **Backend (Python 3.12+)**
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m ai_windows.cli serve
   ```
2. **Desktop App (Tauri 2.x + React)**
   ```powershell
   cd apps\desktop
   npm.cmd run dev
   # Or full desktop:
   npm.cmd run tauri dev
   ```
3. **Run Tests**
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m pytest -v
   ```

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Installation Guide](docs/INSTALLATION.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
