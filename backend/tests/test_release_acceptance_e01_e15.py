from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.automation.executor import WindowsExecutor
from ai_windows.storage.db import Database
from ai_windows.voice.subsystem import ChinnuWakeListener


def _cleanup(proc: str) -> None:
    subprocess.run(["taskkill", "/F", "/IM", proc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_release_acceptance_e01_to_e15_core(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "rc1.db")
    with TestClient(app) as client:
        # E01 + E03: Voice "Chinnu, open Calculator" & "Open Notepad" + Execution Trace
        ev: list[str] = []
        wl = ChinnuWakeListener(on_command=lambda c, _: ev.append(c), on_wake=lambda _: None, on_level=lambda _: None)
        wl._handle_utterance("Chinnu, open Calculator")
        wl._handle_utterance("Open Notepad")
        assert ev == ["open calculator", "open notepad"]

        r_calc = client.post("/api/tasks/run", json={"instruction": ev[0], "mode": "drive", "source": "voice"}).json()
        assert r_calc["status"] == "completed"
        assert r_calc["verification"]["verification_status"] == "verified"
        assert r_calc["trace"]["source"] == "voice"
        assert r_calc["trace"]["final_status"] == "completed"

        # E14: Rapid duplicate voice command rejected within 3.5s
        ev.clear()
        wl._handle_utterance("Open Calculator")
        wl._handle_utterance("Open Calculator")
        assert len(ev) == 1

        # E15: WebSocket /v1/session disconnect/reconnect + /status recovery
        with client.websocket_connect("/v1/session") as ws:
            ws.send_json({"type": "ping"})
        st = client.get(f"/api/tasks/{r_calc['id']}/status").json()
        assert st["progress_percent"] == 100

    _cleanup("CalculatorApp.exe")


def test_release_acceptance_smart_reuse_ambiguous_and_uninstalled() -> None:
    svc = MagicMock()
    ex = WindowsExecutor(desktop_intelligence=svc)

    # E04: Two Notepad windows -> ambiguous
    svc.resolve_app.return_value = {
        "installed": True,
        "installed_matches": [{"executable": "notepad.exe"}],
        "window_matches": [{"hwnd": 11, "title": "Note 1"}, {"hwnd": 12, "title": "Note 2"}],
        "normalized_query": "notepad",
    }
    assert ex.open_or_focus_application("notepad")["status"] == "ambiguous"

    # E05: Uninstalled app -> not_found
    svc.resolve_app.return_value = {"installed": False, "installed_matches": [], "window_matches": [], "normalized_query": "foo"}
    assert ex.open_or_focus_application("foo")["status"] == "not_found"


def test_release_acceptance_recovery_and_resume_gate(tmp_path: Path) -> None:
    db_file = tmp_path / "rc1_rec.db"
    db = Database(db_file)
    t = db.create_task("open notepad", mode="dry-run")
    db.update_task(t["id"], status="active")

    # E11 + E12: Restart recovers as interrupted -> resume requires approval
    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        st = client.get(f"/api/tasks/{t['id']}/status").json()
        assert st["status"] == "interrupted"
        assert client.post(f"/api/tasks/{t['id']}/resume", json={"approved": False}).json()["status"] == "approval_required"
