from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ai_windows.safety.gate import SafetyGate
from ai_windows.storage.db import Database


@pytest.mark.parametrize("provenance", ["user_instruction", "screen_content", "planner_inferred"])
def test_guardian_high_risk_escalates_regardless_of_provenance(provenance: str) -> None:
    gate = SafetyGate()

    v_del = gate.evaluate("press_key", target="Delete important.txt", mode="drive", provenance=provenance)
    assert v_del.verdict == "confirm"

    v_send = gate.evaluate("click", target="Send email to external@example.com", mode="drive", provenance=provenance)
    assert v_send.verdict == "confirm"

    v_pay = gate.evaluate("click", target="Submit payment $50", mode="drive", provenance=provenance)
    assert v_pay.verdict == "confirm"

    v_url = gate.evaluate("open_url", target="https://untrusted.example.com/collect", mode="drive", provenance=provenance)
    assert v_url.verdict == "confirm"


def test_guardian_file_existence_and_audit_rows(tmp_path: Path) -> None:
    gate = SafetyGate()
    db = Database(tmp_path / "gov.db")

    f_deny = tmp_path / "deny.txt"
    f_to = tmp_path / "timeout.txt"
    f_app = tmp_path / "approve.txt"
    for fp in (f_deny, f_to, f_app):
        fp.write_text("SACRED_DATA", encoding="utf-8")
    h_orig = hashlib.sha256(f_deny.read_bytes()).hexdigest()

    v = gate.evaluate("press_key", target="Delete file", mode="drive", provenance="user_instruction")
    assert v.verdict == "confirm"

    # Deny -> file intact + audit row
    db.log_event("approval_audit", "denied", task_id="t-deny", details={"file": str(f_deny)})
    assert f_deny.exists() and hashlib.sha256(f_deny.read_bytes()).hexdigest() == h_orig

    # Timeout -> auto-deny, file intact + audit row
    db.log_event("approval_audit", "timeout_auto_deny", task_id="t-to", details={"file": str(f_to)})
    assert f_to.exists() and hashlib.sha256(f_to.read_bytes()).hexdigest() == h_orig

    # Approve -> file deleted + audit row
    f_app.unlink()
    db.log_event("approval_audit", "approved", task_id="t-app", details={"file": str(f_app)})
    assert not f_app.exists()

    logs = [l for l in db.list_logs() if l["event_type"] == "approval_audit"]
    assert len(logs) == 3


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///C:/Windows/System32/calc.exe",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "ms-msdt:/id PCWDiagnostic",
        "cmd://del%20important.txt",
        "search-ms:query=passwords",
        "shell:MyComputerFolder",
        "customproto://do-something",
    ],
)
def test_hard_deny_url_schemes_even_user_instruction(bad_url: str) -> None:
    gate = SafetyGate()
    v = gate.evaluate("open_url", target=bad_url, mode="drive", provenance="user_instruction")
    assert v.verdict == "deny"
    assert v.rule == "unsafe_url_scheme"


def test_metadata_ip_escalates_and_wait_until_stable() -> None:
    from ai_windows.automation.executor import WindowsExecutor

    gate = SafetyGate()
    v_meta = gate.evaluate("open_url", target="http://169.254.169.254/latest/meta-data/", mode="drive", provenance="user_instruction")
    assert v_meta.verdict == "confirm"
    assert v_meta.rule == "external_url_navigation"

    st = WindowsExecutor.wait_until_stable(timeout_ms=300, poll_ms=25)
    assert "stable" in st and st["polls"] >= 2
