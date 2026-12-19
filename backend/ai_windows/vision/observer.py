from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import Optional

import mss
from PIL import Image


@dataclass
class FramePacket:
    seq: int
    ts: float
    width: int
    height: int
    jpeg_base64: str
    changed: bool
    diff_score: float


class ScreenObserver:
    """Windows screen observation engine with change detection and resolution management."""

    def __init__(self, max_edge: int = 1280, quality: int = 70) -> None:
        self.max_edge = max_edge
        self.quality = quality
        self.paused = False
        self.private_mode = False
        self.excluded_apps: set[str] = set()
        self.selected_monitor: int = 1
        self._seq = 0
        self._last_thumb: Optional[list[int]] = None
        self.last_frame: Optional[FramePacket] = None

    def capture_once(self, force: bool = False) -> Optional[FramePacket]:
        if self.paused and not force:
            return self.last_frame

        with mss.mss() as sct:
            monitors = sct.monitors
            idx = self.selected_monitor if 0 < self.selected_monitor < len(monitors) else 0
            raw = sct.grab(monitors[idx])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        longest = max(img.width, img.height)
        if self.max_edge > 0 and longest > self.max_edge:
            scale = self.max_edge / float(longest)
            img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.Resampling.BILINEAR)

        thumb = list(img.resize((16, 16), Image.Resampling.NEAREST).convert("L").getdata())
        diff_score = 1.0
        if self._last_thumb is not None and len(thumb) == len(self._last_thumb):
            diffs = sum(abs(a - b) for a, b in zip(thumb, self._last_thumb))
            diff_score = diffs / (len(thumb) * 255.0)
        changed = self._last_thumb is None or diff_score > 0.015
        self._last_thumb = thumb

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=max(20, min(95, self.quality)))
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        self._seq += 1
        pkt = FramePacket(
            seq=self._seq,
            ts=time.time(),
            width=img.width,
            height=img.height,
            jpeg_base64=b64,
            changed=changed,
            diff_score=round(diff_score, 4),
        )
        self.last_frame = pkt
        return pkt
