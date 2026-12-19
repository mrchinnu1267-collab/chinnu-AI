from __future__ import annotations

import asyncio
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_windows.automation.executor import WindowsExecutor
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine, StructuredCommand
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.tasks.manager import TaskOrchestrator
from ai_windows.vision.observer import ScreenObserver


def test_wait_until_stable_expected_state_reached() -> None:
    """Implementation B: returns stable=True with reason='expected_state_reached' only when condition holds."""
    calls = {"n": 0}

    def pred() -> bool:
        calls["n"] += 1
        return calls["n"] >= 3

    res = WindowsExecutor.wait_until_stable(timeout_ms=500, poll_ms=10, expected_predicate=pred)
    assert res["stable"] is True
    assert res["reason"] == "expected_state_reached"
    assert res["polls"] == 3


def test_wait_until_stable_expected_state_timeout() -> None:
    """Implementation B: returns stable=False with reason='timeout' if expected state never appears."""
    res = WindowsExecutor.wait_until_stable(
        timeout_ms=120,
        poll_ms=20,
        expected_window="__NON_EXISTENT_WINDOW_XYZ__",
    )
    assert res["stable"] is False
    assert res["reason"] == "timeout"
    assert res["polls"] >= 1


def test_element_gone_between_plan_and_execute_aborts_without_sendinput() -> None:
    """If target UIA element disappears before execute(), abort step and never call _exec_win32."""
    ex = WindowsExecutor()
    cmd = StructuredCommand(action="click", target="Save button", x=100, y=100)
    with patch.object(ex, "_exec_win32") as mock_exec:
        outcome = ex.execute(
            cmd,
            mode="drive",
            expected_element_name="Save",
            expected_element_runtime_id="42.100.999",
            element_checker=lambda rid, name: False,
        )
    assert outcome.ok is False
    assert outcome.verified is False
    assert "[ABORTED]" in outcome.message
    mock_exec.assert_not_called()


def test_element_present_allows_execute() -> None:
    """If target UIA element is still present, execute() proceeds to _exec_win32."""
    ex = WindowsExecutor()
    cmd = StructuredCommand(action="click", target="Save button", x=100, y=100)
    with patch.object(ex, "_exec_win32", return_value="Clicked Save") as mock_exec:
        outcome = ex.execute(
            cmd,
            mode="drive",
            expected_element_name="Save",
            expected_element_runtime_id="42.100.999",
            element_checker=lambda rid, name: True,
        )
    assert outcome.ok is True
    assert outcome.verified is True
    mock_exec.assert_called_once()


def test_task_orchestrator_preempt_for_new_task(tmp_path: Path) -> None:
    """Verify preempt_for_new_task on the real TaskOrchestrator bumps version, records fence ts, cancels A, releases modifiers."""
    db = Database(tmp_path / "test_preempt.db")
    safety = SafetyGate(db)
    observer = ScreenObserver()
    planner = PlannerEngine()
    decider = DecisionEngine()
    executor = WindowsExecutor()
    orch = TaskOrchestrator(db, safety, observer, planner, decider, executor)

    # Simulate active Task A in flight
    task_a = db.create_task("Task A", mode="dry-run", priority=1, provider_id="ollama", model_name="moondream")
    tid_a = task_a["id"]
    ev_a = asyncio.Event()
    orch._cancel_tokens[tid_a] = ev_a
    orch.active_tasks.add(tid_a)
    orch.active_task_id = tid_a
    orch.queued_actions.append({"task_id": tid_a, "action": "click", "target": "stale"})
    v_before = orch.instruction_version
    ts_before = time.monotonic_ns()

    with patch.object(executor, "release_all_inputs_win32") as mock_rel:
        info = orch.preempt_for_new_task("task-b-id", reason="preempted_by_B")

    assert info["instruction_version"] == v_before + 1
    assert info["bump_ts_ns"] >= ts_before
    assert tid_a in info["cancelled_task_ids"]
    assert ev_a.is_set() is True
    assert v_before in orch.cancelled_versions
    assert orch.queued_actions == []
    assert orch.active_task_id == "task-b-id"
    assert db.get_task(tid_a)["status"] == "cancelled"  # type: ignore[index]
    mock_rel.assert_called_once()

    # Any new frame stamped after preemption has based_on_frame_id > bump_ts_ns
    new_frame_id = time.monotonic_ns()
    assert new_frame_id >= info["bump_ts_ns"]


def test_wait_until_stable_aborts_on_guardian_pending() -> None:
    """Guardian card appearing during wait_until_stable aborts immediately instead of waiting 2s."""
    t0 = time.perf_counter()
    res = WindowsExecutor.wait_until_stable(
        timeout_ms=2000,
        poll_ms=20,
        expected_window="__NEVER_MATCHES__",
        abort_checker=lambda: "guardian_pending",
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res["stable"] is False
    assert res["reason"] == "guardian_pending"
    assert res["polls"] == 1
    assert elapsed_ms < 250.0


def test_wait_until_stable_aborts_on_human_takeover() -> None:
    """Mouse movement > 45px during wait_until_stable fires user_takeover immediately (< 500 ms)."""
    with patch.object(WindowsExecutor, "get_cursor_pos", side_effect=[(200, 200), (200, 200)]):
        t0 = time.perf_counter()
        res = WindowsExecutor.wait_until_stable(
            timeout_ms=2000,
            poll_ms=20,
            expected_window="__NEVER_MATCHES__",
            takeover_baseline=(100, 100),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res["stable"] is False
    assert res["reason"] == "user_takeover"
    assert elapsed_ms < 500.0


def test_press_key_expected_window_mismatch_aborts() -> None:
    """press_key / hotkey with expected_window aborts before SendInput if foreground window differs."""
    ex = WindowsExecutor()
    cmd = StructuredCommand(action="hotkey", keys=["ctrl", "s"])
    with patch.object(WindowsExecutor, "get_active_window_title", return_value="Settings"), \
         patch.object(ex, "_exec_win32") as mock_exec:
        outcome = ex.execute(cmd, mode="drive", expected_window="Notepad")
    assert outcome.ok is False
    assert "[ABORTED]" in outcome.message
    mock_exec.assert_not_called()

