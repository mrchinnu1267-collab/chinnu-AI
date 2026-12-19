# Installation & Packaging Guide

## Prerequisites
- Windows 10 22H2 or Windows 11 x64
- Node.js 20+
- Rust 1.80+ (`cargo`, `rustc`) with MSVC Build Tools
- Python 3.12+
- Optional: Ollama (`http://127.0.0.1:11434`) for 100% offline local inference

## Building the Windows Installer
Run:
```powershell
.\scripts\build-release.ps1
```
This builds the React frontend (`dist/`) and runs `tauri build` to produce MSI and NSIS installers under `apps/desktop/src-tauri/target/release/bundle/`.

> **Code-Signing Note**: Unsigned installers will trigger a Windows SmartScreen prompt on other machines unless signed with an Authenticode / EV code-signing certificate.
