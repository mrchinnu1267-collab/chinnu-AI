from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.storage.db import Database


def test_live_task_progress_completed_and_interrupted(tmp_path: Path) -> None:
    db_file = tmp_path / "progress.db"
    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        r_run = client.post("/api/tasks/run", json={"instruction": "open notepad", "mode": "dry-run"})
        assert r_run.status_code == 200
        tid = r_run.json()["id"]

        st = client.get(f"/api/tasks/{tid}/status").json()
        assert st["status"] == "completed"
        assert st["progress_percent"] == 100
        assert st["current_step"] >= 1
        assert st["total_steps"] >= 1
        assert isinstance(st["completed_steps"], list)
        assert "verification_status" in st
        assert "last_updated" in st

    # Interrupted task must never display 100%
    db = Database(db_file)
    t_int = db.create_task("Long task", mode="drive")
    db.update_task(t_int["id"], status="active")
    db.add_task_step(t_int["id"], 0, "launch_app", "notepad.exe", {}, "allow", "completed", "ok", 5.0)
    app2 = create_app(db_path=db_file)
    with TestClient(app2) as client2:
        st_int = client2.get(f"/api/tasks/{t_int['id']}/status").json()
        assert st_int["status"] == "interrupted"
        assert st_int["progress_percent"] < 100
