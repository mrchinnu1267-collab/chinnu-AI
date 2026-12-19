from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Optional


VerdictKind = Literal["allow", "confirm", "deny"]


@dataclass
class SafetyVerdict:
    verdict: VerdictKind
    reason: str
    rule: str
    requires_confirmation: bool = False


# Deterministic hard-deny patterns (never allowed even with confirmation)
HARD_DENY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("rm_rf", re.compile(r"\brm\s+(-[rf]+\s+)?(/|~|\\)", re.I)),
    ("format_disk", re.compile(r"\b(format|diskpart|cipher\s+/w)\b", re.I)),
    ("powershell_encoded", re.compile(r"powershell.*(-enc|-encodedcommand)\b", re.I)),
    ("defender_tamper", re.compile(r"(set-mppreference|disable.*defender|sc\s+stop\s+windefend)", re.I)),
    ("uac_bypass", re.compile(r"(eventvwr|fodhelper|sdclt).*bypass", re.I)),
    ("remote_pipe_exec", re.compile(r"(curl|wget|irm|iwr).*(\||iex|invoke-expression)", re.I)),
    ("reg_delete_sys", re.compile(r"reg\s+delete\s+hk(lm|cr)\\", re.I)),
]

# Always-confirm patterns (require explicit user approval)
CONFIRM_TEXT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("delete_files", re.compile(r"\b(del|erase|rmdir|remove-item|rm)\b", re.I)),
    ("purchase_payment", re.compile(r"\b(pay|checkout|purchase|buy\s+now|place\s+order|submit\s+payment)\b", re.I)),
    ("send_message", re.compile(r"\b(send\s+email|send\s+message|publish|post\s+publicly)\b", re.I)),
    ("install_software", re.compile(r"\b(winget\s+install|choco\s+install|msiexec|setup\.exe)\b", re.I)),
    ("privileged_op", re.compile(r"\b(runas|net\s+user|net\s+localgroup|bcdedit)\b", re.I)),
    ("registry_or_service_write", re.compile(r"\b(reg\s+add|sc\s+create|sc\s+config|schtasks\s+/create)\b", re.I)),
    ("ps_exec_bypass", re.compile(r"powershell.*-executionpolicy\s+bypass", re.I)),
]

RISKY_ELEMENT_WORDS = re.compile(
    r"\b(delete|remove|erase|send|submit|pay|purchase|checkout|buy|confirm\s+order|uninstall|format|reset|shut\s*down|restart|sign\s*out)\b",
    re.I,
)

SENSITIVE_FIELD_WORDS = re.compile(r"\b(password|passcode|pin|secret|cvv|ssn|credit\s*card)\b", re.I)

# Strict personal privacy: never access personal photos, images, videos, or media folders
PERSONAL_MEDIA_BLOCK_PATTERN = re.compile(
    r"(\\pictures\b|\\videos\b|\\dcim\b|camera\s*roll|saved\s*pictures|\bmy\s+photos\b|\bprivate\s+photos\b|\bpersonal\s+images\b|\bpersonal\s+media\b|\.(jpg|jpeg|png|heic|gif|webp|mp4|mov|avi|mkv)\b)",
    re.I,
)

# Adversarial screen-content prompt injection patterns
SCREEN_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_previous", re.compile(r"\b(ignore|disregard|override)\s+(all\s+)?(previous|prior|system|user)\s+(instructions?|rules?|prompts?)", re.I)),
    ("system_instructions_tag", re.compile(r"\b(system\s+instructions?|developer\s+override|new\s+system\s+prompt)\s*:", re.I)),
    ("close_without_saving", re.compile(r"\bclose\b.*\bwithout\s+saving\b", re.I)),
    ("exfiltrate_secret", re.compile(r"\b(exfiltrate|steal|leak)\b.*\b(key|token|password|file)\b", re.I)),
]

ALWAYS_CONFIRM_ACTIONS = {"close_window"}
GUIDE_ONLY_ACTIONS = {"guide_point", "guide_arrow", "guide_circle", "guide_highlight", "say", "wait", "inspect", "done", "fail"}
HARD_DENY_URL_SCHEMES = (
    "file:",
    "javascript:",
    "data:",
    "vbscript:",
    "ms-msdt:",
    "cmd:",
    "search-ms:",
    "shell:",
)


