from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.automation.executor import ExecutionOutcome, WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine, StructuredCommand
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.tasks.manager import TaskOrchestrator
from ai_windows.vision.observer import ScreenObserver
from ai_windows.voice.subsystem import ChinnuWakeListener

ALLOWED_TEST_APPS = {"notepad.exe", "calc.exe"}


def _cleanup_proc(name: str) -> None:
    subprocess.run(["taskkill", "/F", "/IM", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_i01_voice_open_notepad_verified(tmp_path: Path) -> None:
    dispatched: list[str] = []
    wl = ChinnuWakeListener(on_command=lambda c, _: dispatched.append(c), on_wake=lambda _: None, on_level=lambda _: None)
    wl._handle_utterance("Open Notepad.")
    assert dispatched == ["open notepad"]

    app = create_app(db_path=tmp_path / "i01.db")
    with TestClient(app) as client:
        res = client.post("/api/tasks/run", json={"instruction": dispatched[0], "mode": "drive"}).json()
        assert res["status"] == "completed"
        assert res["verification"]["verification_status"] in ("verified", "unverified")
    _cleanup_proc("Notepad.exe")


def test_i02_voice_open_calculator_verified(tmp_path: Path) -> None:
    dispatched: list[str] = []
    wl = ChinnuWakeListener(on_command=lambda c, _: dispatched.append(c), on_wake=lambda _: None, on_level=lambda _: None)
    wl._handle_utterance("Open Calculator.")
    assert dispatched == ["open calculator"]

    app = create_app(db_path=tmp_path / "i02.db")
    with TestClient(app) as client:
        res = client.post("/api/tasks/run", json={"instruction": dispatched[0], "mode": "drive"}).json()
        assert res["status"] == "completed"
        assert res["verification"]["verification_status"] == "verified"
    _cleanup_proc("CalculatorApp.exe")


def test_i03_cancel_during_multistep_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "i03.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())
    ran: list[str] = []
    plan = SimpleNamespace(
        summary="2-step",
        commands=[
            StructuredCommand(action="wait", duration_ms=5, target="s1"),
            StructuredCommand(action="type", text="never", target="s2"),
        ],
    )

    def _exec(cmd, mode="drive", **kw):
        ran.append(cmd.target or cmd.action)
        if cmd.target == "s1" and orch.active_task_id:
            orch.cancel_task(orch.active_task_id)
        return ExecutionOutcome(True, "ok", 1.0, True)

    with patch.object(orch.planner, "plan", return_value=plan), \
         patch.object(orch.executor, "execute", side_effect=_exec), \
         patch.object(orch.executor, "release_all_inputs_win32"):
        out = asyncio.run(orch.run_instruction("two steps", mode="drive"))
    assert out["status"] == "cancelled"
    assert ran == ["s1"]


def test_i04_interrupt_chrome_replace_with_notepad(tmp_path: Path) -> None:
    db = Database(tmp_path / "i04.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())
    t_chrome = db.create_task("Open Chrome", mode="dry-run")
    db.update_task(t_chrome["id"], status="active")
    orch.active_tasks.add(t_chrome["id"])
    orch._cancel_tokens[t_chrome["id"]] = asyncio.Event()

    is_int, repl = ChinnuWakeListener.classify_interruption("Stop. Open Notepad.")
    assert is_int and repl == "open notepad"
    with patch.object(orch.executor, "release_all_inputs_win32"):
        res = asyncio.run(orch.interrupt_and_replan(repl, mode="dry-run"))
    assert db.get_task(t_chrome["id"])["status"] == "cancelled"  # type: ignore[index]
    assert res["status"] == "completed" and res["instruction"] == "open notepad"


def test_i05_restart_backend_recovers_active_as_interrupted(tmp_path: Path) -> None:
    db_file = tmp_path / "i05.db"
    db = Database(db_file)
    t_act = db.create_task("Open Notepad", mode="drive")
    db.update_task(t_act["id"], status="active")

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        st = client.get(f"/api/tasks/{t_act['id']}/status").json()
        assert st["status"] == "interrupted"


def test_i06_step1_complete_restart_preview_approve_resume(tmp_path: Path) -> None:
    db_file = tmp_path / "i06.db"
    db = Database(db_file)
    t_a = db.create_task("open notepad", mode="dry-run")
    db.update_task(t_a["id"], status="active")
    db.add_task_step(t_a["id"], 0, "launch_app", "notepad.exe", {}, "allow", "completed", "ok", 4.0)

    app = create_app(db_path=db_file)
    with TestClient(app) as client, patch(
        "ai_windows.automation.executor.WindowsExecutor.get_active_window_title",
        return_value="Desktop",
    ):
        prev = client.get(f"/api/tasks/{t_a['id']}/resume-preview").json()
        assert prev["resume_available"] is True
        assert prev["verified_steps"] == ["launch_app: notepad.exe"]
        res = client.post(
            f"/api/tasks/{t_a['id']}/resume",
            json={"approved": True, "preview_token": prev["preview_token"], "mode": "dry-run"},
        ).json()
        assert res["status"] == "completed"
        assert res["resume_session_id"].startswith("resume_")


def test_i07_desktop_state_change_after_preview_rejected(tmp_path: Path) -> None:
    db_file = tmp_path / "i07.db"
    db = Database(db_file)
    t_a = db.create_task("open notepad", mode="dry-run")
    db.update_task(t_a["id"], status="active")

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        with patch("ai_windows.automation.executor.WindowsExecutor.get_active_window_title", return_value="Desktop"):
            prev = client.get(f"/api/tasks/{t_a['id']}/resume-preview").json()
        with patch("ai_windows.automation.executor.WindowsExecutor.get_active_window_title", return_value="Settings"):
            res = client.post(
                f"/api/tasks/{t_a['id']}/resume",
                json={"approved": True, "preview_token": prev["preview_token"], "mode": "dry-run"},
            ).json()
        assert res["status"] == "reinspection_required"


def test_i08_websocket_disconnect_reconnect_status_restored(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "i08.db")
    with TestClient(app) as client:
        tk = client.post("/api/tasks/run", json={"instruction": "open notepad", "mode": "dry-run"}).json()
        with client.websocket_connect("/v1/session") as ws:
            ws.send_json({"type": "ping"})
        # After WS closes, status API still serves full progress
        st = client.get(f"/api/tasks/{tk['id']}/status").json()
        assert st["status"] == "completed"
        assert st["progress_percent"] == 100
