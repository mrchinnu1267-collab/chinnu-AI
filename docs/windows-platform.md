# Windows Platform Architecture & Engineering Notes

## 1. Process Architecture (Host + Native Engine + Python Brain)
- **Host / UI (`apps/desktop`)**: Tauri 2.x + React + TypeScript + Framer Motion Liquid Glass interface, system tray, and approval cards.
- **Native Engine Sidecar (`native/windows/src/bin/ai-windows-engine.rs`)**: Standalone Rust process (`ai-windows-engine.exe`) communicating over framed NDJSON authenticated with a per-launch `AI_WINDOWS_ENGINE_TOKEN`.
- **AI Brain (`backend/ai_windows`)**: Python 3.12+ FastAPI + WebSockets + SQLite WAL + Safety Gate + Planner + Voice Engine.

## 2. Screen Capture (WGC vs DXGI Desktop Duplication)
- **Primary**: Windows.Graphics.Capture (`FrameArrived` push model) for monitor and window capture.
- **Freshness Arbitration / Fallback**: DXGI Desktop Duplication (DDA) / GDI `BitBlt` for full-desktop reads where composition latency matters.
- **Frame Fence**: Display topology changes (`WM_DISPLAYCHANGE`, `WM_DPICHANGED`) invalidate pre-fence coordinates before action dispatch.

## 3. Audio Capture (WASAPI)
- Microphone capture at 16 kHz / 48 kHz; system audio via WASAPI shared-mode loopback (`STREAMFLAGS_LOOPBACK`) without requiring a virtual audio cable or administrator privileges.

## 4. Input Injection (SendInput vs Interception)
- **Default (`SendInput`)**: User-mode, zero-install, no admin required. Uses smooth logarithmic/ease-out interpolation (`move_mouse_smooth` / `_move_smooth_sendinput`) instead of `SetCursorPos` teleporting, and `KEYEVENTF_UNICODE` for reliable Unicode text entry.
- **Limitation**: `SendInput` events carry `LLMHF_INJECTED`; anti-cheat or elevated targets ignore them. Optional kernel-level Interception is never installed silently.

## 5. UI Automation & Privacy Boundaries
- **UIA**: Filters `IsPasswordPropertyId` controls so password fields are never read, listed, or drawn over.
- **UAC / SmartScreen**: `SafetyGate` treats `User Account Control` and `Windows Defender SmartScreen` as hard Guardian stops (`uac_smartscreen_stop`)—never automated.
- **High-Risk Operations**: Registry writes (`reg add`), service modifications (`sc create/config`), scheduled tasks (`schtasks /create`), and `powershell -ExecutionPolicy Bypass` require explicit user confirmation.

## 6. Packaging
- Primary release binary: `apps/desktop/src-tauri/target/release/ai-windows-desktop.exe` + `native/windows/target/release/ai-windows-engine.exe`.
- Installer targets: MSIX (signed) / NSIS / MSI via `tauri build`.
