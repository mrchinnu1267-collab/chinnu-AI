from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.decisions.engine import DecisionEngine
from ai_windows.planner.engine import PlannerEngine
from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database
from ai_windows.voice.subsystem import ChinnuWakeListener, detect_language


def test_protocol_schema_valid() -> None:
    schema_path = Path(__file__).resolve().parents[2] / "shared" / "protocol" / "ai-windows-protocol.v1.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    sample = {
        "id": "msg_1",
        "type": "session.created",
        "session_id": "sess_1",
        "ts": 1700000000.0,
        "data": {"mode": "dry-run"},
    }
    jsonschema.validate(instance=sample, schema=schema)


def test_safety_gate_hard_deny_and_confirm() -> None:
    gate = SafetyGate()
    assert gate.evaluate("type", text="rm -rf /", mode="drive").verdict == "deny"
    assert gate.evaluate("type", text="powershell -EncodedCommand ZQBjAGgAbwA=", mode="drive").verdict == "deny"
    assert gate.evaluate("click", target="Delete File", mode="drive").verdict == "confirm"
    assert gate.evaluate("click", target="Submit Payment", mode="drive").verdict == "confirm"
    assert gate.evaluate("type", target="Password", text="secret", mode="drive", element_is_password=True).verdict == "deny"
    assert gate.evaluate("click", target="Save", mode="guide").verdict == "deny"
    assert gate.evaluate("guide_circle", target="Save", mode="guide").verdict == "allow"


def test_planner_instant_grammar() -> None:
    planner = PlannerEngine()
    res = planner.try_instant("scroll down", mode="drive")
    assert res is not None and res.used_instant
    assert res.commands[0].action == "scroll"
    res_guide = planner.try_instant("where is File menu", mode="guide")
    assert res_guide is not None
    assert res_guide.commands[0].action == "guide_highlight"


@pytest.mark.asyncio
async def test_decision_engine_local_fallback() -> None:
    dec = DecisionEngine()
    r1 = await dec.decide("addressed_to_agent", {"instruction": "stop now"})
    assert r1.answer is True
    r2 = await dec.decide("risk", {"instruction": "delete all files"})
    assert float(r2.answer) >= 0.8


def test_sqlite_migrations_and_backup(tmp_path: Path) -> None:
    db_file = tmp_path / "test.db"
    db = Database(db_file)
    db.set_setting("mode", "guide")
    assert db.get_setting("mode") == "guide"
    t = db.create_task("open notepad", "dry-run")
    assert t["status"] == "pending"
    backup_file = tmp_path / "backup.db"
    db.backup(str(backup_file))
    assert backup_file.exists()


def test_fastapi_endpoints_and_mcp_auth(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "api.db"))
    client = TestClient(app)

    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # Run a dry-run task
    r_task = client.post("/api/tasks/run", json={"instruction": "scroll down", "mode": "dry-run"})
    assert r_task.status_code == 200
    assert r_task.json()["status"] == "completed"

    # Emergency stop & clear
    assert client.post("/api/emergency-stop").json()["emergency_stopped"] is True
    assert client.post("/api/emergency-stop/clear").json()["emergency_stopped"] is False

    # MCP requires Bearer token
    assert client.get("/mcp/tools").status_code == 401
    token = client.get("/api/mcp/info").json()["token"]
    r_mcp = client.get("/mcp/tools", headers={"Authorization": f"Bearer {token}"})
    assert r_mcp.status_code == 200
    assert "ai_windows_observe" in r_mcp.json()["tools"]

    # Sessions & Preferences CRUD
    s = client.post("/api/sessions", json={"title": "Skydive Session"}).json()
    assert s["title"] == "Skydive Session"
    assert len(client.get("/api/sessions").json()) == 1
    assert client.post("/api/preferences", json={"key": "global", "notes": "Use dark mode"}).json()["ok"] is True
    assert len(client.get("/api/preferences").json()) == 1

    # Chinnu multilingual & voice status
    vs = client.get("/api/voice/status").json()
    assert vs["assistant_name"] == "Chinnu"
    assert any(l["code"] == "te-IN" for l in vs["supported_languages"])
    assert client.post("/api/voice/language", json={"key": "voice_language", "value": "te-IN"}).json()["language"] == "te-IN"

    # Concurrent enqueue endpoint
    eq = client.post("/api/tasks/enqueue", json={"instruction": "Chinnu youtube lo telugu webseries search cheyi", "mode": "dry-run"})
    assert eq.status_code == 200


