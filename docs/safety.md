# Chinnu AI — Input Release & Safety Guarantees

## 1. Two-Layer Modifier & Mouse Release Architecture
- **In-Process (`chinnu-engine.exe`):** `ReleaseGuard` (`Drop`) and `std::panic::set_hook` invoke `release_all_inputs()` (`SendInput` key-up for `Ctrl`, `Shift`, `Alt`, `Win`, plus mouse-up for Left/Right/Middle).
- **Out-of-Process Host Net (`WindowsExecutor.release_all_inputs_win32()`):** When the Host/Python supervisor detects engine termination (`taskkill /F`, crash, or pipe EOF), it immediately releases all held modifiers and mouse buttons.

## 2. Measured Held-Key Release Latencies (Windows 11, Verified via `GetAsyncKeyState`)

| Scenario | Budget | Measured (ms) | Modifiers After (`ctrl/shift/alt/win/lbutton`) |
| :--- | :---: | :---: | :--- |
| 1. Normal Cancel (`Ctrl+Shift`) | `<= 100 ms` | **`16.66`** | All `false` |
| 2. Hard Stop (`Ctrl+Shift`) | `<= 200 ms` | **`20.91`** | All `false` |
| 3. Engine `panic!()` (`Ctrl+Shift`) | `<= 500 ms` | **`22.49`** | All `false` |
| 4. Force Kill (`taskkill /F` + Host release) | `<= 500 ms` | **`441.59`** | All `false` |
| 5. Crash During Drag (`LEFTDOWN` + `kill`) | `<= 500 ms` | **`46.85`** | All `false` |
| 6. Multi-Modifier Stack (`Ctrl+Alt+Shift+Win` + `kill`) | `<= 500 ms` | **`23.78`** | All `false` |

## 3. UAC & SmartScreen Boundary
- `SafetyGate` hard-denies any action targeting `User Account Control` or `Windows Defender SmartScreen` (`uac_smartscreen_stop`), preventing agent-held modifiers from crossing into the secure desktop.
