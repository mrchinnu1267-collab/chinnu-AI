from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.automation.executor import WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.tasks.manager import TaskOrchestrator
from ai_windows.vision.observer import ScreenObserver


def test_task_cancellation_lifecycle_and_isolation(tmp_path: Path) -> None:
    db = Database(tmp_path / "cancel.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    t_a = db.create_task("Task A", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    t_b = db.create_task("Task B", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    t_done = db.create_task("Task Done", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    db.update_task(t_done["id"], status="completed", result_summary="ok")

    ev_a = asyncio.Event()
    ev_b = asyncio.Event()
    orch._cancel_tokens[t_a["id"]] = ev_a
    orch._cancel_tokens[t_b["id"]] = ev_b
    orch.active_tasks.update({t_a["id"], t_b["id"]})

    # 1. Cancel A only -> B stays untouched
    with patch.object(orch.executor, "release_all_inputs_win32") as mock_rel:
        r1 = orch.cancel_task(t_a["id"])
    assert r1["ok"] is True and r1["status"] == "cancelled"
    assert ev_a.is_set() is True
    assert ev_b.is_set() is False
    assert t_b["id"] in orch.active_tasks
    mock_rel.assert_called_once()

    # 2. Idempotent second cancel on A
    r2 = orch.cancel_task(t_a["id"])
    assert r2["ok"] is True and r2["status"] == "cancelled" and r2.get("idempotent") is True

    # 3. Completed task cannot be cancelled retroactively
    r3 = orch.cancel_task(t_done["id"])
    assert r3["ok"] is False and r3["status"] == "already_completed"
    assert db.get_task(t_done["id"])["status"] == "completed"  # type: ignore[index]


def test_task_cancel_and_status_http_endpoints(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_cancel.db")
    with TestClient(app) as client:
        r_run = client.post("/api/tasks/run", json={"instruction": "open notepad", "mode": "dry-run"})
        assert r_run.status_code == 200
        tid = r_run.json()["id"]

        r_st = client.get(f"/api/tasks/{tid}/status")
        assert r_st.status_code == 200
        assert r_st.json()["status"] == "completed"

        r_can = client.post(f"/api/tasks/{tid}/cancel")
        assert r_can.status_code == 200
        assert r_can.json()["status"] == "already_completed"

        assert client.post("/api/tasks/nonexistent_id/cancel").status_code == 404
        assert client.get("/api/tasks/nonexistent_id/status").status_code == 404


def test_mid_execution_cancellation_stops_remaining_steps_and_never_reports_completed(tmp_path: Path) -> None:
    """Real multi-step execution: Step 1 runs -> cancel_task fires -> Steps 2 & 3 never run -> status == 'cancelled'."""
    from types import SimpleNamespace
    from ai_windows.planner.engine import StructuredCommand

    db = Database(tmp_path / "mid_exec_cancel.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    executed_steps: list[str] = []
    plan = SimpleNamespace(
        summary="3-step desktop task",
        commands=[
            StructuredCommand(action="wait", duration_ms=10, target="step1"),
            StructuredCommand(action="type", text="should_not_type", target="step2"),
            StructuredCommand(action="press", key="enter", target="step3"),
        ],
    )

    orig_execute = orch.executor.execute

    def _wrapped_execute(cmd, mode="drive", **kwargs):
        executed_steps.append(cmd.target or cmd.action)
        res = orig_execute(cmd, mode="dry-run")
        if cmd.target == "step1":
            # Cancel mid-execution right after step1 finishes
            assert orch.active_task_id is not None
            orch.cancel_task(orch.active_task_id, reason="Mid-execution cancel")
        return res

    async def _run() -> dict:
        with patch.object(orch.planner, "plan", return_value=plan), \
             patch.object(orch.executor, "execute", side_effect=_wrapped_execute), \
             patch.object(orch.executor, "release_all_inputs_win32") as mock_rel:
            out = await orch.run_instruction("run 3 steps", mode="drive")
            assert mock_rel.called
            return out

    result = asyncio.run(_run())
    assert result["status"] == "cancelled"
    assert executed_steps == ["step1"]

