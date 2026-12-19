from __future__ import annotations

import base64
import ctypes
import json
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi_protect(raw: bytes) -> bytes:
    if sys.platform != "win32":
        return raw
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(raw))(*raw)
    in_blob = _DATA_BLOB(len(raw), in_buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError("CryptProtectData failed")
    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(enc: bytes) -> bytes:
    if sys.platform != "win32":
        return enc
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(enc))(*enc)
    in_blob = _DATA_BLOB(len(enc), in_buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError("CryptUnprotectData failed")
    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        kernel32.LocalFree(out_blob.pbData)


DEFAULT_VOICEPRINT_PATH = Path.home() / ".ai-windows" / "voiceprint.json"


@dataclass
class SpeakerVerificationResult:
    verified: bool
    confidence: float
    enrolled: bool
    reason: str


class SpeakerVerifier:
    """Local acoustic speaker enrollment & verification (no raw audio stored)."""

    def __init__(self, path: Optional[Path] = None, threshold: float = 0.72) -> None:
        self.path = path or DEFAULT_VOICEPRINT_PATH
        self.threshold = threshold
        self._embedding: Optional[np.ndarray] = None
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if "dpapi_b64" in data:
                    raw = _dpapi_unprotect(base64.b64decode(data["dpapi_b64"]))
                    inner = json.loads(raw.decode("utf-8"))
                    vec = np.array(inner.get("embedding", []), dtype=np.float32)
                else:
                    vec = np.array(data.get("embedding", []), dtype=np.float32)
                if vec.size == 24:
                    self._embedding = vec
            except Exception:
                self._embedding = None

    @property
    def is_enrolled(self) -> bool:
        return self._embedding is not None

    @staticmethod
    def extract_embedding(pcm16_bytes: bytes, samplerate: int = 16000) -> Optional[np.ndarray]:
        samples = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size < samplerate // 4:  # require at least 0.25s of audio
            return None
        # DC removal & pre-emphasis (reduces low-frequency fan/hum noise)
        samples = samples - np.mean(samples)
        samples = np.append(samples[0], samples[1:] - 0.97 * samples[:-1])

        rms = float(np.sqrt(np.mean(samples * samples)))
        if rms < 0.005:
            return None

        # Frame into 25ms windows with 10ms hop, keep voiced frames above 35% of peak RMS
        win_len = int(0.025 * samplerate)
        hop = int(0.010 * samplerate)
        window = np.hanning(win_len)
        band_accum = np.zeros(20, dtype=np.float32)
        zcr_list: list[float] = []
        centroid_list: list[float] = []
        count = 0

        freqs = np.fft.rfftfreq(win_len, d=1.0 / samplerate)
        band_edges = np.geomspace(80.0, 4200.0, 21)

        for start in range(0, len(samples) - win_len, hop):
            frame = samples[start : start + win_len]
            frame_rms = float(np.sqrt(np.mean(frame * frame)))
            if frame_rms < rms * 0.35:
                continue
            spec = np.abs(np.fft.rfft(frame * window)) + 1e-8
            for b in range(20):
                mask = (freqs >= band_edges[b]) & (freqs < band_edges[b + 1])
                if np.any(mask):
                    band_accum[b] += float(np.log1p(np.mean(spec[mask])))
            zcr = float(np.mean(np.abs(np.diff(np.signbit(frame)))))
            zcr_list.append(zcr)
            centroid = float(np.sum(freqs * spec) / np.sum(spec)) / 4000.0
            centroid_list.append(centroid)
            count += 1

        if count < 5:
            return None

        bands = band_accum / count
        feat = np.concatenate([
            bands,
            np.array([
                float(np.mean(zcr_list)),
                float(np.std(zcr_list)),
                float(np.mean(centroid_list)),
                float(np.std(centroid_list)),
            ], dtype=np.float32),
        ])
        norm = float(np.linalg.norm(feat))
        if norm < 1e-6:
            return None
        return feat / norm

    def enroll_samples(self, pcm_samples: list[bytes], samplerate: int = 16000) -> dict[str, object]:
        embs = []
        for raw in pcm_samples:
            emb = self.extract_embedding(raw, samplerate=samplerate)
            if emb is not None:
                embs.append(emb)
        if len(embs) < 2:
            return {"ok": False, "message": "Voice quality insufficient; please speak clearly into your microphone."}
        mean_vec = np.mean(embs, axis=0)
        mean_vec = mean_vec / max(1e-6, float(np.linalg.norm(mean_vec)))
        self._embedding = mean_vec.astype(np.float32)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "version": 2,
            "enrolled_at": time.time(),
            "sample_count": len(embs),
            "embedding": [round(float(x), 6) for x in self._embedding],
        }).encode("utf-8")
        if sys.platform == "win32":
            enc_b64 = base64.b64encode(_dpapi_protect(payload)).decode("ascii")
            self.path.write_text(
                json.dumps({"version": 2, "dpapi_encrypted": True, "dpapi_b64": enc_b64}),
                encoding="utf-8",
            )
        else:
            self.path.write_bytes(payload)
        return {"ok": True, "sample_count": len(embs), "message": "Authorized speaker voice enrolled securely."}

    def verify(self, pcm16_bytes: bytes, samplerate: int = 16000) -> SpeakerVerificationResult:
        if self._embedding is None:
            return SpeakerVerificationResult(True, 1.0, False, "No speaker enrolled yet (open mode)")
        emb = self.extract_embedding(pcm16_bytes, samplerate=samplerate)
        if emb is None:
            return SpeakerVerificationResult(False, 0.0, True, "Audio too quiet or noisy to verify speaker")
        sim = float(np.dot(self._embedding, emb))
        conf = round(max(0.0, min(1.0, sim)), 3)
        if conf >= self.threshold:
            return SpeakerVerificationResult(True, conf, True, f"Verified authorized speaker ({conf:.2f})")
        return SpeakerVerificationResult(False, conf, True, f"Speaker confidence too low ({conf:.2f} < {self.threshold:.2f})")

    def delete_enrollment(self) -> None:
        self._embedding = None
        if self.path.exists():
            self.path.unlink()
