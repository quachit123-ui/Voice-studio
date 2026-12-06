"""Speech engines. VieNeuEngine wraps VieNeu-TTS v3 Turbo; FakeEngine is for tests and UI work."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

log = logging.getLogger("voice_studio")


def detect_device() -> str:
    """Best guess of where VieNeu will run, without importing torch unless it is installed."""
    try:
        import torch  # noqa: F401

        if torch.cuda.is_available():
            return "GPU · " + torch.cuda.get_device_name(0)
    except Exception:
        pass
    import platform

    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return "CPU · Apple Silicon"
    return "CPU"


class BaseEngine:
    name = "base"
    sample_rate = 48_000

    def __init__(self) -> None:
        self.state = "loading"  # loading | ready | error
        self.error: Optional[str] = None
        self.device = "?"
        self._lock = threading.Lock()
        self._waiting = 0
        self._waiting_lock = threading.Lock()

    # --- lifecycle -------------------------------------------------------
    def start(self) -> None:
        threading.Thread(target=self._load_safe, daemon=True, name="engine-load").start()

    def _load_safe(self) -> None:
        t = time.time()
        try:
            self._load()
            self.state = "ready"
            log.info("Engine %s ready on %s in %.1fs", self.name, self.device, time.time() - t)
        except Exception as e:  # surfaced in /api/status
            log.exception("Engine failed to load")
            self.state, self.error = "error", f"{type(e).__name__}: {e}"

    def _load(self) -> None:
        raise NotImplementedError

    # --- api -----------------------------------------------------------------
    def presets(self) -> list[dict]:
        return []

    def queue_length(self) -> int:
        return self._waiting

    def synthesize(self, text: str, *, preset: Optional[str] = None, ref_audio: Optional[Path] = None,
                   temperature: float = 0.8) -> np.ndarray:
        if self.state != "ready":
            raise RuntimeError("Model chưa sẵn sàng" if self.state == "loading" else f"Model lỗi: {self.error}")
        with self._waiting_lock:
            self._waiting += 1
        try:
            with self._lock:  # one generation at a time: keeps memory flat on a 6 GB GPU
                return self._synthesize(text, preset, ref_audio, temperature)
        finally:
            with self._waiting_lock:
                self._waiting -= 1

    def enroll(self, ref_audio: Path) -> None:
        """Check a reference clip can be used for cloning (and warm the cache)."""

    def _synthesize(self, text, preset, ref_audio, temperature) -> np.ndarray:
        raise NotImplementedError


class VieNeuEngine(BaseEngine):
    name = "VieNeu-TTS v3 Turbo"

    def _load(self) -> None:
        from vieneu import Vieneu

        self.device = detect_device()
        self.tts = Vieneu()
        self.sample_rate = int(getattr(self.tts, "sample_rate", 48_000))
        # Warm up so the first real request is not slow.
        self.tts.infer("Xin chào.")

    def presets(self) -> list[dict]:
        if self.state != "ready":
            return []
        out = []
        for label, vid in self.tts.list_preset_voices():
            featured = label.startswith("⭐")
            clean = label.lstrip("⭐ ").strip()
            parts = [p.strip() for p in clean.split("—", 1)]
            out.append({"id": f"preset:{vid}", "name": vid, "desc": parts[1] if len(parts) > 1 else "",
                        "kind": "preset", "featured": featured})
        return out

    def enroll(self, ref_audio: Path) -> None:
        with self._lock:
            self.tts.encode_reference(str(ref_audio))

    def _synthesize(self, text, preset, ref_audio, temperature):
        kw = {"temperature": float(temperature)}
        if ref_audio is not None:
            kw["ref_audio"] = str(ref_audio)
        elif preset:
            kw["voice"] = preset
        return np.asarray(self.tts.infer(text, **kw), dtype=np.float32)


class FakeEngine(BaseEngine):
    """Beeps instead of speech. VS_ENGINE=fake: fast tests and UI work without the model."""

    name = "Fake (test)"
    sample_rate = 24_000

    def _load(self) -> None:
        self.device = "CPU · test"

    def presets(self) -> list[dict]:
        return [
            {"id": "preset:Hải Đăng", "name": "Hải Đăng", "desc": "Nam · Bắc · Phong cách tự nhiên", "kind": "preset", "featured": True},
            {"id": "preset:Trúc Ly", "name": "Trúc Ly", "desc": "Nữ · Bắc · Phong cách tự nhiên", "kind": "preset", "featured": True},
        ]

    def _synthesize(self, text, preset, ref_audio, temperature):
        dur = max(1.0, len(text) / 14)
        t = np.arange(int(dur * self.sample_rate)) / self.sample_rate
        env = np.abs(np.sin(np.pi * t * 2.5)) ** 2
        return (0.2 * env * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def make_engine(kind: str) -> BaseEngine:
    return FakeEngine() if kind == "fake" else VieNeuEngine()
