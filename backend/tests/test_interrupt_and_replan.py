from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from ai_windows.automation.executor import WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.tasks.manager import TaskOrchestrator
from ai_windows.vision.observer import ScreenObserver
from ai_windows.voice.subsystem import ChinnuWakeListener


def test_interruption_classifier_cases() -> None:
    assert ChinnuWakeListener.classify_interruption("Stop. Open Notepad.") == (True, "open notepad")
    assert ChinnuWakeListener.classify_interruption("Stop") == (True, None)
    assert ChinnuWakeListener.classify_interruption("Cancel that and open Calculator") == (True, "open calculator")
    assert ChinnuWakeListener.classify_interruption("Abort") == (True, None)
    assert ChinnuWakeListener.classify_interruption("Don't stop the current task") == (False, None)
    assert ChinnuWakeListener.classify_interruption("Open Notepad and type stop") == (False, None)


def test_interrupt_and_replan_waits_for_terminal_and_runs_replacement(tmp_path: Path) -> None:
    db = Database(tmp_path / "int_replan.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    task_a = db.create_task("Open Chrome", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    db.update_task(task_a["id"], status="active")
    orch.active_tasks.add(task_a["id"])
    orch._cancel_tokens[task_a["id"]] = asyncio.Event()

    async def _run() -> dict:
        with patch.object(orch.executor, "release_all_inputs_win32"):
            return await orch.interrupt_and_replan("open notepad", mode="dry-run")

    res = asyncio.run(_run())
    assert db.get_task(task_a["id"])["status"] == "cancelled"  # type: ignore[index]
    assert res["status"] == "completed"
    assert res["instruction"] == "open notepad"


def test_interrupt_timeout_does_not_launch_replacement(tmp_path: Path) -> None:
    db = Database(tmp_path / "int_timeout.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    task_a = db.create_task("Stuck Task", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    db.update_task(task_a["id"], status="active")
    orch.active_tasks.add(task_a["id"])

    async def _run() -> dict:
        with patch.object(orch, "cancel_task", return_value={"ok": False}):
            return await orch.interrupt_and_replan("open notepad", mode="dry-run", timeout_s=0.06)

    res = asyncio.run(_run())
    assert res["status"] == "cancel_timeout"


def test_rapid_replacement_generation_supersedes_older_request(tmp_path: Path) -> None:
    """C2/C3: Rapid B then C supersedes B; only latest generation C executes."""
    db = Database(tmp_path / "int_gen.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    task_a = db.create_task("Task A", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    db.update_task(task_a["id"], status="active")
    orch.active_tasks.add(task_a["id"])
    orch._cancel_tokens[task_a["id"]] = asyncio.Event()

    async def _run() -> tuple[dict, dict]:
        with patch.object(orch.executor, "release_all_inputs_win32"):
            # Launch B and C concurrently; C bumps generation so B must return superseded
            res_b, res_c = await asyncio.gather(
                orch.interrupt_and_replan("open notepad", mode="dry-run"),
                orch.interrupt_and_replan("open calculator", mode="dry-run"),
            )
            return res_b, res_c

    res_b, res_c = asyncio.run(_run())
    assert res_b["status"] == "superseded"
    assert res_c["status"] == "completed"
    assert res_c["instruction"] == "open calculator"


def test_natural_completion_during_interrupt_remains_consistent(tmp_path: Path) -> None:
    """C5: If Task A already finished naturally, cancel_task returns already_completed cleanly."""
    db = Database(tmp_path / "int_nat.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())

    task_a = db.create_task("Task A", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream:latest")
    db.update_task(task_a["id"], status="completed", result_summary="done")

    res = asyncio.run(orch.interrupt_and_replan("open notepad", mode="dry-run"))
    assert db.get_task(task_a["id"])["status"] == "completed"  # type: ignore[index]
    assert res["status"] == "completed"
    assert res["instruction"] == "open notepad"

