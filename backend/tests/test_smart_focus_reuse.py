from __future__ import annotations

from unittest.mock import MagicMock, patch

from ai_windows.automation.executor import WindowsExecutor


def test_smart_focus_reuse_existing_and_missing_and_ambiguous() -> None:
    svc = MagicMock()
    ex = WindowsExecutor(desktop_intelligence=svc)

    # 1. Not installed -> not_found
    svc.resolve_app.return_value = {"installed": False, "installed_matches": [], "window_matches": [], "normalized_query": "foo"}
    assert ex.open_or_focus_application("foo")["status"] == "not_found"

    # 2. Multiple matching windows -> ambiguous
    svc.resolve_app.return_value = {
        "installed": True,
        "installed_matches": [{"executable": "notepad.exe"}],
        "window_matches": [{"hwnd": 1, "title": "A - Notepad"}, {"hwnd": 2, "title": "B - Notepad"}],
        "normalized_query": "notepad",
    }
    res_amb = ex.open_or_focus_application("notepad")
    assert res_amb["status"] == "ambiguous" and len(res_amb["windows"]) == 2

    # 3. No window open, installed -> launches and verifies
    svc.resolve_app.return_value = {
        "installed": True,
        "installed_matches": [{"executable": "notepad.exe"}],
        "window_matches": [],
        "normalized_query": "notepad",
    }
    with patch("subprocess.Popen") as mock_pop, \
         patch.object(WindowsExecutor, "wait_until_stable", return_value={"stable": True, "window": "Untitled - Notepad"}):
        res_launch = ex.open_or_focus_application("notepad")
    assert res_launch["status"] == "launched" and res_launch["verified"] is True
    mock_pop.assert_called_once()

    # 4. Launch succeeds but window never appears -> verification_failed
    with patch("subprocess.Popen"), \
         patch.object(WindowsExecutor, "wait_until_stable", return_value={"stable": False, "window": "Desktop"}):
        res_vf = ex.open_or_focus_application("notepad")
    assert res_vf["status"] == "verification_failed" and res_vf["verified"] is False
