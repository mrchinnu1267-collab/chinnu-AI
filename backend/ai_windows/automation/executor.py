from __future__ import annotations

import ctypes
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass

from ai_windows.planner.engine import StructuredCommand


@dataclass
class ExecutionOutcome:
    ok: bool
    message: str
    latency_ms: float
    verified: bool = False


class WindowsExecutor:
    """Executes validated StructuredCommands on Windows (or simulates in dry-run/guide)."""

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
    def wait_until_stable(timeout_ms: int = 2000, poll_ms: int = 50) -> dict[str, Any]:
        """Re-observe foreground window & cursor at checkpoints until 2 consecutive polls match (or timeout)."""
        deadline = time.perf_counter() + (timeout_ms / 1000.0)
        prev: Optional[tuple[str, tuple[int, int]]] = None
        polls = 0
        while time.perf_counter() < deadline:
            polls += 1
            cur = (WindowsExecutor.get_active_window_title(), WindowsExecutor.get_cursor_pos())
            if prev is not None and cur == prev:
                return {"stable": True, "polls": polls, "window": cur[0]}
            prev = cur
            time.sleep(poll_ms / 1000.0)
        return {"stable": False, "polls": polls, "window": prev[0] if prev else ""}

    def execute(self, cmd: StructuredCommand, mode: str) -> ExecutionOutcome:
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