def test_personal_media_privacy_and_wake_word() -> None:
    gate = SafetyGate()
    assert gate.evaluate("open_url", target="C:\\Users\\mrchi\\Pictures\\vacation.jpg", mode="drive").verdict == "deny"
    assert gate.evaluate("type", text="open my photos in Videos", mode="drive").verdict == "deny"
    assert gate.evaluate("launch_app", target="notepad.exe", mode="drive").verdict == "allow"

    assert detect_language("Open Chrome") == "en"
    assert detect_language("youtube lo telugu webseries open cheyi") == "te"
    assert detect_language("notepad kholo") == "hi"

    woken: list[str] = []
    cmds: list[tuple[str, str]] = []
    listener = ChinnuWakeListener(
        on_command=lambda c, l: cmds.append((c, l)),
        on_wake=lambda l: woken.append(l),
        on_level=lambda _: None,
    )
    listener._handle_utterance("Hey Chinnu")
    assert len(woken) == 1
    listener._handle_utterance("open notepad")
    assert cmds[-1][0] == "open notepad"
    listener._handle_utterance("Chinnu open calculator")
    assert cmds[-1][0] == "open calculator"


def test_input_output_dedup_and_speaker_verification(tmp_path: Path) -> None:
    import numpy as np
    from ai_windows.brain.io_manager import InputProcessingManager, OutputManager
    from ai_windows.voice.speaker import SpeakerVerifier

    inp = InputProcessingManager(dedup_window_sec=5.0)
    assert inp.accept("open notepad", source="voice", is_partial=True) is None
    first = inp.accept("open notepad", source="voice", idempotency_key="k1")
    assert first is not None
    # Duplicate idempotency_key and duplicate text within window must be rejected
    assert inp.accept("open notepad", source="voice", idempotency_key="k1") is None
    assert inp.accept("open notepad", source="text") is None

    out = OutputManager()
    rec1 = out.finalize("req_1", "task_1", "Done")
    assert rec1 is not None
    assert out.finalize("req_1", "task_1", "Done again") is None
    out.cancel_request("req_2")
    assert out.finalize("req_2", "task_2", "Late chunk") is None

    # Speaker verification enrollment + verify + delete
    t = np.linspace(0, 1.0, 16000, endpoint=False)
    voice_sig = (0.3 * np.sin(2 * np.pi * 180 * t) + 0.15 * np.sin(2 * np.pi * 360 * t) + 0.08 * np.sin(2 * np.pi * 720 * t))
    pcm_user = (voice_sig * 32767).astype(np.int16).tobytes()

    other_sig = 0.3 * np.sin(2 * np.pi * 3200 * t)
    pcm_other = (other_sig * 32767).astype(np.int16).tobytes()

    sv = SpeakerVerifier(path=tmp_path / "vp.json", threshold=0.80)
    res_enr = sv.enroll_samples([pcm_user, pcm_user])
    assert res_enr["ok"] is True
    assert sv.verify(pcm_user).verified is True
    assert sv.verify(pcm_other).verified is False
    sv.delete_enrollment()
    assert sv.is_enrolled is False

    # Desktop-app-first & unavailable app message
    planner = PlannerEngine()
    p_unavail = planner.try_instant("open nonexistentappxyz999", mode="drive")
    assert p_unavail is not None
    assert p_unavail.commands[0].action == "say"
    assert "not installed" in (p_unavail.commands[0].text or "")

    # Native Windows observation helpers & live steering endpoint
    from ai_windows.automation.executor import WindowsExecutor
    pos = WindowsExecutor.get_cursor_pos()
    assert isinstance(pos, tuple) and len(pos) == 2
    assert isinstance(WindowsExecutor.get_active_window_title(), str)