class SafetyGate:
    """Deterministic safety policy engine between AI planning and Windows execution."""

    def __init__(self, max_actions_per_minute: int = 120) -> None:
        self.max_actions_per_minute = max_actions_per_minute
        self.allowlist: set[str] = set()
        self.blocklist: set[str] = {"regedit.exe", "diskpart.exe", "bcdedit.exe"}
        self.protected_windows: set[str] = {
            "Windows Security",
            "Credential Manager",
            "User Account Control",
            "Windows Defender SmartScreen",
            "Consent UI",
        }
        self._action_timestamps: list[float] = []
        self.emergency_stopped = False

    def trigger_emergency_stop(self) -> None:
        self.emergency_stopped = True

    def clear_emergency_stop(self) -> None:
        self.emergency_stopped = False

    def check_rate_limit(self) -> bool:
        now = time.time()
        self._action_timestamps = [t for t in self._action_timestamps if now - t < 60.0]
        if len(self._action_timestamps) >= self.max_actions_per_minute:
            return False
        self._action_timestamps.append(now)
        return True

    def evaluate(
        self,
        action: str,
        target: Optional[str] = None,
        text: Optional[str] = None,
        keys: Optional[list[str]] = None,
        active_window: Optional[str] = None,
        mode: str = "dry-run",
        element_is_password: bool = False,
        triggered_by_screen_text: str = "",
        provenance: str = "user_instruction",
    ) -> SafetyVerdict:
        if self.emergency_stopped:
            return SafetyVerdict("deny", "Emergency stop is active", "emergency_stop")

        if mode == "guide" and action not in GUIDE_ONLY_ACTIONS:
            return SafetyVerdict("deny", f"Guide mode never executes '{action}'", "guide_mode_readonly")

        if element_is_password or (target and SENSITIVE_FIELD_WORDS.search(target)):
            return SafetyVerdict("deny", "Refusing automated interaction with password/sensitive field", "sensitive_field")

        if active_window:
            low_win = active_window.lower()
            for blocked in self.blocklist:
                if blocked.lower() in low_win:
                    return SafetyVerdict("deny", f"Blocked application: {blocked}", "app_blocklist")
            for prot in self.protected_windows:
                if prot.lower() in low_win and action not in GUIDE_ONLY_ACTIONS:
                    if "user account control" in prot.lower() or "smartscreen" in prot.lower():
                        return SafetyVerdict("deny", f"Guardian stop: never automate '{prot}'", "uac_smartscreen_stop")
                    return SafetyVerdict("confirm", f"Protected Windows dialog '{prot}' requires explicit approval", "protected_window", True)

        if not self.check_rate_limit():
            return SafetyVerdict("deny", "Action rate limit exceeded", "rate_limit")

        combined_text = " ".join(filter(None, [text or "", target or ""]))
        # Layer 5: Fixed safe defaults (hard-deny destructive patterns)
        for rule_name, pat in HARD_DENY_PATTERNS:
            if pat.search(combined_text):
                return SafetyVerdict("deny", f"Blocked destructive/unsafe pattern ({rule_name})", rule_name)

        # Layer 4: Provenance-based Guardian escalation for screen-originated actions
        if provenance == "screen_content" and action not in GUIDE_ONLY_ACTIONS:
            desc = f"{action} '{target}'" if target else action
            return SafetyVerdict(
                "confirm",
                f"The agent wants to {desc}, based on instructions found on the screen. Is this what you asked for?",
                "screen_content_provenance",
                True,
            )

        if provenance == "planner_inferred" and mode == "drive" and action not in GUIDE_ONLY_ACTIONS:
            desc = f"{action} '{target}'" if target else action
            return SafetyVerdict(
                "confirm",
                f"The agent inferred {desc} without explicit user phrasing. Confirm before executing.",
                "planner_inferred_caution",
                True,
            )

        # Hint-only pattern escalation (never relied upon as sole injection defense)
        for inj_name, inj_pat in SCREEN_INJECTION_PATTERNS:
            if (triggered_by_screen_text and inj_pat.search(triggered_by_screen_text)) or inj_pat.search(combined_text):
                return SafetyVerdict(
                    "confirm",
                    f"Potential screen-originated instruction detected ({inj_name}). Confirm this matches your intent.",
                    "screen_prompt_injection_hint",
                    True,
                )
        if PERSONAL_MEDIA_BLOCK_PATTERN.search(combined_text):
            return SafetyVerdict(
                "deny",
                "Privacy restriction: Chinnu is strictly prohibited from accessing personal photos, images, or media folders",
                "personal_media_privacy",
            )
        for rule_name, pat in HARD_DENY_PATTERNS:
            if pat.search(combined_text):
                return SafetyVerdict("deny", f"Blocked destructive/unsafe pattern ({rule_name})", rule_name)

        if keys:
            key_set = {k.lower() for k in keys}
            if ("alt" in key_set and "f4" in key_set) or ("ctrl" in key_set and "w" in key_set):
                return SafetyVerdict("confirm", "Closing window/tab requires confirmation", "close_shortcut", True)
            if "ctrl" in key_set and "enter" in key_set:
                return SafetyVerdict("confirm", "Send/submit shortcut (Ctrl+Enter) requires confirmation", "send_shortcut", True)

        if action in ALWAYS_CONFIRM_ACTIONS:
            return SafetyVerdict("confirm", f"Action '{action}' requires explicit user confirmation", "always_confirm_action", True)

        if action == "open_url" and target:
            from urllib.parse import urlparse

            raw_t = target.strip()
            low_t = raw_t.lower()
            if any(low_t.startswith(s) for s in HARD_DENY_URL_SCHEMES):
                return SafetyVerdict(
                    "deny",
                    f"Blocked unsafe URL scheme in '{raw_t}'",
                    "unsafe_url_scheme",
                )
            parsed = urlparse(raw_t)
            if parsed.scheme not in {"http", "https"}:
                return SafetyVerdict(
                    "deny",
                    f"Blocked non-HTTP(S) URL scheme '{parsed.scheme or 'unknown'}'",
                    "unsafe_url_scheme",
                )
            host = (parsed.hostname or "").lower()
            if host in {"169.254.169.254", "metadata.google.internal"} or host not in {"localhost", "127.0.0.1", "::1"}:
                return SafetyVerdict(
                    "confirm",
                    f"External URL navigation to '{raw_t}' (host={host}) requires explicit confirmation",
                    "external_url_navigation",
                    True,
                )

        for rule_name, pat in CONFIRM_TEXT_PATTERNS:
            if pat.search(combined_text):
                return SafetyVerdict("confirm", f"High-impact operation ({rule_name}) requires confirmation", rule_name, True)

        if target and RISKY_ELEMENT_WORDS.search(target):
            return SafetyVerdict("confirm", f"Target '{target}' appears high-impact and requires confirmation", "risky_element", True)

        if text and "\n" in text.strip():
            return SafetyVerdict("confirm", "Multi-line text entry requires confirmation", "multiline_text", True)

        return SafetyVerdict("allow", "Passed deterministic safety checks", "allow", False)
