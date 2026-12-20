from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Optional

import psutil


_ALIASES: dict[str, str] = {
    "calc": "calculator",
    "calculator": "calculator",
    "notepad": "notepad",
    "chrome": "google chrome",
    "google chrome": "google chrome",
    "edge": "microsoft edge",
    "msedge": "microsoft edge",
    "vscode": "visual studio code",
    "vs code": "visual studio code",
    "code": "visual studio code",
    "excel": "excel",
    "word": "word",
    "powerpoint": "powerpoint",
    "explorer": "file explorer",
}


class DesktopIntelligenceService:
    """Windows-native installed app discovery, running process detection, window enumeration, and alias resolver."""

    def __init__(self, cache_ttl_s: float = 30.0) -> None:
        self.cache_ttl_s = cache_ttl_s
        self._apps_cache: list[dict[str, Any]] = []
        self._cache_ts: float = 0.0

    def discover_installed_apps(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        now = time.time()
        if not force_refresh and self._apps_cache and (now - self._cache_ts) < self.cache_ttl_s:
            return self._apps_cache

        apps: dict[str, dict[str, Any]] = {}
        # 1. Well-known Windows executables on PATH / WindowsApps
        for disp, exe in (
            ("Notepad", "notepad.exe"),
            ("Calculator", "calc.exe"),
            ("File Explorer", "explorer.exe"),
            ("Command Prompt", "cmd.exe"),
            ("PowerShell", "powershell.exe"),
            ("Microsoft Edge", "msedge.exe"),
            ("Google Chrome", "chrome.exe"),
            ("Visual Studio Code", "code.exe"),
        ):
            path = shutil.which(exe)
            if path:
                apps[disp.lower()] = {
                    "name": disp,
                    "executable": path,
                    "installed": True,
                    "launch_supported": True,
                    "source": "path",
                }

        # 2. Windows Registry App Paths (HKLM / HKCU)
        if sys.platform == "win32":
            import winreg
            subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, subkey) as root:
                        i = 0
                        while True:
                            try:
                                name = winreg.EnumKey(root, i)
                                i += 1
                                with winreg.OpenKey(root, name) as k:
                                    val, _ = winreg.QueryValueEx(k, None)
                                    exe_path = str(val).strip().strip('"')
                                    clean = Path(name).stem.replace("_", " ").title()
                                    if clean.lower() not in apps and exe_path:
                                        apps[clean.lower()] = {
                                            "name": clean,
                                            "executable": exe_path,
                                            "installed": os.path.exists(exe_path) or bool(shutil.which(name)),
                                            "launch_supported": True,
                                            "source": "registry",
                                        }
                            except OSError:
                                break
                except OSError:
                    continue

        self._apps_cache = sorted(apps.values(), key=lambda x: x["name"].lower())
        self._cache_ts = now
        return self._apps_cache

    @staticmethod
    def list_windows() -> list[dict[str, Any]]:
        if sys.platform != "win32":
            return []
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        fg = int(user32.GetForegroundWindow() or 0)
        windows: list[dict[str, Any]] = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lp: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            ln = user32.GetWindowTextLengthW(hwnd)
            if ln <= 0:
                return True
            buf = ctypes.create_unicode_buffer(ln + 1)
            user32.GetWindowTextW(hwnd, buf, ln + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            windows.append({
                "hwnd": int(hwnd),
                "title": title,
                "pid": int(pid.value),
                "is_foreground": int(hwnd) == fg,
                "is_visible": True,
            })
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        return windows

    def list_running_apps(self) -> list[dict[str, Any]]:
        wins = self.list_windows()
        win_by_pid: dict[int, list[dict[str, Any]]] = {}
        for w in wins:
            win_by_pid.setdefault(w["pid"], []).append(w)

        grouped: dict[str, dict[str, Any]] = {}
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                info = proc.info
                pname = str(info.get("name") or "")
                pid = int(info["pid"])
                if not pname:
                    continue
                key = pname.lower()
                entry = grouped.setdefault(
                    key,
                    {
                        "name": Path(pname).stem,
                        "process_name": pname,
                        "executable": info.get("exe") or "",
                        "process_ids": [],
                        "windows": [],
                        "has_visible_window": False,
                        "running": True,
                    },
                )
                entry["process_ids"].append(pid)
                if pid in win_by_pid:
                    entry["windows"].extend(win_by_pid[pid])
                    entry["has_visible_window"] = True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return sorted(grouped.values(), key=lambda x: x["name"].lower())

    def resolve_app(self, query: str) -> dict[str, Any]:
        q_norm = _ALIASES.get(query.strip().lower(), query.strip().lower())
        installed = self.discover_installed_apps()
        running = self.list_running_apps()
        wins = self.list_windows()

        matched_installed = [a for a in installed if q_norm in a["name"].lower() or q_norm in a["executable"].lower()]
        matched_running = [r for r in running if q_norm in r["name"].lower() or q_norm in r["process_name"].lower()]
        matched_windows = [w for w in wins if q_norm in w["title"].lower()]

        return {
            "query": query,
            "normalized_query": q_norm,
            "installed": bool(matched_installed),
            "running": bool(matched_running),
            "installed_matches": matched_installed,
            "running_matches": matched_running,
            "window_matches": matched_windows,
            "ambiguous_windows": len(matched_windows) > 1,
        }
