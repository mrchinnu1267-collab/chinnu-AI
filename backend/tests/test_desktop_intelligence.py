from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ai_windows.api.app import create_app
from ai_windows.desktop_intelligence import DesktopIntelligenceService


def test_desktop_intelligence_discovery_aliases_and_refresh() -> None:
    svc = DesktopIntelligenceService(cache_ttl_s=60.0)
    apps = svc.discover_installed_apps()
    names = {a["name"].lower() for a in apps}
    assert "notepad" in names
    assert "calculator" in names

    # Alias resolution & unavailable app
    calc = svc.resolve_app("calc")
    assert calc["normalized_query"] == "calculator"
    assert calc["installed"] is True

    vs = svc.resolve_app("vs code")
    assert vs["normalized_query"] == "visual studio code"

    missing = svc.resolve_app("__nonexistent_app_xyz__")
    assert missing["installed"] is False
    assert missing["running"] is False

    # Refresh cache works
    refreshed = svc.discover_installed_apps(force_refresh=True)
    assert len(refreshed) >= len(apps)


def test_desktop_intelligence_running_windows_and_endpoints(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "intel.db")
    with TestClient(app) as client:
        r_apps = client.get("/api/desktop/apps")
        assert r_apps.status_code == 200 and len(r_apps.json()) >= 2

        r_run = client.get("/api/desktop/apps/running")
        assert r_run.status_code == 200 and len(r_run.json()) >= 1
        # Processes without visible windows still represented cleanly
        assert any(not p["has_visible_window"] for p in r_run.json())

        r_wins = client.get("/api/desktop/windows")
        assert r_wins.status_code == 200

        r_search = client.get("/api/desktop/apps/search", params={"q": "calculator"})
        assert r_search.status_code == 200 and r_search.json()["installed"] is True
