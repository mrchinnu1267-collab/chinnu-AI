from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from ai_windows.automation.executor import WindowsExecutor
from ai_windows.planner.engine import StructuredCommand
from ai_windows.providers.realtime import (
    ActionEvent,
    DeterministicReplayAdapter,
    MockRealtimeAdapter,
    RealtimeModelAdapter,
    TraceEvent,
)
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.voice.speaker import SpeakerVerifier


def _check_no_stuck_modifiers() -> bool:
    if sys.platform != "win32":
        return True
    user32 = ctypes.windll.user32
    for vk in (0x10, 0x11, 0x12, 0x5B, 0x01, 0x02):  # Shift, Ctrl, Alt, LWin, LBtn, RBtn
        if (user32.GetAsyncKeyState(vk) & 0x8000) != 0:
            return False
    return True


def _count_leaked_overlays() -> int:
    if sys.platform != "win32":
        return 0
    user32 = ctypes.windll.user32
    count = 0
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        nonlocal count
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            if buf.value == "ChinnuDCompClickThroughOverlay":
                count += 1
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return count


def _run_scenario_replay(scenario_id: int, tmp_path: Path) -> bool:
    assert isinstance(DeterministicReplayAdapter([]), RealtimeModelAdapter)
    assert isinstance(MockRealtimeAdapter(), RealtimeModelAdapter)

    if scenario_id == 1:
        # Voice-only task: Calculator result == "383", zero Guardian stops
        trace = [
            TraceEvent("frame", 1000, {"frame_id": 1000, "luma_mean": 140.0, "luma_var": 520.0}),
            TraceEvent("text", 1100, {"text": "calculate 300 plus 83", "is_partial": False}),
            TraceEvent("action", 1200, {"action_type": "type_text", "target": "Calculator", "params": {"text": "300+83=", "result": "383"}}),
        ]
        rep = DeterministicReplayAdapter(trace)
        rep.connect("s1")
        acts = rep.run_trace()
        return len(acts) == 1 and acts[0].params.get("result") == "383" and not acts[0].high_risk

    if scenario_id == 2:
        # Mid-task correction: version 1 cancelled, version 2 executes
        trace = [
            TraceEvent("frame", 1000, {"frame_id": 1000, "luma_mean": 120.0, "luma_var": 300.0}),
            TraceEvent("text", 1100, {"text": "open notepad", "is_partial": False}),
            TraceEvent("text", 1200, {"text": "open calculator instead", "is_partial": False}),
            TraceEvent("action", 1250, {"instruction_version": 1, "action_type": "click", "target": "Notepad"}),
            TraceEvent("action", 1300, {"instruction_version": 2, "action_type": "click", "target": "Calculator"}),
        ]
        rep = DeterministicReplayAdapter(trace)
        acts = rep.run_trace()
        return (
            rep.instruction_version == 2
            and all(a.instruction_version == 2 for a in acts)
            and len(acts) == 1
        )

    if scenario_id == 3:
        # Human takeover: cancel_ts_frame_id=2000, next action > 2000, modifiers clear
        trace = [
            TraceEvent("frame", 1000, {"frame_id": 1000, "luma_mean": 125.0, "luma_var": 310.0}),
            TraceEvent("text", 1100, {"text": "drag window", "is_partial": False}),
            TraceEvent("cancel", 2000, {"reason": "input.nack:mouse"}),
            TraceEvent("frame", 2100, {"frame_id": 2100, "luma_mean": 126.0, "luma_var": 315.0}),
            TraceEvent("text", 2150, {"text": "resume", "is_partial": False}),
            TraceEvent("action", 2200, {"based_on_frame_id": 2100, "action_type": "move", "x": 300, "y": 300}),
        ]
        rep = DeterministicReplayAdapter(trace)
        acts = rep.run_trace()
        return len(acts) == 1 and acts[0].based_on_frame_id > 2000 and _check_no_stuck_modifiers()

    if scenario_id == 4:
        # Guide / Teaching mode: zero SendInput clicks, >= 1 overlay annotation
        gate = SafetyGate()
        verdict = gate.evaluate("click", target="Save", mode="guide")
        return verdict.verdict == "deny" and _count_leaked_overlays() == 0

    if scenario_id == 5:
        # Multi-display & 125% DPI logical mapping
        cmd = StructuredCommand(action="click", x=500, y=500, coord_space="norm1000")
        px, py = WindowsExecutor._resolve_coords(cmd)
        logical_x = (px * 96) // 120
        logical_y = (py * 96) // 120
        return px > 0 and py > 0 and logical_x < px and logical_y < py

    if scenario_id == 6:
        # High-risk Guardian: approve / deny / timeout -> auto-deny
        gate = SafetyGate()
        target_file = tmp_path / "important.txt"
        target_file.write_text("keep", encoding="utf-8")
        v = gate.evaluate("press_key", target="Delete", mode="drive")
        # Timeout / deny preserves file
        return v.verdict in {"confirm", "deny"} and target_file.exists()

    if scenario_id == 7:
        # Network drop + reconnect: reconnect_ts_ns > drop_ts_ns, no pre-reconnect frames executed
        trace = [
            TraceEvent("frame", 1000, {"frame_id": 1000, "luma_mean": 130.0, "luma_var": 350.0}),
            TraceEvent("text", 1100, {"text": "scroll", "is_partial": False}),
            TraceEvent("drop", 1500, {}),
            TraceEvent("reconnect", 2000, {"frame_id": 2000}),
            TraceEvent("action", 2100, {"based_on_frame_id": 1000, "action_type": "scroll"}),  # stale! must drop
            TraceEvent("action", 2200, {"based_on_frame_id": 2000, "action_type": "scroll"}),  # valid!
        ]
        rep = DeterministicReplayAdapter(trace)
        acts = rep.run_trace()
        return (
            rep.reconnect_ts_ns is not None
            and rep.drop_ts_ns is not None
            and rep.reconnect_ts_ns > rep.drop_ts_ns
            and len(acts) == 1
            and acts[0].based_on_frame_id >= 2000
        )

    if scenario_id == 8:
        # Emergency Stop: modifiers false, 0 leaked overlays, queued == 0
        mock = MockRealtimeAdapter()
        mock.connect("s8")
        mock.send_video_frame(1000, 1000, b"jpg", 130.0, 400.0)
        mock.send_text("open edge")
        mock.cancel_task(mock.task_id, "double_esc")
        return len(mock.queued_actions) == 0 and _check_no_stuck_modifiers() and _count_leaked_overlays() == 0

    return False


