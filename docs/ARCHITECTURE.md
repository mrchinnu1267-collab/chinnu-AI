# AI WINDOWS Architecture

- **Frontend (`apps/desktop/src`)**: Windows Fluent Design React + TypeScript + Zustand UI with 10 views (Home, AI Assistant, Live Screen, Automation Studio, Tasks, Guide Mode, AI Models, MCP Connections, History, Settings).
- **Native Layer (`native/windows`)**: Rust crate using `windows` 0.58 for GDI/window screen capture, Windows UI Automation (`IUIAutomation`), `SendInput` mouse/keyboard injection, Windows Credential Manager (`CredWriteW`/`CredReadW`), process management, and Windows SAPI TTS.
- **Python Brain (`backend/ai_windows`)**: FastAPI + WebSocket server (`127.0.0.1:8765`), Planner Engine (1ms instant grammar + structured JSON LLM planner), Decision Engine (local fallback + AI structured output), Deterministic Safety Gate, SQLite WAL persistence with migrations, and loopback-only Bearer-authenticated MCP endpoints.
