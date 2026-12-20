from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ai_windows.desktop_intelligence import DesktopIntelligenceService
from ai_windows.planner.engine import StructuredCommand

_ENGINE_EXE = (
    Path(__file__).resolve().parents[3]
    / "native"
    / "windows"
    / "target"
    / "release"
    / "chinnu-engine.exe"
)
_ENGINE_LOCK = threading.Lock()
_ENGINE_PROC: Optional[subprocess.Popen[str]] = None
_ENGINE_TOKEN = "executor-uia-tok"


def _call_uia_engine(op: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
    global _ENGINE_PROC
    if sys.platform != "win32" or not _ENGINE_EXE.exists():
        return None
    with _ENGINE_LOCK:
        if _ENGINE_PROC is None or _ENGINE_PROC.poll() is not None:
            env = os.environ.copy()
            env["CHINNU_IPC_TOKEN"] = _ENGINE_TOKEN
            try:
                _ENGINE_PROC = subprocess.Popen(
                    [str(_ENGINE_EXE)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    env=env,
                )
            except Exception:
                _ENGINE_PROC = None
                return None
        try:
            assert _ENGINE_PROC.stdin is not None and _ENGINE_PROC.stdout is not None
            msg = {"id": op, "token": _ENGINE_TOKEN, "op": op, "params": params}
            _ENGINE_PROC.stdin.write(json.dumps(msg) + "\n")
            _ENGINE_PROC.stdin.flush()
            line = _ENGINE_PROC.stdout.readline()
            if not line:
                _ENGINE_PROC = None
                return None
            return json.loads(line)
        except Exception:
            try:
                _ENGINE_PROC.terminate()
            except Exception:
                pass
            _ENGINE_PROC = None
            return None


@dataclass
class ExecutionOutcome:
    ok: bool
    message: str
    latency_ms: float
    verified: bool = False


class WindowsExecutor:
    """Executes validated StructuredCommands on Windows (or simulates in dry-run/guide)."""

    def __init__(self, desktop_intelligence: Optional[DesktopIntelligenceService] = None) -> None:
        self.desktop_intelligence = desktop_intelligence or DesktopIntelligenceService()

    def open_or_focus_application(self, app_name: str, allow_reuse: bool = True) -> dict[str, Any]:
        """Resolve app via DesktopIntelligence: focus existing single window, flag ambiguous, or launch installed."""
        resolved = self.desktop_intelligence.resolve_app(app_name)
        wins = resolved.get("window_matches") or []
        if len(wins) == 1 and allow_reuse:
            hwnd = int(wins[0]["hwnd"])
            title = str(wins[0]["title"])
            if sys.platform == "win32":
                user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                if not user32.IsWindow(hwnd):
                    # Stale handle -> refresh windows once
                    resolved = self.desktop_intelligence.resolve_app(app_name)
                    wins = resolved.get("window_matches") or []
                    if len(wins) != 1:
                        hwnd = 0
                    else:
                        hwnd = int(wins[0]["hwnd"])
                        title = str(wins[0]["title"])
                if hwnd:
                    fg = user32.GetForegroundWindow()
                    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                    my_tid = ctypes.windll.kernel32.GetCurrentThreadId()  # type: ignore[attr-defined]
                    if fg_tid and fg_tid != my_tid:
                        user32.AttachThreadInput(my_tid, fg_tid, True)
                    user32.ShowWindow(hwnd, 9)
                    user32.SetForegroundWindow(hwnd)
                    if fg_tid and fg_tid != my_tid:
                        user32.AttachThreadInput(my_tid, fg_tid, False)
                    if int(user32.GetForegroundWindow() or 0) == hwnd:
                        return {"status": "focused", "verified": True, "hwnd": hwnd, "title": title}
                    return {"status": "unverified", "verified": False, "hwnd": hwnd, "title": title}
            return {"status": "focused", "verified": True, "hwnd": hwnd, "title": title}

        if len(wins) > 1:
            return {"status": "ambiguous", "verified": False, "windows": wins}

        matches = resolved.get("installed_matches") or []
        if not resolved.get("installed") or not matches:
            return {"status": "not_found", "verified": False, "message": f"Application '{app_name}' is not installed"}

        exe = str(matches[0]["executable"])
        subprocess.Popen([exe])
        chk = self.wait_until_stable(timeout_ms=1500, poll_ms=50, expected_window=resolved["normalized_query"])
        if chk.get("stable"):
            return {"status": "launched", "verified": True, "executable": exe, "window": chk.get("window")}
        return {"status": "verification_failed", "verified": False, "executable": exe}

    @staticmethod
    def get_active_window_title() -> str:
        if sys.platform != "win32":
            return ""
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ""
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
        except Exception:
            return ""

    @staticmethod
    def get_cursor_pos() -> tuple[int, int]:
        if sys.platform != "win32":
            return (0, 0)
        try:
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))  # type: ignore[attr-defined]
            return (int(pt.x), int(pt.y))
        except Exception:
            return (0, 0)

    @staticmethod
    def release_all_inputs_win32() -> None:
        """Host-side safety net: releases all modifiers and mouse buttons if engine dies."""
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        for flag in (0x0004, 0x0010, 0x0040):  # LEFTUP, RIGHTUP, MIDDLEUP
            user32.mouse_event(flag, 0, 0, 0, 0)
        for vk in (0x11, 0x10, 0x12, 0x5B):  # CTRL, SHIFT, ALT, LWIN
            user32.keybd_event(vk, 0, 2, 0)

    @staticmethod
    def _move_smooth_sendinput(target_x: int, target_y: int) -> None:
        """Logarithmic/ease-out cursor motion using SendInput (avoids SetCursorPos teleport)."""
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        cur_x, cur_y = WindowsExecutor.get_cursor_pos()
        vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
        vw = max(1, user32.GetSystemMetrics(78) - 1)  # SM_CXVIRTUALSCREEN
        vh = max(1, user32.GetSystemMetrics(79) - 1)  # SM_CYVIRTUALSCREEN
        steps = 8
        for i in range(1, steps + 1):
            t = i / steps
            ease = 1.0 - (1.0 - t) ** 2
            ix = cur_x + (target_x - cur_x) * ease
            iy = cur_y + (target_y - cur_y) * ease
            nx = max(0, min(65535, round(((ix - vx) * 65535.0) / vw)))
            ny = max(0, min(65535, round(((iy - vy) * 65535.0) / vh)))
            # MOUSEEVENTF_MOVE (0x0001) | MOUSEEVENTF_ABSOLUTE (0x8000) | MOUSEEVENTF_VIRTUALDESK (0x4000)
            user32.mouse_event(0xC001, nx, ny, 0, 0)
            time.sleep(0.004)

    @staticmethod
    def _move_smooth_sendinput(target_x: int, target_y: int) -> None:
        """Logarithmic/ease-out cursor motion using SendInput (avoids SetCursorPos teleport)."""
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        cur_x, cur_y = WindowsExecutor.get_cursor_pos()
        vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
        vw = max(1, user32.GetSystemMetrics(78) - 1)  # SM_CXVIRTUALSCREEN
        vh = max(1, user32.GetSystemMetrics(79) - 1)  # SM_CYVIRTUALSCREEN
        steps = 8
        for i in range(1, steps + 1):
            t = i / steps
            ease = 1.0 - (1.0 - t) ** 2
            ix = cur_x + (target_x - cur_x) * ease
            iy = cur_y + (target_y - cur_y) * ease
            nx = max(0, min(65535, round(((ix - vx) * 65535.0) / vw)))
            ny = max(0, min(65535, round(((iy - vy) * 65535.0) / vh)))
            # MOUSEEVENTF_MOVE (0x0001) | MOUSEEVENTF_ABSOLUTE (0x8000) | MOUSEEVENTF_VIRTUALDESK (0x4000)
            user32.mouse_event(0xC001, nx, ny, 0, 0)
            time.sleep(0.004)

    @staticmethod
    def element_exists_scoped(
        runtime_id: Optional[str] = None,
        name: Optional[str] = None,
        hwnd: Optional[int] = None,
    ) -> bool:
        """Scoped UIA check inside the target/foreground window via Rust chinnu-engine (~15 ms)."""
        if sys.platform != "win32":
            return True
        if not runtime_id and not name:
            return True
        target_hwnd = hwnd
        if target_hwnd is None:
            try:
                user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                target_hwnd = int(user32.GetForegroundWindow() or 0)
            except Exception:
                target_hwnd = 0
        if not target_hwnd:
            return False

        # Fast path: in-process Rust IUIAutomation via persistent chinnu-engine IPC
        resp = _call_uia_engine(
            "uia_element_exists_scoped",
            {"runtime_id": runtime_id, "name": name, "hwnd": target_hwnd},
        )
        if resp is not None and resp.get("ok") and isinstance(resp.get("data"), dict):
            return bool(resp["data"].get("exists"))

        # Fallback: PowerShell UIA scoped to target_hwnd (only when engine binary unavailable)
        try:
            cond_parts = []
            if name:
                safe_name = name.replace("'", "''")
                cond_parts.append(f"$el.Current.Name -eq '{safe_name}'")
            if runtime_id:
                safe_rid = runtime_id.replace("'", "''")
                cond_parts.append(f"($el.GetRuntimeId() -join '.') -eq '{safe_rid}'")
            expr = " -and ".join(cond_parts)
            ps = (
                "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
                f"$w = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{target_hwnd}); "
                "if (-not $w) { 'MISSING'; exit 0 }; "
                "$all = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition); "
                f"foreach ($el in $all) {{ if ({expr}) {{ 'EXISTS'; exit 0 }} }}; "
                "'MISSING'"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps],
                text=True,
                timeout=2.0,
            ).strip()
            return out == "EXISTS"
        except Exception:
            return False

    @staticmethod
    def wait_until_stable(
        timeout_ms: int = 2000,
        poll_ms: int = 50,
        expected_window: Optional[str] = None,
        expected_element_runtime_id: Optional[str] = None,
        expected_element_name: Optional[str] = None,
        expected_predicate: Optional[Any] = None,
        abort_checker: Optional[Any] = None,
        takeover_baseline: Optional[tuple[int, int]] = None,
    ) -> dict[str, Any]:
        """Implementation B: Wait until expected state is reached (window/element/predicate), or fail on timeout.

        Checks `abort_checker()` (e.g., Guardian pending / emergency stop) and `takeover_baseline`
        (mouse moved > 45px) on every poll so polling aborts immediately rather than waiting 2s.
        """
        t0 = time.perf_counter()
        deadline = t0 + (timeout_ms / 1000.0)
        has_expectation = any([
            expected_window,
            expected_element_runtime_id,
            expected_element_name,
            expected_predicate is not None,
        ])
        prev: Optional[tuple[str, tuple[int, int]]] = None
        polls = 0
        last_win = ""
        while time.perf_counter() < deadline:
            polls += 1
            if abort_checker is not None:
                abort_reason = abort_checker()
                if abort_reason:
                    return {
                        "stable": False,
                        "reason": str(abort_reason),
                        "polls": polls,
                        "window": last_win,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
            if takeover_baseline is not None:
                cx, cy = WindowsExecutor.get_cursor_pos()
                if abs(cx - takeover_baseline[0]) > 45 or abs(cy - takeover_baseline[1]) > 45:
                    return {
                        "stable": False,
                        "reason": "user_takeover",
                        "polls": polls,
                        "window": last_win,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
            last_win = WindowsExecutor.get_active_window_title()
            if has_expectation:
                ok_win = (expected_window is None) or (expected_window.lower() in last_win.lower())
                ok_pred = (expected_predicate is None) or bool(expected_predicate())
                ok_el = True
                if expected_element_runtime_id or expected_element_name:
                    ok_el = WindowsExecutor.element_exists_scoped(
                        runtime_id=expected_element_runtime_id,
                        name=expected_element_name,
                    )
                if ok_win and ok_pred and ok_el:
                    return {
                        "stable": True,
                        "reason": "expected_state_reached",
                        "polls": polls,
                        "window": last_win,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
            else:
                cur = (last_win, WindowsExecutor.get_cursor_pos())
                if prev is not None and cur == prev:
                    return {
                        "stable": True,
                        "reason": "unchanged",
                        "polls": polls,
                        "window": cur[0],
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    }
                prev = cur
            time.sleep(poll_ms / 1000.0)
        return {
            "stable": False,
            "reason": "timeout",
            "polls": polls,
            "window": last_win,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    @staticmethod
    def verify_action_outcome(
        cmd: StructuredCommand,
        mode: str,
        timeout_ms: int = 1500,
    ) -> dict[str, str]:
        """Verify whether the requested desktop outcome actually occurred (separate from execution status)."""
        if mode == "dry-run":
            return {
                "verification_status": "unverified",
                "verification_method": "dry_run",
                "message": "Dry-run simulation; no desktop state changed",
            }
        if cmd.action in {"launch_app", "focus_window"} and cmd.target:
            base = cmd.target.split("\\")[-1].replace(".exe", "")
            alias = {"calc": "calculator", "notepad": "notepad", "winword": "word", "excel": "excel"}.get(base.lower(), base)
            chk = WindowsExecutor.wait_until_stable(timeout_ms=timeout_ms, poll_ms=50, expected_window=alias)
            if chk.get("stable"):
                return {
                    "verification_status": "verified",
                    "verification_method": "window_detection",
                    "message": f"Verified window '{chk.get('window')}' is active",
                }
            return {
                "verification_status": "failed",
                "verification_method": "window_detection",
                "message": f"Expected window matching '{alias}' did not become active",
            }
        if cmd.action == "close_window" and cmd.target:
            fg = WindowsExecutor.get_active_window_title()
            if cmd.target.lower() not in fg.lower():
                return {
                    "verification_status": "verified",
                    "verification_method": "window_closed",
                    "message": f"Verified '{cmd.target}' is no longer active foreground window",
                }
            return {
                "verification_status": "failed",
                "verification_method": "window_closed",
                "message": f"Target window '{cmd.target}' is still active",
            }
        return {
            "verification_status": "unverified",
            "verification_method": "none",
            "message": f"No post-action state check defined for '{cmd.action}'",
        }

    def execute(
        self,
        cmd: StructuredCommand,
        mode: str,
        expected_element_runtime_id: Optional[str] = None,
        expected_element_name: Optional[str] = None,
        expected_window: Optional[str] = None,
        element_checker: Optional[Any] = None,
    ) -> ExecutionOutcome:
        t0 = time.perf_counter()

        if mode == "dry-run":
            return ExecutionOutcome(
                ok=True,
                message=f"[DRY-RUN] Would execute {cmd.action} (target={cmd.target}, x={cmd.x}, y={cmd.y}, text={cmd.text})",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                verified=True,
            )

        if mode == "guide":
            if cmd.action.startswith("guide_") or cmd.action in {"say", "wait", "inspect", "done", "fail"}:
                return ExecutionOutcome(
                    ok=True,
                    message=f"[GUIDE] {cmd.action}: {cmd.reason or cmd.text or cmd.target or ''}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    verified=True,
                )
            return ExecutionOutcome(
                ok=False,
                message=f"[GUIDE] Blocked computer action '{cmd.action}'",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                verified=False,
            )

        if sys.platform != "win32":
            return ExecutionOutcome(False, "WindowsExecutor requires win32", (time.perf_counter() - t0) * 1000.0)

        # Fast window guard (~1 ms): verify expected_window matches foreground OR its GA_ROOTOWNER (modal child)
        if expected_window and cmd.action in {"press", "press_key", "hotkey", "type", "type_text", "click", "double_click", "right_click"}:
            fg_title = self.get_active_window_title()
            matched = expected_window.lower() in fg_title.lower()
            if not matched and sys.platform == "win32":
                try:
                    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                    fg = user32.GetForegroundWindow()
                    if fg:
                        owner = user32.GetAncestor(fg, 3)  # GA_ROOTOWNER = 3
                        if owner and owner != fg:
                            ln = user32.GetWindowTextLengthW(owner)
                            if ln > 0:
                                buf = ctypes.create_unicode_buffer(ln + 1)
                                user32.GetWindowTextW(owner, buf, ln + 1)
                                matched = expected_window.lower() in buf.value.lower()
                except Exception:
                    pass
            if not matched:
                return ExecutionOutcome(
                    ok=False,
                    message=f"[ABORTED] Foreground window '{fg_title}' (and owner) does not match expected '{expected_window}'",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    verified=False,
                )

        # Safety guard (Case A: only actions specifying expected_element_* pay the ~15 ms Rust UIA check)
        if expected_element_runtime_id or expected_element_name:
            exists = (
                bool(element_checker(expected_element_runtime_id, expected_element_name))
                if element_checker is not None
                else self.element_exists_scoped(
                    runtime_id=expected_element_runtime_id,
                    name=expected_element_name,
                )
            )
            if not exists:
                return ExecutionOutcome(
                    ok=False,
                    message=(
                        f"[ABORTED] Expected target element gone before execution "
                        f"(runtime_id={expected_element_runtime_id}, name={expected_element_name})"
                    ),
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    verified=False,
                )

        try:
            msg = self._exec_win32(cmd)
            return ExecutionOutcome(True, msg, (time.perf_counter() - t0) * 1000.0, verified=True)
        except Exception as exc:
            return ExecutionOutcome(False, f"Execution error: {exc}", (time.perf_counter() - t0) * 1000.0, verified=False)

    @staticmethod
    def _resolve_coords(cmd: StructuredCommand) -> tuple[int, int]:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        sw = max(1, user32.GetSystemMetrics(0))
        sh = max(1, user32.GetSystemMetrics(1))
        x = float(cmd.x or 0)
        y = float(cmd.y or 0)
        if cmd.coord_space == "norm1000":
            return int((x / 1000.0) * sw), int((y / 1000.0) * sh)
        return int(x), int(y)

    def _exec_win32(self, cmd: StructuredCommand) -> str:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]

        if cmd.action == "move" and cmd.x is not None and cmd.y is not None:
            px, py = self._resolve_coords(cmd)
            self._move_smooth_sendinput(px, py)
            return f"Moved cursor smoothly to ({px}, {py})"

        if cmd.action in {"click", "double_click", "right_click", "middle_click"}:
            if cmd.x is not None and cmd.y is not None:
                px, py = self._resolve_coords(cmd)
                self._move_smooth_sendinput(px, py)
                time.sleep(0.05)
            else:
                px, py = 0, 0
            down_flag, up_flag = 0x0002, 0x0004
            if cmd.action == "right_click":
                down_flag, up_flag = 0x0008, 0x0010
            elif cmd.action == "middle_click":
                down_flag, up_flag = 0x0020, 0x0040
            clicks = 2 if cmd.action == "double_click" else 1
            for _ in range(clicks):
                user32.mouse_event(down_flag, 0, 0, 0, 0)
                user32.mouse_event(up_flag, 0, 0, 0, 0)
            return f"Performed {cmd.action} at ({px}, {py})"

        if cmd.action == "scroll":
            dy = int(cmd.dy or 0)
            if dy != 0:
                user32.mouse_event(0x0800, 0, 0, dy * 120, 0)
            return f"Scrolled dy={dy}"

        if cmd.action == "type" and cmd.text is not None:
            for ch in cmd.text:
                code = ord(ch)
                if ch == "\n":
                    user32.keybd_event(0x0D, 0, 0, 0)
                    user32.keybd_event(0x0D, 0, 2, 0)
                else:
                    vk = user32.VkKeyScanW(code)
                    if vk != -1:
                        shift = (vk >> 8) & 1
                        if shift:
                            user32.keybd_event(0x10, 0, 0, 0)
                        user32.keybd_event(vk & 0xFF, 0, 0, 0)
                        user32.keybd_event(vk & 0xFF, 0, 2, 0)
                        if shift:
                            user32.keybd_event(0x10, 0, 2, 0)
            return f"Typed {len(cmd.text)} characters"

        if cmd.action == "press" and cmd.key:
            return self._press_keys([cmd.key])

        if cmd.action == "hotkey" and cmd.keys:
            return self._press_keys(cmd.keys)

        if cmd.action == "launch_app" and cmd.target:
            import os
            try:
                if cmd.target.startswith(("ms-", "http://", "https://")) or cmd.target.lower().endswith(".lnk"):
                    os.startfile(cmd.target)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen([cmd.target], shell=False)
            except FileNotFoundError:
                try:
                    os.startfile(cmd.target)  # type: ignore[attr-defined]
                except OSError:
                    # Fallback to Chrome search if not an installed desktop app
                    import urllib.parse
                    url = f"https://www.google.com/search?q={urllib.parse.quote_plus(cmd.target)}"
                    webbrowser.open(url)
                    return f"Desktop app '{cmd.target}' not found; opened in browser ({url})"
            WindowsExecutor.wait_until_stable(timeout_ms=2000, poll_ms=50)
            return f"Launched application '{cmd.target}'"

        if cmd.action == "close_window" and cmd.target:
            name = cmd.target.strip().lower()
            exe = name if name.endswith(".exe") else f"{name}.exe"
            res = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True)
            if res.returncode == 0:
                return f"Closed application '{exe}'"
            return f"Could not close '{exe}': {res.stderr.strip()}"

        if cmd.action == "open_url" and cmd.target:
            if not cmd.target.startswith(("http://", "https://")):
                raise ValueError("Only http/https URLs are permitted")
            webbrowser.open(cmd.target)
            return f"Opened URL {cmd.target}"

        if cmd.action == "wait":
            ms = min(8000, max(50, cmd.duration_ms or 500))
            time.sleep(ms / 1000.0)
            return f"Waited {ms}ms"

        if cmd.action in {"say", "inspect", "done", "fail"}:
            return f"{cmd.action}: {cmd.text or cmd.reason or 'ok'}"

        return f"Handled {cmd.action}"

    @staticmethod
    def _press_keys(keys: list[str]) -> str:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        vk_map = {
            "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
            "win": 0x5B, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
            "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08,
            "delete": 0x2E, "f4": 0x73, "f11": 0x7A,
        }
        vks = []
        for k in keys:
            kl = k.lower()
            if kl in vk_map:
                vks.append(vk_map[kl])
            elif len(kl) == 1 and (kl.isalnum() or kl in {"/", "."}):
                if kl == "/":
                    vks.append(0xBF)  # VK_OEM_2 ('/')
                elif kl == ".":
                    vks.append(0xBE)  # VK_OEM_PERIOD
                else:
                    vks.append(ord(kl.upper()))
        for vk in vks:
            user32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(vks):
            user32.keybd_event(vk, 0, 2, 0)
        return f"Pressed {'+'.join(keys)}"
