from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.automation.executor import WindowsExecutor
from ai_windows.planner.engine import StructuredCommand
from ai_windows.safety.gate import SafetyGate
from ai_windows.voice.speaker import SpeakerVerifier


def test_scenario_1_partial_utterance_and_single_output(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "s1.db"))
    client = TestClient(app)
    r_part = client.post("/api/tasks/run", json={"instruction": "open note", "mode": "dry-run", "is_partial": True})
    assert r_part.json()["status"] == "deduplicated"
    r_final = client.post("/api/tasks/run", json={"instruction": "open notepad", "mode": "dry-run", "idempotency_key": "utt_1"})
    assert r_final.json()["status"] == "completed"
    r_dup = client.post("/api/tasks/run", json={"instruction": "open notepad", "mode": "dry-run", "idempotency_key": "utt_1"})
    assert r_dup.json()["status"] == "deduplicated"
    assert len(client.get("/api/tasks").json()) == 1


def test_scenario_2_mid_task_steering_preserves_ledger(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "s2.db"))
    client = TestClient(app)
    t1 = client.post("/api/tasks/run", json={"instruction": "scroll down", "mode": "dry-run"}).json()
    assert t1["status"] == "completed"
    t2 = client.post("/api/tasks/steer", json={"instruction": "scroll up", "mode": "dry-run"}).json()
    assert t2["status"] == "completed"
    tasks = client.get("/api/tasks").json()
    assert len(tasks) == 2


@pytest.mark.asyncio
async def test_scenario_3_human_takeover_pauses_agent(tmp_path: Path) -> None:
    from ai_windows.decisions.engine import DecisionEngine
    from ai_windows.planner.engine import PlanResult, PlannerEngine
    from ai_windows.storage.db import Database
    from ai_windows.tasks.manager import TaskOrchestrator
    from ai_windows.vision.observer import ScreenObserver

    db = Database(tmp_path / "s3.db")
    safety = SafetyGate()
    observer = ScreenObserver()
    planner = PlannerEngine()
    decider = DecisionEngine()
    executor = WindowsExecutor()
    orch = TaskOrchestrator(db, safety, observer, planner, decider, executor)

    # Multi-step plan: step 1 moves cursor to (100,100), step 2 would click (500,500)
    plan = PlanResult(
        summary="Two-step move and click",
        commands=[
            StructuredCommand(action="move", x=100, y=100),
            StructuredCommand(action="click", x=500, y=500),
        ],
    )
    cursor_seq = iter([(100, 100), (450, 450)])  # Human moved mouse > 45px before step 2
    with patch.object(planner, "plan", return_value=plan), \
         patch.object(executor, "execute", wraps=lambda cmd, mode: type("O", (), {"ok": True, "message": "ok", "latency_ms": 1.0, "verified": True})()), \
         patch.object(executor, "get_cursor_pos", side_effect=lambda: next(cursor_seq, (450, 450))):
        task = await orch.run_instruction("move and click", mode="drive")
    assert task["status"] == "paused"
    assert "User took control" in task["result_summary"]


def test_scenario_4_multidisplay_norm1000_mapping() -> None:
    cmd = StructuredCommand(action="click", x=500, y=500, coord_space="norm1000")
    px, py = WindowsExecutor._resolve_coords(cmd)
    assert px > 0 and py > 0


def test_scenario_5_provider_drop_fallback_no_stale_replay(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "s5.db"))
    client = TestClient(app)
    # Default ollama is offline; instruction not in instant grammar must fall back cleanly without 500
    r = client.post("/api/tasks/run", json={"instruction": "summarize my screen", "mode": "dry-run", "idempotency_key": "net_1"})
    assert r.status_code == 200
    assert r.json()["status"] == "completed"
    # Reconnect replay with same idempotency_key must not re-execute
    r2 = client.post("/api/tasks/run", json={"instruction": "summarize my screen", "mode": "dry-run", "idempotency_key": "net_1"})
    assert r2.json()["status"] == "deduplicated"


def test_scenario_6_emergency_stop_blocks_until_cleared(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "s6.db"))
    client = TestClient(app)
    assert client.post("/api/emergency-stop").json()["emergency_stopped"] is True
    r = client.post("/api/tasks/run", json={"instruction": "scroll down", "mode": "dry-run"})
    assert r.json()["status"] == "cancelled"
    assert client.post("/api/emergency-stop/clear").json()["emergency_stopped"] is False
    r2 = client.post("/api/tasks/run", json={"instruction": "scroll up", "mode": "dry-run"})
    assert r2.json()["status"] == "completed"


def test_scenario_7_guide_readonly_and_uac_smartscreen_stop() -> None:
    gate = SafetyGate()
    assert gate.evaluate("click", target="OK", mode="guide").verdict == "deny"
    assert gate.evaluate("click", target="Yes", active_window="User Account Control", mode="drive").rule == "uac_smartscreen_stop"
    assert gate.evaluate("click", target="Run anyway", active_window="Windows Defender SmartScreen", mode="drive").rule == "uac_smartscreen_stop"


def test_scenario_8_speaker_verification_and_media_privacy(tmp_path: Path) -> None:
    t = np.linspace(0, 1.0, 16000, endpoint=False)
    user_pcm = ((0.3 * np.sin(2 * np.pi * 180 * t) + 0.15 * np.sin(2 * np.pi * 360 * t)) * 32767).astype(np.int16).tobytes()
    other_pcm = ((0.3 * np.sin(2 * np.pi * 3200 * t)) * 32767).astype(np.int16).tobytes()
    sv = SpeakerVerifier(path=tmp_path / "sv.json", threshold=0.72)
    assert sv.enroll_samples([user_pcm, user_pcm])["ok"] is True
    assert sv.verify(user_pcm).verified is True
    assert sv.verify(other_pcm).verified is False
    gate = SafetyGate()
    assert gate.evaluate("open_url", target="C:\\Users\\mrchi\\Pictures\\img.png", mode="drive").rule == "personal_media_privacy"