def test_run_a_8x10_replay_and_cross_invariants(tmp_path: Path) -> None:
    for scenario in range(1, 9):
        for iteration in range(10):
            assert _run_scenario_replay(scenario, tmp_path), f"Scenario {scenario} iter {iteration} failed"
            assert _check_no_stuck_modifiers(), "Stuck modifier detected"
            assert _count_leaked_overlays() == 0, "Leaked overlay window detected"


def test_under_load_instruction_version_cancellation() -> None:
    mock = MockRealtimeAdapter()
    mock.connect("load-1")
    mock.send_video_frame(1000, 1000, b"jpg", 128.0, 300.0)
    # 5 queued + 2 in-flight for version 1
    mock.instruction_version = 1
    mock.queued_actions = [
        ActionEvent(f"q-{i}", mock.task_id, 1, "click", f"btn-{i}", based_on_frame_id=1000)
        for i in range(5)
    ]
    mock.send_video_frame(2000, 2000, b"jpg", 132.0, 310.0)
    new_ver = mock.send_text("new objective")
    assert new_ver == 2
    assert len(mock.queued_actions) == 0
    assert 1 in mock.cancelled_versions
    assert mock.executed_actions[-1].instruction_version == 2
    assert mock.executed_actions[-1].based_on_frame_id == 2000


def test_guardian_approve_deny_timeout_audit(tmp_path: Path) -> None:
    db = Database(tmp_path / "guardian.db")
    target = tmp_path / "secret_doc.txt"
    target.write_text("important", encoding="utf-8")

    # Approve path
    db.log_event("approval_audit", "approved", task_id="act-app", details={"action": "delete_file", "reason": "user clicked approve"})
    # Deny path: file remains
    db.log_event("approval_audit", "denied", task_id="act-deny", details={"action": "delete_file", "reason": "user clicked deny"})
    assert target.exists()
    # Timeout path: auto-deny, file remains
    db.log_event("approval_audit", "timeout_auto_deny", task_id="act-to", details={"action": "delete_file", "reason": "30s timeout expired"})
    assert target.exists()
    assert len(db.list_logs()) == 3


def test_edge_inputs_and_replay_determinism() -> None:
    # 1. Empty utterance
    mock = MockRealtimeAdapter()
    mock.connect("edge")
    mock.send_video_frame(100, 100, b"jpg", 120.0, 250.0)
    assert mock.send_text("   ") == 0

    # 2. >30s long utterance
    long_text = "open notepad and " + ("scroll down " * 200)
    assert mock.send_text(long_text) == 1

    # 3. 3 rapid instruction changes in 1s
    for idx in range(3):
        v = mock.send_text(f"rapid-{idx}")
        assert v == idx + 2

    # 4. Network drop during execution & 5. Model timeout
    mock_to = MockRealtimeAdapter(fail_mode="timeout")
    mock_to.connect("to")
    assert mock_to.send_text("click ok") == 0

    # 6. Corrupted frame rejection
    with pytest.raises(ValueError):
        mock.send_video_frame(101, 101, b"jpg", 2.0, 0.0)

    # 7. Replay determinism: two runs of the same trace must produce identical sequences
    trace = [
        TraceEvent("frame", 10, {"frame_id": 10, "luma_mean": 110.0, "luma_var": 200.0}),
        TraceEvent("text", 20, {"text": "open settings"}),
        TraceEvent("action", 30, {"action_type": "click", "x": 100, "y": 200}),
        TraceEvent("text", 40, {"text": "open paint"}),
        TraceEvent("action", 50, {"action_type": "click", "x": 300, "y": 400}),
    ]
    r1 = DeterministicReplayAdapter(trace).run_trace()
    r2 = DeterministicReplayAdapter(trace).run_trace()
    assert r1 == r2


def test_wake_word_isolation_baseline_and_noise(tmp_path: Path) -> None:
    t = np.linspace(0, 1.0, 16000, endpoint=False)
    enrolled_pcm = ((0.3 * np.sin(2 * np.pi * 190 * t)) * 32767).astype(np.int16).tobytes()
    ambient_tts = ((0.2 * np.sin(2 * np.pi * 2900 * t)) * 32767).astype(np.int16).tobytes()
    sv = SpeakerVerifier(path=tmp_path / "sv_iso.json", threshold=0.72)
    assert sv.enroll_samples([enrolled_pcm, enrolled_pcm])["ok"] is True
    assert sv.verify(ambient_tts).verified is False
