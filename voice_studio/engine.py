"""Speech engines. VieNeuEngine wraps VieNeu-TTS v3 Turbo; FakeEngine is for tests and UI work."""
from __future__ import annotations

import json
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


def cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def torch_available() -> bool:
    """Trained voices run on VieNeu's PyTorch backend (GPU, or CPU on a Mac): needs torch + transformers."""
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


def scan_trained(data_dir: Optional[Path]) -> list[dict]:
    """Voices trained with voice_studio.train: data/trained/<slug>/{info.json, model/}."""
    if not data_dir or not (data_dir / "trained").is_dir():
        return []
    out = []
    for d in sorted((data_dir / "trained").iterdir()):
        info, model = d / "info.json", d / "model"
        if not (info.exists() and (model / "voices_v3_turbo.json").exists()):
            continue
        try:
            meta = json.loads(info.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        out.append({"id": f"trained:{meta.get('slug', d.name)}", "name": meta.get("name", d.name),
                    "desc": f"Đã train · {meta.get('minutes', '?')} phút dữ liệu", "kind": "trained",
                    "path": str(model), "created": meta.get("created", 0)})
    return out


class BaseEngine:
    name = "base"
    sample_rate = 48_000
    data_dir: Optional[Path] = None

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

    def trained(self) -> list[dict]:
        usable = self.can_use_trained()
        return [{**v, "usable": usable} for v in scan_trained(self.data_dir)]

    def can_use_trained(self) -> bool:
        return torch_available()

    def queue_length(self) -> int:
        return self._waiting

    def synthesize(self, text: str, *, preset: Optional[str] = None, ref_audio: Optional[Path] = None,
                   trained: Optional[dict] = None, temperature: float = 0.8) -> np.ndarray:
        if self.state != "ready":
            raise RuntimeError("Model chưa sẵn sàng" if self.state == "loading" else f"Model lỗi: {self.error}")
        with self._waiting_lock:
            self._waiting += 1
        try:
            with self._lock:  # one generation at a time: keeps memory flat on a 6 GB GPU
                if trained is not None:
                    if not self.can_use_trained():
                        raise RuntimeError("Máy này chưa cài gói cho giọng đã train. Trên Mac chạy: bash scripts/install.sh --trained")
                    return self._synthesize_trained(text, trained, temperature)
                return self._synthesize(text, preset, ref_audio, temperature)
        finally:
            with self._waiting_lock:
                self._waiting -= 1

    def enroll(self, ref_audio: Path) -> None:
        """Check a reference clip can be used for cloning (and warm the cache)."""

    def _synthesize(self, text, preset, ref_audio, temperature) -> np.ndarray:
        raise NotImplementedError

    def _synthesize_trained(self, text, trained, temperature) -> np.ndarray:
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

    _trained_key: Optional[str] = None
    _trained_tts = None

    def _synthesize_trained(self, text, trained, temperature):
        from vieneu import Vieneu

        if self._trained_key != trained["path"]:
            self._trained_tts = None  # keep only one fine-tuned model in VRAM
            try:
                import gc

                import torch

                gc.collect()
                torch.cuda.empty_cache()
            except Exception:
                pass
            log.info("Loading trained voice %s from %s", trained["name"], trained["path"])
            # The merged model has PyTorch weights only (no ONNX graphs), so force the PyTorch
            # backend: CUDA on the RTX machine, CPU on a Mac (fast enough: ~0.4x real time).
            self._trained_tts = Vieneu(mode="v3turbo", backbone_repo=trained["path"], backend="pytorch",
                                       device="cuda" if cuda_available() else "cpu")
            self._trained_key = trained["path"]
        audio = self._trained_tts.infer(text, voice=trained["name"], temperature=float(temperature))
        return np.asarray(audio, dtype=np.float32)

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

    def can_use_trained(self) -> bool:
        return True

    def _synthesize_trained(self, text, trained, temperature):
        return self._synthesize(text, None, None, temperature)

    def _synthesize(self, text, preset, ref_audio, temperature):
        dur = max(1.0, len(text) / 14)
        t = np.arange(int(dur * self.sample_rate)) / self.sample_rate
        env = np.abs(np.sin(np.pi * t * 2.5)) ** 2
        return (0.2 * env * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def make_engine(kind: str) -> BaseEngine:
    return FakeEngine() if kind == "fake" else VieNeuEngine()
