from __future__ import annotations

import difflib
import os
import sys
from pathlib import Path
from typing import Optional


class AppDiscoveryManager:
    """Discovers installed Windows desktop applications via Registry App Paths and Start Menu shortcuts."""

    def __init__(self) -> None:
        self._cache: Optional[dict[str, str]] = None

    def scan(self, force: bool = False) -> dict[str, str]:
        if self._cache is not None and not force:
            return self._cache

        apps: dict[str, str] = {}
        # 1. Start Menu & Desktop .lnk shortcuts
        roots = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path.home() / "Desktop",
            Path.home() / "OneDrive" / "Desktop",
        ]
        for root in roots:
            if not root.exists():
                continue
            try:
                for p in root.rglob("*.lnk"):
                    name = p.stem.lower().strip()
                    if name and "uninstall" not in name and "readme" not in name:
                        apps.setdefault(name, str(p))
            except Exception:
                pass

        # 2. Windows Registry App Paths
        if sys.platform == "win32":
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                        idx = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(key, idx)
                                idx += 1
                                with winreg.OpenKey(key, sub) as sk:
                                    exe_path, _ = winreg.QueryValueEx(sk, "")
                                    if exe_path and Path(str(exe_path).strip('"')).exists():
                                        stem = Path(sub).stem.lower()
                                        apps.setdefault(stem, str(exe_path).strip('"'))
                            except OSError:
                                break
                except OSError:
                    pass

        self._cache = apps
        return apps

    def find_app(self, query: str) -> Optional[str]:
        apps = self.scan()
        q = query.strip().lower()
        if q in apps:
            return apps[q]
        for k, path in apps.items():
            if q in k:
                return path
        matches = difflib.get_close_matches(q, apps.keys(), n=1, cutoff=0.76)
        if matches:
            return apps[matches[0]]
        return None
