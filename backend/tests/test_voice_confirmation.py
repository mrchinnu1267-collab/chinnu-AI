from __future__ import annotations

import time
from ai_windows.voice.subsystem import ChinnuWakeListener


def _make_listener(events: list) -> ChinnuWakeListener:
    wl = ChinnuWakeListener(
        on_command=lambda cmd, lang: events.append(("cmd", cmd, lang)),
        on_wake=lambda lang: events.append(("wake", lang)),
        on_level=lambda lvl: None,
    )
    wl.on_confirm_reply = lambda sid, approved, lang: events.append(("confirm", sid, approved, lang))
    return wl


def test_v8_confirm_approve_without_wake_word() -> None:
    events: list = []
    wl = _make_listener(events)
    wl.set_pending_confirmation("step_1", "Open YouTube?", timeout_s=20.0)
    wl._handle_utterance("yes please")
    assert events == [("confirm", "step_1", True, "en")]
    assert wl.pending_confirmation is None


def test_v9_confirm_deny_multilingual() -> None:
    events: list = []
    wl = _make_listener(events)
    wl.set_pending_confirmation("step_2", "Open YouTube?", timeout_s=20.0)
    wl._handle_utterance("vaddu")  # Telugu 'no'
    assert events == [("confirm", "step_2", False, "te")]
    assert wl.pending_confirmation is None


def test_v10_confirm_timeout_auto_denies() -> None:
    events: list = []
    wl = _make_listener(events)
    wl.set_pending_confirmation("step_3", "Open YouTube?", timeout_s=0.15, on_timeout=lambda sid: events.append(("timeout", sid)))
    time.sleep(0.30)
    assert events == [("timeout", "step_3")]
    assert wl.pending_confirmation is None


def test_v11_confirm_ambiguous_reasks_once_then_denies() -> None:
    events: list = []
    wl = _make_listener(events)
    wl.set_pending_confirmation("step_4", "Open YouTube?", timeout_s=20.0)
    wl._handle_utterance("maybe later")
    wl._handle_utterance("not sure")
    assert events == [
        ("confirm", "REASK:step_4", False, "en"),
        ("confirm", "step_4", False, "en"),
    ]
    assert wl.pending_confirmation is None


def test_v12_wake_word_interrupts_pending_confirmation() -> None:
    events: list = []
    wl = _make_listener(events)
    wl.set_pending_confirmation("step_5", "Open YouTube?", timeout_s=20.0)
    wl._handle_utterance("Hey Chinnu, open notepad")
    assert events == [
        ("confirm", "step_5", False, "en"),
        ("cmd", "open notepad", "en"),
    ]
    assert wl.pending_confirmation is None
