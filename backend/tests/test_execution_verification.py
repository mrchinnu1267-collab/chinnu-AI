from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ai_windows.automation.executor import ExecutionOutcome, WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine, StructuredCommand
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.tasks.manager import TaskOrchestrator
from ai_windows.vision.observer import ScreenObserver


def test_verify_outcome_verified_and_failed() -> None:
    cmd_launch = StructuredCommand(action="launch_app", target="notepad.exe")
    with patch.object(WindowsExecutor, "wait_until_stable", return_value={"stable": True, "window": "Untitled - Notepad"}):
        v_ok = WindowsExecutor.verify_action_outcome(cmd_launch, mode="drive")
    assert v_ok["verification_status"] == "verified"
    assert v_ok["verification_method"] == "window_detection"

    with patch.object(WindowsExecutor, "wait_until_stable", return_value={"stable": False, "window": "Desktop"}):
        v_fail = WindowsExecutor.verify_action_outcome(cmd_launch, mode="drive")
    assert v_fail["verification_status"] == "failed"

    v_dry = WindowsExecutor.verify_action_outcome(cmd_launch, mode="dry-run")
    assert v_dry["verification_status"] == "unverified"


def test_orchestrator_returns_verification_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "verify_orch.db")
    orch = TaskOrchestrator(db, SafetyGate(), ScreenObserver(), PlannerEngine(), DecisionEngine(), WindowsExecutor())
    plan = SimpleNamespace(summary="Open Notepad", commands=[StructuredCommand(action="launch_app", target="notepad.exe")])

    async def _run() -> dict:
        with patch.object(orch.planner, "plan", return_value=plan), \
             patch.object(orch.executor, "execute", return_value=ExecutionOutcome(True, "Launched", 5.0, True)), \
             patch.object(WindowsExecutor, "wait_until_stable", return_value={"stable": False, "window": "Desktop"}):
            return await orch.run_instruction("open notepad", mode="drive")

    res = asyncio.run(_run())
    assert res["status"] == "completed"
    assert res["verification"]["verification_status"] == "failed"
    assert res["verification"]["verification_method"] == "window_detection"
