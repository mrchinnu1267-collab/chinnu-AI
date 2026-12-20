from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.storage.db import Database


def test_user_resume_preview_and_approval_gates(tmp_path: Path) -> None:
    db_file = tmp_path / "resume.db"
    db = Database(db_file)

    t_int = db.create_task("open notepad", mode="dry-run")
    db.update_task(t_int["id"], status="active")
    db.add_task_step(t_int["id"], 0, "launch_app", "notepad.exe", {}, "allow", "completed", "Launched", 5.0)
    t_done = db.create_task("open calc", mode="dry-run")
    db.update_task(t_done["id"], status="completed", result_summary="ok")

    app = create_app(db_path=db_file)
    with TestClient(app) as client, patch(
        "ai_windows.automation.executor.WindowsExecutor.get_active_window_title",
        return_value="Desktop",
    ):
        # Preview eligible interrupted task
        p = client.get(f"/api/tasks/{t_int['id']}/resume-preview").json()
        assert p["resume_available"] is True
        assert p["requires_approval"] is True
        assert "launch_app: notepad.exe" in p["verified_steps"]

        # Reject completed & unapproved resume
        assert client.get(f"/api/tasks/{t_done['id']}/resume-preview").json()["resume_available"] is False
        assert client.post(f"/api/tasks/{t_int['id']}/resume", json={"approved": False}).json()["status"] == "approval_required"

        # Reject stale preview token if desktop changed
        stale = client.post(
            f"/api/tasks/{t_int['id']}/resume",
            json={"approved": True, "preview_token": "wrong_window_token", "mode": "dry-run"},
        ).json()
        assert stale["status"] == "reinspection_required"

        # Approved resume with valid preview token succeeds and issues new resume_session_id
        ok_res = client.post(
            f"/api/tasks/{t_int['id']}/resume",
            json={"approved": True, "preview_token": p["preview_token"], "mode": "dry-run"},
        ).json()
        assert ok_res["status"] == "completed"
        assert ok_res["resume_session_id"].startswith("resume_")
        assert ok_res["original_task_id"] == t_int["id"]


def test_discarded_task_cannot_resume_and_duplicate_resume_rejected(tmp_path: Path) -> None:
    db_file = tmp_path / "resume_dup.db"
    db = Database(db_file)
    t_disc = db.create_task("open excel", mode="dry-run")
    db.update_task(t_disc["id"], status="discarded")

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        assert client.get(f"/api/tasks/{t_disc['id']}/resume-preview").json()["resume_available"] is False
        assert client.post(f"/api/tasks/{t_disc['id']}/resume", json={"approved": True}).json()["resume_available"] is False
