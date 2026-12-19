from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Optional


InputSource = Literal["voice", "text", "wake", "mcp", "api"]


@dataclass
class AcceptedInput:
    input_id: str
    session_id: str
    source: InputSource
    text: str
    idempotency_key: str
    ts: float
    status: str = "accepted"


class InputProcessingManager:
    """Centralized deduplication and normalization for all voice, text, and wake inputs."""

    def __init__(self, dedup_window_sec: float = 3.5) -> None:
        self.dedup_window_sec = dedup_window_sec
        self._seen_keys: dict[str, float] = {}
        self._recent_texts: list[tuple[str, float]] = []

    def accept(
        self,
        text: str,
        source: InputSource = "text",
        session_id: str = "default",
        idempotency_key: Optional[str] = None,
        is_partial: bool = False,
    ) -> Optional[AcceptedInput]:
        if is_partial:
            return None
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return None

        now = time.time()
        # Prune expired entries
        self._seen_keys = {k: ts for k, ts in self._seen_keys.items() if now - ts < 30.0}
        self._recent_texts = [(t, ts) for t, ts in self._recent_texts if now - ts < self.dedup_window_sec]

        if idempotency_key:
            if idempotency_key in self._seen_keys:
                return None
            self._seen_keys[idempotency_key] = now

        norm = cleaned.lower()
        for prev_text, prev_ts in self._recent_texts:
            if prev_text == norm and (now - prev_ts) < self.dedup_window_sec:
                return None

        self._recent_texts.append((norm, now))
        gen_key = idempotency_key or hashlib.sha256(f"{session_id}:{norm}:{int(now)}".encode()).hexdigest()[:16]
        return AcceptedInput(
            input_id=f"inp_{uuid.uuid4().hex[:10]}",
            session_id=session_id,
            source=source,
            text=cleaned,
            idempotency_key=gen_key,
            ts=now,
        )


@dataclass
class OutputRecord:
    request_id: str
    task_id: str
    text: str
    ts: float
    spoken: bool = False


class OutputManager:
    """Ensures exactly one final response and one active voice playback per instruction."""

    def __init__(self) -> None:
        self._finalized_requests: dict[str, OutputRecord] = {}
        self._cancelled_requests: set[str] = set()
        self.active_request_id: Optional[str] = None

    def cancel_request(self, request_id: str) -> None:
        self._cancelled_requests.add(request_id)

    def is_cancelled(self, request_id: str) -> bool:
        return request_id in self._cancelled_requests

    def finalize(self, request_id: str, task_id: str, text: str) -> Optional[OutputRecord]:
        if request_id in self._cancelled_requests:
            return None
        if request_id in self._finalized_requests:
            return None
        rec = OutputRecord(request_id=request_id, task_id=task_id, text=text, ts=time.time())
        self._finalized_requests[request_id] = rec
        # Keep bounded history
        if len(self._finalized_requests) > 200:
            oldest = sorted(self._finalized_requests.keys())[0]
            self._finalized_requests.pop(oldest, None)
        return rec
