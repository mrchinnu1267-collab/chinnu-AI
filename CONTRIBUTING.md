# Contributing to AI WINDOWS

1. Keep all computer-control actions gated through `SafetyGate` (`backend/ai_windows/safety/gate.py`).
2. Never store API keys in SQLite or frontend state; use Windows Credential Manager (`native/windows/src/security/mod.rs`).
3. Run `pytest` in `backend/` and `npm run build` in `apps/desktop/` and `cargo check` in `native/windows/` & `apps/desktop/src-tauri/` before opening a PR.
