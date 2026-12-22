"""Speech engines.

VieNeuEngine wraps VieNeu-TTS v3 Turbo (Vietnamese + English, presets, cloning, trained voices).
QwenEngine wraps Qwen3-TTS Base (English and 9 other languages, cloning only).
FakeEngine is for tests and UI work. The person picks the engine with a switch in the page.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import platform
import re
import threading
import time
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import Optional

import numpy as np

log = logging.getLogger("voice_studio")

# One generation at a time across every engine: on a 6 GB GPU two models working at once run
# out of memory, and on a CPU they would only slow each other down.
GEN_LOCK = threading.Lock()
# Loads take GEN_LOCK too, so a load never overlaps another load or a generation:
# - transformers/accelerate patch torch globally while loading (meta-device init), so two loads
#   in parallel threads leave meta tensors in each other;
# - VieNeu's warm-up captures CUDA graphs, and any GPU work in another thread during the capture
#   fails ("operation not permitted when stream is capturing").


def cuda_available() -> bool:
    if find_spec("torch") is None:
        return False
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def cuda_vram_gb() -> float:
    try:
        import torch

        return torch.cuda.get_device_properties(0).total_memory / 2**30
    except Exception:
        return 0.0


def ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):  # Windows
        try:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("t", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("x", ctypes.c_ulonglong)]

            s = MS()
            s.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.t / 2**30
        except Exception:
            return 16.0


def free_cuda() -> None:
    gc.collect()
    if cuda_available():
        import torch

        torch.cuda.empty_cache()


def detect_device() -> str:
    if cuda_available():
        import torch

        return "GPU · " + torch.cuda.get_device_name(0)
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return "CPU · Apple Silicon"
    return "CPU"


def torch_available() -> bool:
    """Trained voices run on VieNeu's PyTorch backend (GPU, or CPU on a Mac): needs torch + transformers."""
    return all(find_spec(m) is not None for m in ("torch", "transformers"))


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


