# Chinnu AI — Measured Windows Performance Report

## 1. Test Environment & Methodology
- **Platform:** Windows 11 x64 (`1920x1080` primary display, Python 3.14.11, Rust 1.100.0 release build).
- **Methodology:** 5 sequential warm iterations per stage timed with `time.perf_counter()` in milliseconds.
- **Scope:** Local perception, IPC, planning, safety evaluation, and Win32 observation (excludes external cloud LLM network RTT).

## 2. Measured Results

| Stage | Implementation | Avg Latency (ms) | Min Latency (ms) |
| :--- | :--- | :---: | :---: |
| Screen Capture + Resize (1280px) + JPEG | Python `mss` + Pillow (`ScreenObserver`) | `72.13` | `33.50` |
| Persistent WGC Capture (`CreateFreeThreaded`, 3-buf pool + decoupled encoder) | Rust Native Engine (`wgc.rs`, 100 warm calls) | `p50: 0.16` / `p95: 0.64` / `p99: 1.11` (`bg_map: 9.81ms`, `bg_enc: 59.91ms`) | `710.76` (cold) |
| Native Engine Control IPC Round-Trip | Rust Sidecar NDJSON (`ping`) | `1.255` | — |
| Input Dedup + Instant Plan + Safety Gate | `InputProcessingManager` + `PlannerEngine` + `SafetyGate` | `0.270` | — |
| Foreground Window + Cursor Poll | Win32 `GetForegroundWindow` + `GetCursorPos` | `0.048` | — |

## 3. Findings & Trade-Offs
- **Rust GDI vs Python `mss`:** The Rust native sidecar (`59.89 ms` including NDJSON serialization) outperforms Python `mss` (`72.13 ms`), making it the preferred capture path for lower-latency frames.
- **Local Pipeline Overhead:** Dedup, instant planning, safety gating, and Win32 takeover checks add `< 0.35 ms` total overhead before action dispatch.
- **Pending Hardware Benchmarks:** WGC `FrameArrived` vs DXGI Desktop Duplication (DDA) sub-frame freshness delta and Interception kernel driver vs `SendInput` compatibility matrix require dedicated multi-GPU / anti-cheat target testing.
