from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.storage.db import Database


def test_persistent_task_recovery_across_restarts(tmp_path: Path) -> None:
    db_file = tmp_path / "recovery.db"
    db = Database(db_file)

    t_run = db.create_task("Open Chrome", mode="drive")
    db.update_task(t_run["id"], status="active")
    t_queue = db.create_task("Open Excel", mode="drive")  # stays 'pending'
    t_done = db.create_task("Open Calc", mode="drive")
    db.update_task(t_done["id"], status="completed", result_summary="Done")
    t_can = db.create_task("Open Edge", mode="drive")
    db.update_task(t_can["id"], status="cancelled", result_summary="Cancelled")

    # Simulate backend restart #1
    app1 = create_app(db_path=db_file)
    with TestClient(app1) as client:
        hist = client.get("/api/tasks/history").json()
        by_id = {t["id"]: t for t in hist}
        assert by_id[t_run["id"]]["status"] == "interrupted"
        assert by_id[t_queue["id"]]["status"] == "interrupted"
        assert by_id[t_done["id"]]["status"] == "completed"
        assert by_id[t_can["id"]]["status"] == "cancelled"

        # Discard interrupted task
        r_disc = client.post(f"/api/tasks/{t_run['id']}/discard")
        assert r_disc.status_code == 200 and r_disc.json()["status"] == "discarded"
        # Cannot discard completed or already discarded
        assert client.post(f"/api/tasks/{t_done['id']}/discard").json()["status"] == "already_completed"
        assert client.post(f"/api/tasks/{t_run['id']}/discard").json()["status"] == "already_discarded"

    # Simulate backend restart #2 -> no state corruption
    app2 = create_app(db_path=db_file)
    with TestClient(app2) as client2:
        hist2 = {t["id"]: t for t in client2.get("/api/tasks/history").json()}
        assert hist2[t_run["id"]]["status"] == "discarded"
        assert hist2[t_queue["id"]]["status"] == "interrupted"
        assert hist2[t_done["id"]]["status"] == "completed"
        assert hist2[t_can["id"]]["status"] == "cancelled"