def split_text(text: str, limit: int = 240) -> list[str]:
    """Sentence-sized pieces for engines that do not chunk long text themselves."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?…;:])\s+|\n+", text) if s.strip()]
    out: list[str] = []
    for s in sents:
        while len(s) > limit:  # a run-on sentence: cut at the last comma or space before the limit
            cut = max(s.rfind(",", 0, limit), s.rfind(" ", 0, limit))
            cut = cut if cut > limit // 3 else limit
            out.append(s[: cut + 1].strip())
            s = s[cut + 1:].strip()
        if out and len(out[-1]) + len(s) < limit // 2:
            out[-1] += " " + s
        elif s:
            out.append(s)
    return out


class BaseEngine:
    key = "base"
    name = "base"
    lang_note = ""
    sample_rate = 48_000
    data_dir: Optional[Path] = None
    supports_presets = True
    supports_trained = True

    def __init__(self) -> None:
        self.state = "idle"  # idle | loading | ready | error
        self.error: Optional[str] = None
        self.device = ""
        self._waiting = 0
        self._waiting_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._ready = threading.Event()

    # --- lifecycle -------------------------------------------------------
    def start(self) -> None:
        """Load in the background (no-op if already loaded or loading)."""
        with self._state_lock:
            if self.state in ("loading", "ready"):
                return
            self.state, self.error = "loading", None
            self._ready.clear()
        threading.Thread(target=self._load_safe, daemon=True, name=f"load-{self.key}").start()

    def _load_safe(self) -> None:
        try:
            with GEN_LOCK:
                t = time.time()
                self._load()
            self.state = "ready"
            log.info("Engine %s ready on %s in %.1fs", self.name, self.device, time.time() - t)
        except Exception as e:  # surfaced in /api/status
            log.exception("Engine %s failed to load", self.key)
            self.state, self.error = "error", f"{type(e).__name__}: {e}"
        finally:
            self._ready.set()

    def unload(self) -> None:
        with GEN_LOCK, self._state_lock:
            if self.state != "ready":
                return
            self._unload()
            self.state = "idle"
            self._ready.clear()
        free_cuda()
        log.info("Engine %s unloaded", self.key)

    def on_gpu(self) -> bool:
        return self.state == "ready" and self.device.startswith("GPU")

    def info(self) -> dict:
        return {"id": self.key, "name": self.name, "state": self.state, "error": self.error, "device": self.device,
                "note": self.lang_note, "presets": self.supports_presets, "trained": self.supports_trained}

    def _load(self) -> None:
        raise NotImplementedError

    def _unload(self) -> None:
        pass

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
                   ref_text: Optional[str] = None, trained: Optional[dict] = None,
                   temperature: float = 0.8) -> np.ndarray:
        return self.synthesize_parts([text], preset=preset, ref_audio=ref_audio, ref_text=ref_text,
                                     trained=trained, temperature=temperature)[0]

    supports_style = False  # follows a spoken-style instruction ([emotion:…]) per text

    def synthesize_parts(self, texts: list[str], *, preset: Optional[str] = None, ref_audio: Optional[Path] = None,
                         ref_text: Optional[str] = None, trained: Optional[dict] = None,
                         temperature: float = 0.8, styles: Optional[list[str]] = None) -> list[np.ndarray]:
        """Several texts read in the same voice, one clip each (an engine that batches reads them together).

        styles: a spoken-style instruction per text ("" for none), for an engine that supports_style."""
        if self.state in ("idle", "error"):
            self.start()
        if not self._ready.wait(timeout=900) or self.state != "ready":
            raise RuntimeError(f"{self.name} chưa sẵn sàng" + (f": {self.error}" if self.error else ""))
        with self._waiting_lock:
            self._waiting += 1
        try:
            with GEN_LOCK:
                if self.state != "ready":
                    raise RuntimeError(f"{self.name} vừa được tắt để nhường bộ nhớ. Thử lại.")
                if trained is not None:
                    if not self.supports_trained:
                        raise ValueError(f"Giọng đã train chỉ dùng được với VieNeu, không dùng với {self.name}.")
                    if not self.can_use_trained():
                        raise RuntimeError("Máy này chưa cài PyTorch cho giọng đã train. Chạy lại script cài đặt.")
                    return [self._synthesize_trained(t, trained, temperature) for t in texts]
                if preset and not self.supports_presets:
                    raise ValueError(f"{self.name} không có giọng có sẵn: hãy chọn một giọng trong “Giọng của tôi”.")
                if self.supports_style and styles and any(styles):
                    return self._synthesize_parts(texts, preset, ref_audio, ref_text, temperature, styles)
                return self._synthesize_parts(texts, preset, ref_audio, ref_text, temperature)
        finally:
            with self._waiting_lock:
                self._waiting -= 1

    def enroll(self, ref_audio: Path) -> None:
        """Check a reference clip can be used for cloning (and warm the cache)."""

    def _synthesize(self, text, preset, ref_audio, ref_text, temperature) -> np.ndarray:
        raise NotImplementedError

    def _synthesize_parts(self, texts, preset, ref_audio, ref_text, temperature, styles=None) -> list[np.ndarray]:
        return [self._synthesize(t, preset, ref_audio, ref_text, temperature) for t in texts]

    def _synthesize_trained(self, text, trained, temperature) -> np.ndarray:
        raise NotImplementedError


class VieNeuEngine(BaseEngine):
    key = "vieneu"
    name = "VieNeu-TTS"
    lang_note = "Tiếng Việt (và tiếng Anh)"

    tts = None
    _trained_key: Optional[str] = None
    _trained_tts = None

    def _load(self) -> None:
        from vieneu import Vieneu

        self.device = detect_device()
        self.tts = Vieneu()
        self.sample_rate = int(getattr(self.tts, "sample_rate", 48_000))
        self.tts.infer("Xin chào.")  # warm up so the first real request is not slow

    def _unload(self) -> None:
        self.tts = self._trained_tts = None
        self._trained_key = None

    def presets(self) -> list[dict]:
        if self.state != "ready" or self.tts is None:
            return self._preset_cache
        out = []
        for label, vid in self.tts.list_preset_voices():
            featured = label.startswith("⭐")
            clean = label.lstrip("⭐ ").strip()
            parts = [p.strip() for p in clean.split("—", 1)]
            out.append({"id": f"preset:{vid}", "name": vid, "desc": parts[1] if len(parts) > 1 else "",
                        "kind": "preset", "featured": featured})
        self._preset_cache = out
        return out

    _preset_cache: list = []

    def enroll(self, ref_audio: Path) -> None:
        if self.state != "ready":
            return  # checked again when the voice is first used
        with GEN_LOCK:
            if self.tts is not None:
                self.tts.encode_reference(str(ref_audio))

    def _synthesize_trained(self, text, trained, temperature):
        from vieneu import Vieneu

        if self._trained_key != trained["path"]:
            self._trained_tts = None  # keep only one fine-tuned model in memory
            free_cuda()
            log.info("Loading trained voice %s from %s", trained["name"], trained["path"])
            # The merged model has PyTorch weights only (no ONNX graphs), so force the PyTorch
            # backend: CUDA on the RTX machine, CPU on a Mac (fast enough: ~0.4x real time).
            self._trained_tts = Vieneu(mode="v3turbo", backbone_repo=trained["path"], backend="pytorch",
                                       device="cuda" if cuda_available() else "cpu")
            self._trained_key = trained["path"]
        audio = self._trained_tts.infer(text, voice=trained["name"], temperature=float(temperature))
        return np.asarray(audio, dtype=np.float32)

    def _synthesize(self, text, preset, ref_audio, ref_text, temperature):
        kw = {"temperature": float(temperature)}
        if ref_audio is not None:
            kw["ref_audio"] = str(ref_audio)
        elif preset:
            kw["voice"] = preset
        return np.asarray(self.tts.infer(text, **kw), dtype=np.float32)


def local_snapshot(repo: str) -> str:
    """Folder of a downloaded model. qwen-tts asks the Hub even when the files are cached, which
    fails offline, so hand it the local folder instead."""
    if Path(repo).is_dir():
        return repo
    from huggingface_hub import snapshot_download

    try:
        return snapshot_download(repo, local_files_only=True)
    except Exception:
        try:
            return snapshot_download(repo)
        except Exception as e:
            raise RuntimeError(f"Chưa tải model {repo}. Chạy lại script cài đặt khi có mạng.") from e


QWEN_LARGE = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
QWEN_SMALL = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"


def qwen_choice() -> tuple[str, str, str]:
    """(model repo, device, dtype name). VS_QWEN_MODEL / VS_QWEN_DEVICE override the guess."""
    device = os.getenv("VS_QWEN_DEVICE", "auto")
    if device == "auto":
        device = "cuda:0" if cuda_available() else "cpu"
    dtype = "bfloat16" if device.startswith("cuda") else "float16" if device == "mps" else "float32"
    model = os.getenv("VS_QWEN_MODEL", "")
    if not model:
        # 1.7B needs ~7 GB of RAM in float32 on a CPU; machines with less get the 0.6B model.
        model = QWEN_LARGE if device != "cpu" or ram_gb() >= 14 else QWEN_SMALL
    elif model in ("1.7b", "1.7B"):
        model = QWEN_LARGE
    elif model in ("0.6b", "0.6B"):
        model = QWEN_SMALL
    return model, device, dtype


QWEN_MAX_BATCH = 8


@lru_cache(maxsize=4)  # asked on every status poll; the GPU does not change while the app runs
def qwen_batch_recommended(repo: str, device: str) -> Optional[int]:
    """Sentences per batch that fit in GPU memory, or None off a CUDA GPU (nothing measured there).

    Past the card's memory, Windows pages to system RAM and every batch slows down. Measured on an
    RTX 3050 6 GB with Qwen3 1.7B: peak ≈ 3.95 GB + 0.53 GB per sentence, and speed stops improving
    at 3 per batch. The 0.6B figures are a rough estimate, not measured.
    """
    if not device.startswith("cuda"):
        return None
    base, per = (3.95, 0.53) if "1.7B" in repo else (1.9, 0.3)
    n = int((cuda_vram_gb() * 0.93 - base) // per)
    return max(1, min(QWEN_MAX_BATCH, n))


def qwen_sampling(slider: float) -> dict:
    """Map the UI "variation" slider (0.5-1.1, tuned for VieNeu) to Qwen3 sampling settings.

    Qwen3's own default is temperature 0.9 with no top-p cut; past that the talker drifts into
    garbled, broken audio. Keep the slider's range inside 0.6-0.95 and trim the unlikely tail.
    """
    t = min(max(float(slider), 0.5), 1.1)
    return {"temperature": round(0.6 + (t - 0.5) * (0.95 - 0.6) / 0.6, 3), "top_p": 0.9,
            "subtalker_temperature": 0.8, "subtalker_top_p": 0.9}


class QwenEngine(BaseEngine):
    key = "qwen"
    lang_note = "Tiếng Anh (không đọc tiếng Việt)"
    supports_presets = False
    supports_trained = False
    language = "Auto"

    def __init__(self) -> None:
        super().__init__()
        self.repo, _dev, _dt = qwen_choice()
        self.name = "Qwen3-TTS " + ("1.7B" if "1.7B" in self.repo else "0.6B")
        self.model = None
        self._prompts: dict = {}
        self.batch: Optional[int] = None  # sentences read together; None = the recommended number

    def batch_recommended(self) -> Optional[int]:
        repo, device, _dt = qwen_choice()
        return qwen_batch_recommended(repo, device)

    def batch_size(self) -> int:
        return self.batch or self.batch_recommended() or 4

    def info(self) -> dict:
        return {**super().info(), "batch": {"value": self.batch_size(), "recommended": self.batch_recommended(),
                                            "max": QWEN_MAX_BATCH, "custom": self.batch is not None}}

    def available(self) -> bool:
        return find_spec("qwen_tts") is not None

    def _load(self) -> None:
        if not self.available():
            raise RuntimeError("Chưa cài Qwen3-TTS. Chạy lại script cài đặt khi có mạng.")
        import torch
        from qwen_tts import Qwen3TTSModel

        self.repo, device, dtype = qwen_choice()
        self.name = "Qwen3-TTS " + ("1.7B" if "1.7B" in self.repo else "0.6B")
        self.model = Qwen3TTSModel.from_pretrained(local_snapshot(self.repo), device_map=device,
                                                   dtype=getattr(torch, dtype))
        self.device = (("GPU · " + torch.cuda.get_device_name(0)) if device.startswith("cuda")
                       else "Apple GPU (MPS)" if device == "mps" else detect_device())
        self._prompts = {}

    def _unload(self) -> None:
        self.model = None
        self._prompts = {}

    def _prompt(self, ref_audio: Path, ref_text: Optional[str]):
        key = (str(ref_audio), ref_audio.stat().st_mtime, ref_text or "")
        if key not in self._prompts:
            if ref_text:
                p = self.model.create_voice_clone_prompt(ref_audio=str(ref_audio), ref_text=ref_text)
            else:  # no transcript: speaker embedding only, a little less close to the voice
                p = self.model.create_voice_clone_prompt(ref_audio=str(ref_audio), x_vector_only_mode=True)
            self._prompts = {key: p}  # one voice cached is enough
        return self._prompts[key]

    def enroll(self, ref_audio: Path) -> None:
        pass  # the prompt needs the transcript, which may still be on its way

    def _synthesize(self, text, preset, ref_audio, ref_text, temperature):
        return self._synthesize_parts([text], preset, ref_audio, ref_text, temperature)[0]

    supports_style = True  # an instruction works with cloned voices too, if gently (1.7B only)

    def _generate(self, batch: list[str], styles: list[str], prompt, temperature: float):
        """generate_voice_clone, with a style instruction per sentence when there is one.

        qwen_tts only takes instructions for its preset and designed voices, but the model reads them
        the same way for a cloned voice: hand them to model.generate for this one call."""
        kw = dict(text=batch, language=[self.language] * len(batch), voice_clone_prompt=prompt * len(batch),
                  **qwen_sampling(temperature))
        if not any(styles) or "0.6B" in self.name:
            return self.model.generate_voice_clone(**kw)
        inner = self.model.model
        ids = [self.model._tokenize_texts([self.model._build_instruct_text(s)])[0] if s else None for s in styles]
        plain = inner.generate
        inner.generate = lambda **a: plain(instruct_ids=ids, **a)
        try:
            return self.model.generate_voice_clone(**kw)
        finally:
            del inner.generate  # back to the class method

    def _synthesize_parts(self, texts, preset, ref_audio, ref_text, temperature, styles=None):
        if ref_audio is None:
            raise ValueError(f"{self.name} chỉ đọc bằng giọng đã clone: chọn một giọng trong “Giọng của tôi”.")
        prompt = self._prompt(Path(ref_audio), ref_text)
        # Every sentence of every text in one queue, so short texts (between pauses) still fill a batch
        styles = styles or [""] * len(texts)
        pieces = [(k, p) for k, t in enumerate(texts) for p in split_text(t)]
        out: list[list[np.ndarray]] = [[] for _ in texts]
        sr = 24_000
        n = self.batch_size()
        for i in range(0, len(pieces), n):  # small batches: faster on a GPU, bounded memory
            batch = [p for _, p in pieces[i:i + n]]
            wavs, sr = self._generate(batch, [styles[k] for k, _ in pieces[i:i + n]], prompt, temperature)
            for (k, _), w in zip(pieces[i:i + n], wavs):
                out[k] += [np.asarray(w, dtype=np.float32).reshape(-1), np.zeros(int(0.25 * sr), np.float32)]
        self.sample_rate = int(sr)
        return [np.concatenate(o[:-1]) if o else np.zeros(0, np.float32) for o in out]


class FakeEngine(BaseEngine):
    """Beeps instead of speech. VS_ENGINE=fake: fast tests and UI work without the model."""

    key = "vieneu"
    name = "Fake (test)"
    sample_rate = 24_000

    def __init__(self, key: str = "vieneu", presets: bool = True) -> None:
        super().__init__()
        self.key = key
        self.name = f"Fake {key} (test)"
        self.supports_presets = self.supports_trained = presets
        self.seen: list[dict] = []
        self.supports_style = not presets  # like Qwen3
        if not presets:  # stands in for Qwen3: sentences per batch, with 3 as this "machine's" recommendation
            self.batch: Optional[int] = None
            self.batch_recommended = lambda: 3
            self.batch_size = lambda: self.batch or 3

    def info(self) -> dict:
        out = super().info()
        if hasattr(self, "batch"):
            out["batch"] = {"value": self.batch_size(), "recommended": self.batch_recommended(),
                            "max": QWEN_MAX_BATCH, "custom": self.batch is not None}
        return out

    def _load(self) -> None:
        self.device = "CPU · test"

    def presets(self) -> list[dict]:
        if not self.supports_presets:
            return []
        return [
            {"id": "preset:Hải Đăng", "name": "Hải Đăng", "desc": "Nam · Bắc · Phong cách tự nhiên", "kind": "preset", "featured": True},
            {"id": "preset:Trúc Ly", "name": "Trúc Ly", "desc": "Nữ · Bắc · Phong cách tự nhiên", "kind": "preset", "featured": True},
        ]

    def can_use_trained(self) -> bool:
        return True

    def _synthesize_trained(self, text, trained, temperature):
        return self._synthesize(text, None, None, None, temperature)

    def _synthesize_parts(self, texts, preset, ref_audio, ref_text, temperature, styles=None):
        out = super()._synthesize_parts(texts, preset, ref_audio, ref_text, temperature)
        for seen, style in zip(self.seen[-len(texts):], styles or [""] * len(texts)):
            seen["style"] = style
        return out

    def _synthesize(self, text, preset, ref_audio, ref_text, temperature):
        self.seen.append({"text": text, "preset": preset, "ref_audio": ref_audio, "ref_text": ref_text})
        dur = max(1.0, len(text) / 14)
        t = np.arange(int(dur * self.sample_rate)) / self.sample_rate
        env = np.abs(np.sin(np.pi * t * 2.5)) ** 2
        return (0.2 * env * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def make_engines(kind: str) -> dict[str, BaseEngine]:
    if kind == "fake":
        return {"vieneu": FakeEngine("vieneu"), "qwen": FakeEngine("qwen", presets=False)}
    return {"vieneu": VieNeuEngine(), "qwen": QwenEngine()}


def make_engine(kind: str) -> BaseEngine:
    return make_engines(kind)["vieneu"]
