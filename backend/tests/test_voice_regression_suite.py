from __future__ import annotations

import time
from ai_windows.voice.subsystem import ChinnuWakeListener


def _make_wl(events: list) -> ChinnuWakeListener:
    wl = ChinnuWakeListener(
        on_command=lambda cmd, lang: events.append(("cmd", cmd, lang)),
        on_wake=lambda lang: events.append(("wake", lang)),
        on_level=lambda lvl: None,
    )
    wl.on_confirm_reply = lambda sid, approved, lang: events.append(("confirm", sid, approved, lang))
    return wl


def test_chatgpt_voice_regression_suite() -> None:
    # 1. Direct command without wake word
    ev: list = []
    wl = _make_wl(ev)
    wl._handle_utterance("Open YouTube.")
    assert ev == [("cmd", "open youtube", "en")]

    # 2. Wake word + command -> single execution
    ev.clear()
    wl = _make_wl(ev)
    wl._handle_utterance("Chinnu, open YouTube")
    assert ev == [("cmd", "open youtube", "en")]

    # 3. Negated command -> no execution + structured reason
    ev.clear()
    wl = _make_wl(ev)
    wl._handle_utterance("Don't open YouTube")
    assert ev == []
    assert wl.last_reject_reason == "negation"

    # 4. Hypothetical / future / question -> no execution + structured reason
    ev.clear()
    wl._handle_utterance("I might open YouTube later")
    assert wl.last_reject_reason == "hypothetical"
    wl._handle_utterance("Should I open YouTube?")
    assert wl.last_reject_reason == "question"
    wl._handle_utterance("I opened YouTube yesterday")
    assert wl.last_reject_reason == "hypothetical"
    assert ev == []

    # 5. Incomplete fragment -> no execution
    ev.clear()
    wl._handle_utterance("Open...")
    assert ev == []

    # 6. Background conversation containing verb mid-sentence -> no execution
    ev.clear()
    wl._handle_utterance("my friend told me to open Notepad earlier")
    assert ev == []

    # 7. Self-correction -> latest correction wins
    ev.clear()
    wl = _make_wl(ev)
    wl._handle_utterance("Open calculator, actually open Notepad")
    assert ev == [("cmd", "open notepad", "en")]

    # 8. Duplicate rapid utterance within 3.5s -> deduplicated to 1 execution
    ev.clear()
    wl = _make_wl(ev)
    wl._handle_utterance("Open calculator")
    wl._handle_utterance("Open calculator")
    assert len(ev) == 1

    # 9. Telugu-English mixed wake command
    ev.clear()
    wl = _make_wl(ev)
    wl._handle_utterance("Hey Chinnu, notepad open cheyi")
    assert ev == [("cmd", "notepad open cheyi", "te")]

    # 10. Confirmation expiry -> yes after deadline must NOT confirm
    ev.clear()
    wl = _make_wl(ev)
    wl.set_pending_confirmation("step_exp", "Open YouTube?", timeout_s=0.05)
    time.sleep(0.1)
    wl._handle_utterance("yes")
    assert ev == []
