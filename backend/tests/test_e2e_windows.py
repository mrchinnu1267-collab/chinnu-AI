from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from ai_windows.api.app import create_app


def test_e2e_workflows_safe_suite(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "e2e.db"))
    client = TestClient(app)

    # 1. Dry-run open Notepad
    r1 = client.post("/api/tasks/run", json={"instruction": "Open Notepad", "mode": "dry-run"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "completed"
    assert "[DRY-RUN]" in r1.json()["result_summary"]

    # 2. Dry-run open URL (reversible browser nav)
    r2 = client.post("/api/tasks/run", json={"instruction": "navigate to https://example.com", "mode": "dry-run"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "completed"

    # 3. Guide mode never executes computer actions
    r3 = client.post("/api/tasks/run", json={"instruction": "Where is File menu", "mode": "guide"})
    assert r3.status_code == 200
    assert r3.json()["status"] == "completed"

    # 4. Offline / No-Cloud mode blocks cloud providers
    client.post("/api/settings", json={"key": "no_cloud", "value": "true"})
    r4 = client.post("/api/providers/openai/test")
    assert r4.status_code == 200
    assert r4.json()["ok"] is False
    assert "No-Cloud" in r4.json()["message"]

    # 5. Emergency stop blocks execution immediately
    client.post("/api/emergency-stop")
    r5 = client.post("/api/tasks/run", json={"instruction": "Scroll down", "mode": "dry-run"})
    assert r5.status_code == 200
    assert r5.json()["status"] == "cancelled"

    # 6. Clear emergency stop & verify telemetry
    client.post("/api/emergency-stop/clear")
    tel = client.get("/api/telemetry").json()
    assert tel["tasks_total"] >= 4
