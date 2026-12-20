from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from ai_windows.planner.engine import PlannerEngine
from ai_windows.voice.subsystem import ChinnuWakeListener


def test_opensky_local_label_and_folder_commands() -> None:
    p = PlannerEngine()
    res_lbl = p.try_instant("label Hello")
    assert res_lbl is not None and res_lbl.used_instant is True
    assert res_lbl.commands[0].action == "guide_point"
    assert res_lbl.commands[0].target == "Hello"

    res_dl = p.try_instant("open downloads")
    assert res_dl is not None and res_dl.commands[0].action == "launch_app"
    assert res_dl.commands[0].target == str(Path.home() / "Downloads")


def test_opensky_show_numbers_and_click_number() -> None:
    p = PlannerEngine()
    fake_uia = {
        "ok": True,
        "data": [
            {"id": 1, "name": "File", "x": 40, "y": 20},
            {"id": 2, "name": "Save", "x": 120, "y": 60},
        ],
    }
    with patch("ai_windows.automation.executor._call_uia_engine", return_value=fake_uia):
        res_show = p.try_instant("show numbers")
    assert res_show is not None and len(p.numbered_targets) == 2

    res_click = p.try_instant("click two")
    assert res_click is not None
    assert res_click.commands[0].action == "click"
    assert res_click.commands[0].x == 120.0 and res_click.commands[0].y == 60.0
    assert res_click.commands[0].target == "Save"

    res_hide = p.try_instant("hide numbers")
    assert res_hide is not None and p.numbered_targets == {}


def test_opensky_voice_direct_show_numbers_and_label() -> None:
    ev: list[str] = []
    wl = ChinnuWakeListener(on_command=lambda c, _: ev.append(c), on_wake=lambda _: None, on_level=lambda _: None)
    wl._handle_utterance("Show numbers.")
    wl._handle_utterance("Click 2.")
    wl._handle_utterance("Label Hello.")
    assert ev == ["show numbers", "click 2", "label hello"]
