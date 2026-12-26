"""Training data for the "Phòng thu giọng" page.

Two ways in: record sentence by sentence in the browser, or import long recordings that are
cut into 3-15 s clips and transcribed offline with faster-whisper.

Layout on disk (what voice-studio-train reads):
    data/dataset/metadata.csv   file_name|text   (clips with audio, text and "use" ticked)
    data/dataset/raw_audio/     the clips
    data/dataset/studio.json    the studio's own list: sentences not yet recorded, review flags, ...
"""
from __future__ import annotations

import difflib
import gc
import json
import logging
import os
import queue
import re
import secrets
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import soundfile as sf

log = logging.getLogger("voice_studio.dataset")

MIN_CLIP, MAX_CLIP = 3.0, 15.0
MAX_TEXT = 500
IMPORT_SR = 48_000
VI_RE = re.compile(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", re.I)
ITEM_RE = re.compile(r"^c_[0-9a-f]{12}$")
SENT_END = (".", "!", "?", "…", "。")
SOFT_END = (",", ";", ":", "—", "–")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def lang_of(text: str) -> str:
    return "vi" if VI_RE.search(text) else "en"


def trim_silence(wav: np.ndarray, sr: int, margin: float = 0.2) -> np.ndarray:
    """Cut the silence before and after speech in a browser recording (keeps `margin` seconds)."""
    if len(wav) == 0:
        return wav
    hop = max(1, int(0.02 * sr))
    n = len(wav) // hop
    if n < 3:
        return wav
    rms = np.sqrt(np.mean(wav[: n * hop].reshape(n, hop) ** 2, axis=1))
    floor = max(float(rms.max()) * 10 ** (-35 / 20), 1e-4)  # 35 dB under the loudest frame
    loud = np.nonzero(rms > floor)[0]
    if len(loud) == 0:
        return wav
    a = max(0, loud[0] * hop - int(margin * sr))
    b = min(len(wav), (loud[-1] + 1) * hop + int(margin * sr))
    return wav[a:b]


def level_note(wav: np.ndarray) -> str:
    peak = float(np.max(np.abs(wav))) if len(wav) else 0.0
    if peak >= 0.995:
        return "Bị rè vì thu quá to: để micro xa hơn hoặc giảm độ nhạy micro"
    if peak < 0.06:
        return "Âm lượng hơi nhỏ: nói gần micro hơn"
    return ""


class Dataset:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.audio = root / "raw_audio"
        self.file = root / "studio.json"
        self.lock = threading.RLock()
        self._items: Optional[list[dict]] = None

    # ---------- storage ----------
    def _load(self) -> list[dict]:
        if self._items is None:
            items: list[dict] = []
            if self.file.exists():
                try:
                    items = json.loads(self.file.read_text(encoding="utf-8")).get("items", [])
                except (json.JSONDecodeError, AttributeError):
                    log.warning("studio.json is broken, starting from metadata.csv")
                    items = self._adopt_metadata()
            elif (self.root / "metadata.csv").exists():
                items = self._adopt_metadata()
            self._items = items
        return self._items

    def _adopt_metadata(self) -> list[dict]:
        """A dataset made by hand before the studio existed: take its clips over."""
        out = []
        for line in (self.root / "metadata.csv").read_text(encoding="utf-8-sig").splitlines():
            parts = line.split("|")
            if len(parts) < 2 or parts[0].strip().lower() == "file_name":
                continue
            name, text = parts[0].strip(), parts[1].strip()
            p = self.audio / name
            if Path(name).name != name or not p.exists():
                continue
            try:
                dur = round(sf.info(str(p)).duration, 2)
            except Exception:
                continue
            out.append(self._new_item(text, "csv", file=name, duration=dur))
        return out

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        items = self._load()
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)
        lines = [f"{it['file']}|{it['text']}" for it in items if it.get("file") and it.get("use") and it["text"]]
        meta = self.root / "metadata.csv"
        tmp = meta.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        tmp.replace(meta)

    @staticmethod
    def _new_item(text: str, source: str, **kw) -> dict:
        return {"id": new_id("c"), "text": text, "file": None, "duration": None, "source": source,
                "origin": "", "review": "", "use": True, "created": time.time(), **kw}

    def _get(self, iid: str) -> dict:
        if ITEM_RE.match(iid):
            for it in self._load():
                if it["id"] == iid:
                    return it
        raise KeyError(iid)

    # ---------- queries ----------
    def items(self) -> list[dict]:
        with self.lock:
            return [{**it, "lang": lang_of(it["text"])} for it in self._load()]

    def summary(self) -> dict:
        with self.lock:
            items = self._load()
            used = [it for it in items if it.get("file") and it.get("use")]
            return {
                "total": len(items), "clips": sum(1 for it in items if it.get("file")), "used": len(used),
                "minutes": round(sum(it["duration"] or 0 for it in used) / 60, 2),
                "vi_minutes": round(sum(it["duration"] or 0 for it in used if lang_of(it["text"]) == "vi") / 60, 2),
                "en_minutes": round(sum(it["duration"] or 0 for it in used if lang_of(it["text"]) == "en") / 60, 2),
                "pending": sum(1 for it in items if not it.get("file")),
                "review": sum(1 for it in items if it.get("review") and it.get("use")),
            }

    def audio_path(self, iid: str) -> Path:
        with self.lock:
            it = self._get(iid)
            if not it.get("file"):
                raise KeyError(iid)
            return self.audio / it["file"]

    # ---------- changes ----------
    def add_texts(self, texts: list[str]) -> list[dict]:
        with self.lock:
            items = self._load()
            new = [self._new_item(t.strip()[:MAX_TEXT], "typed") for t in texts if t.strip()]
            items.extend(new)
            self._save()
            return new

    def update(self, iid: str, text: Optional[str] = None, use: Optional[bool] = None) -> dict:
        with self.lock:
            it = self._get(iid)
            if text is not None:
                if not text.strip():
                    raise ValueError("Câu không được để trống")
                it["text"] = text.strip()[:MAX_TEXT]
                if it.get("source") != "rec":  # transcript notes are settled; a recording-level note is not
                    it["review"] = ""
            if use is not None:
                it["use"] = bool(use)
            self._save()
            return {**it, "lang": lang_of(it["text"])}

    def delete(self, iid: str) -> None:
        with self.lock:
            it = self._get(iid)
            self._items = [x for x in self._load() if x["id"] != iid]
            if it.get("file"):
                (self.audio / it["file"]).unlink(missing_ok=True)
            self._save()

    def set_recording(self, iid: str, wav: np.ndarray, sr: int) -> dict:
        """A take recorded in the browser for one sentence (replaces an earlier take)."""
        wav = trim_silence(wav, sr)
        dur = len(wav) / sr
        if dur < MIN_CLIP:
            raise ValueError(f"Bản thu chỉ có {dur:.1f} giây tiếng nói. Mỗi câu cần 3–15 giây: đọc câu dài hơn.")
        if dur > MAX_CLIP:
            raise ValueError(f"Bản thu dài {dur:.1f} giây. Mỗi câu tối đa 15 giây: tách câu này làm hai.")
        if float(np.max(np.abs(wav))) < 0.01:
            raise ValueError("Bản thu gần như im lặng. Kiểm tra micro rồi thu lại.")
        with self.lock:
            it = self._get(iid)
            self.audio.mkdir(parents=True, exist_ok=True)
            old = it.get("file")
            name = f"{iid}.wav"
            sf.write(self.audio / name, wav, sr, subtype="PCM_16")
            if old and old != name:
                (self.audio / old).unlink(missing_ok=True)
            it.update(file=name, duration=round(dur, 2), source="rec", review=level_note(wav))
            self._save()
            return {**it, "lang": lang_of(it["text"])}

    def add_clip(self, text: str, wav: np.ndarray, sr: int, origin: str, review: str = "") -> dict:
        with self.lock:
            it = self._new_item(text, "import", origin=origin, review=review)
            self.audio.mkdir(parents=True, exist_ok=True)
            name = f"{it['id']}.wav"
            sf.write(self.audio / name, wav, sr, subtype="PCM_16")
            it.update(file=name, duration=round(len(wav) / sr, 2))
            self._load().append(it)
            self._save()
            return it


# ---------- cutting long recordings ----------
@dataclass
class Word:
    start: float
    end: float
    text: str
    prob: float = 1.0


def segment_words(words: list[Word], total: float, min_len: float = MIN_CLIP,
                  max_len: float = MAX_CLIP) -> list[tuple[float, float, list[Word]]]:
    """Group word timestamps into clips of min_len..max_len seconds that end where the speaker
    pauses: at a sentence end if possible, else at a comma or a breath. Returns (start, end, words)
    with a little padding so no syllable is clipped."""
    groups: list[list[Word]] = []
    cur: list[Word] = []
    limit = max_len - 0.8  # room for padding
    for i, w in enumerate(words):
        if cur and (w.start - cur[-1].end > 1.0 or w.end - cur[0].start > limit):
            groups.append(cur)
            cur = []
        cur.append(w)
        dur = w.end - cur[0].start
        gap = words[i + 1].start - w.end if i + 1 < len(words) else 9.0
        t = w.text.strip()
        if dur >= min_len and (t.endswith(SENT_END) or (dur >= 6 and (t.endswith(SOFT_END) or gap > 0.4))):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    merged: list[list[Word]] = []
    for g in groups:  # a short piece joins the one before it when that still fits
        if merged and g[-1].end - g[0].start < min_len:
            prev = merged[-1]
            if g[0].start - prev[-1].end <= 1.0 and g[-1].end - prev[0].start <= limit:
                prev.extend(g)
                continue
        merged.append(g)

    out = []
    for k, g in enumerate(merged):
        lo = merged[k - 1][-1].end + 0.02 if k else 0.0
        hi = merged[k + 1][0].start - 0.02 if k + 1 < len(merged) else total
        a = max(lo, g[0].start - 0.15, 0.0)
        b = min(hi, g[-1].end + 0.3, total)
        if min_len <= b - a <= max_len:
            out.append((a, b, g))
    return out


def clip_text(words: list[Word]) -> str:
    return re.sub(r"\s+", " ", "".join(w.text for w in words)).strip()


def review_note(words: list[Word], text: str) -> str:
    if re.search(r"\d", text):
        return "Có chữ số: sửa thành chữ đúng như đã đọc (ví dụ 25 → hai mươi lăm)"
    unsure = [w.text.strip() for w in words if w.prob < 0.4]
    if unsure:
        return "Có từ nghe chưa rõ (" + ", ".join(unsure[:3]) + "): nghe lại và sửa chữ nếu sai"
    if words and sum(w.prob for w in words) / len(words) < 0.75:
        return "Nhận dạng chưa chắc chắn: nghe lại và sửa chữ nếu sai"
    return ""


# ---------- speech recognition ----------
def _add_cuda_dll_dirs() -> None:
    """On Windows, faster-whisper's GPU path needs cuBLAS/cuDNN DLLs: PyTorch CUDA ships them."""
    if sys.platform != "win32":
        return
    try:
        spec = find_spec("torch")
        if spec and spec.origin:
            lib = Path(spec.origin).parent / "lib"
            if lib.is_dir():
                os.add_dll_directory(str(lib))
                os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


SENTENCE_END = re.compile(r"[.!?…][\"'”’)\]]*$")


def _norm_word(t: str) -> str:
    return re.sub(r"[^\w]", "", t.lower())


def typed_words(heard: list[Word], typed: str) -> list[Word]:
    """The typed transcript of a clip, word by word, with the timings Whisper heard.

    A typed transcript has the punctuation that places the cut, but it may run past the audio: a
    clip longer than 15 s is trimmed, while its text is the whole recording. Qwen3 then reads the
    words it never heard first and loops on them ("...joyfully. And that's how..." at the start
    and again at the end of every take). Typed words after the last one heard are dropped, and
    speech heard after the typed text ends is kept as Whisper's words, so the cut lands before it.
    """
    toks = typed.split()
    a, b = [_norm_word(t) for t in toks], [_norm_word(w.text) for w in heard]
    match: dict[int, int] = {}
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            match[blk.a + k] = blk.b + k
    if not heard or not match:
        return heard
    last_a = max(match)
    out: list[Word] = []
    prev_end = heard[0].start
    for i in range(last_a + 1):
        if i in match:
            w = heard[match[i]]
            out.append(Word(w.start, w.end, " " + toks[i], w.prob))
            prev_end = w.end
        else:  # typed differently ("13th" / "thirteenth"): somewhere between its neighbours
            out.append(Word(prev_end, prev_end, " " + toks[i], 0.0))
    return out + heard[match[last_a] + 1:]


def quiet_point(wav: np.ndarray, sr: int, lo: float, hi: float, frame: float = 0.02) -> Optional[float]:
    """Middle of the longest quiet stretch of `wav` between `lo` and `hi` seconds.

    Whisper's word times are often 0.1-0.3 s early, so cutting halfway between two words can clip the
    end of the last one; the pause itself is where a reference should end.
    """
    n = max(1, int(frame * sr))
    a, b = max(0, int(lo * sr)), min(len(wav), int(hi * sr))
    k = (b - a) // n
    if k < 1:
        return None
    rms = np.sqrt(np.mean(wav[a:a + k * n].reshape(k, n) ** 2, axis=1))
    peak = float(np.max(np.abs(wav))) or 1.0
    best_len, best_end, run = 0, -1, 0
    for i, q in enumerate(rms < peak * 0.01):  # 40 dB under the loudest sample
        run = run + 1 if q else 0
        if run > best_len:
            best_len, best_end = run, i
    if best_len == 0:  # noisy recording: the quietest frame
        return a / sr + (int(np.argmin(rms)) + 0.5) * n / sr
    return a / sr + (best_end - best_len / 2 + 1) * n / sr


def sentence_cut(words: list[Word], min_len: float = 3.0, wav: Optional[np.ndarray] = None,
                 sr: int = 0) -> Optional[tuple[float, str]]:
    """Where to end a voice-cloning reference so that it stops after a full sentence.

    Qwen3 speaks on from the end of its reference, so a clip cut mid-sentence ("...controlled by its")
    bleeds into the first word of every piece it reads ("its. At its" comes out as "sat its").
    Returns None when the clip already ends a sentence, (seconds, text) to cut it after its last full
    sentence, or (0.0, "") when it has no full sentence of at least `min_len` seconds. With the audio
    given, the cut goes in the pause after the sentence.
    """
    if not words or SENTENCE_END.search(words[-1].text.strip()):
        return None
    ends = [i for i, w in enumerate(words) if SENTENCE_END.search(w.text.strip())]
    if not ends or words[ends[-1]].end < min_len:
        return 0.0, ""
    i = ends[-1]
    cut = (words[i].end + words[i + 1].start) / 2
    if wav is not None and sr:
        q = quiet_point(wav, sr, words[i].end - 0.1, max(words[i].end, words[i + 1].start) + 0.7)
        cut = q if q is not None else cut
    return cut, re.sub(r"\s+", " ", "".join(w.text for w in words[: i + 1])).strip()


def stray_tail(wav: np.ndarray, sr: int, after: float, gap: float = 0.15) -> Optional[float]:
    """Where to cut a clip whose last word ends around `after` seconds but which goes on with another sound.

    A recording trimmed at 15 s may stop just inside the next sentence. Whisper drops such a scrap (the
    "S" of "Since..."), but Qwen3 speaks on from it and puts that hiss in front of what it reads.
    Returns the middle of the last silence of at least `gap` seconds with sound after it, else None.
    """
    hop = max(1, sr // 100)
    n = len(wav) // hop
    if n < 10:
        return None
    rms = np.sqrt(np.mean(wav[:n * hop].reshape(n, hop) ** 2, axis=1))
    loud = rms > np.percentile(rms, 95) * 10 ** (-35 / 20)
    on = np.flatnonzero(loud)
    if not len(on):
        return None
    for a, b in zip(on[-2::-1], on[:0:-1]):  # neighbouring loud frames, from the end
        if b / 100 <= after - 0.1:
            break
        if (b - a) / 100 >= gap:
            return (a + 1 + b) / 200
    return None


class Transcriber:
    """faster-whisper, loaded on first use and unloaded when the import queue is empty."""

    def __init__(self, model_name: Optional[str] = None, cpu_only: bool = False) -> None:
        self.model_name = model_name or os.getenv("VS_ASR_MODEL", "large-v3-turbo")
        self.cpu_only = cpu_only
        self.model = None
        self.device = ""
        self._clip_lock = threading.Lock()

    def available(self) -> bool:
        return find_spec("faster_whisper") is not None

    def load(self) -> None:
        if self.model is not None:
            return
        _add_cuda_dll_dirs()
        from faster_whisper import WhisperModel

        try:
            import ctranslate2

            gpus = ctranslate2.get_cuda_device_count()
        except Exception:
            gpus = 0
        if gpus and not self.cpu_only:
            try:
                self.model = WhisperModel(self.model_name, device="cuda", compute_type="float16")
                self.device = "GPU"
                return
            except Exception as e:  # missing CUDA libraries: CPU still works, just slower
                log.warning("Whisper on GPU failed (%s), using CPU", e)
        try:
            self.model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                      cpu_threads=min(8, os.cpu_count() or 4))
        except Exception as e:
            raise RuntimeError(f"Chưa có model nhận dạng giọng nói ({self.model_name}). "
                               f"Chạy lại script cài đặt khi có mạng. Chi tiết: {e}") from e
        self.device = "CPU"

    def unload(self) -> None:
        self.model = None
        gc.collect()

    def transcribe_clip(self, path: Path) -> str:
        """Text of a short reference clip (Qwen3 clones closer when it knows what was said).
        Loads the model, transcribes, and lets it go again: this happens once per cloned voice."""
        from faster_whisper.audio import decode_audio

        with self._clip_lock:
            self.load()
            try:
                segs, _info = self.model.transcribe(decode_audio(str(path), sampling_rate=16_000), beam_size=5,
                                                    condition_on_previous_text=False)
                return re.sub(r"\s+", " ", " ".join(s.text for s in segs)).strip()
            finally:
                self.unload()

    def align(self, audio: np.ndarray, sr: int, language: Optional[str] = None) -> list[Word]:
        """Words of a clip in memory with their timings. Keeps the model: call unload() after the last one.

        Naming the language halves the time (7 s instead of 14 s a sentence on a laptop CPU)."""
        n = int(len(audio) * 16_000 / sr)
        a16 = np.interp(np.arange(n) * sr / 16_000, np.arange(len(audio)), audio).astype(np.float32)
        with self._clip_lock:
            self.load()
            segs, _info = self.model.transcribe(a16, language=language, beam_size=1,
                                                condition_on_previous_text=False, word_timestamps=True)
            return [Word(w.start, w.end, w.word, w.probability) for s in segs for w in (s.words or [])]

    def clip_words(self, path: Path) -> list[Word]:
        """Words of a short reference clip with their timings (to cut it after a full sentence)."""
        from faster_whisper.audio import decode_audio

        with self._clip_lock:
            self.load()
            try:
                segs, _info = self.model.transcribe(decode_audio(str(path), sampling_rate=16_000), beam_size=5,
                                                    condition_on_previous_text=False, word_timestamps=True)
                return [Word(w.start, w.end, w.word, w.probability) for s in segs for w in (s.words or [])]
            finally:
                self.unload()

    def run(self, path: Path, progress: Callable[[float, float], None]) -> tuple[np.ndarray, int, list[Word]]:
        from faster_whisper.audio import decode_audio

        self.load()
        try:
            a16 = decode_audio(str(path), sampling_rate=16_000)
            full = decode_audio(str(path), sampling_rate=IMPORT_SR)
        except Exception as e:
            raise ValueError(f"Không đọc được file âm thanh này ({e}).") from e
        total = len(a16) / 16_000
        progress(0.0, total)
        segs, _info = self.model.transcribe(a16, word_timestamps=True, vad_filter=True, multilingual=True,
                                            beam_size=5, condition_on_previous_text=False)
        words: list[Word] = []
        for s in segs:
            words.extend(Word(w.start, w.end, w.word, w.probability) for w in (s.words or []))
            progress(min(s.end, total), total)
        return full, IMPORT_SR, words


class FakeTranscriber(Transcriber):
    """VS_ENGINE=fake: a 'word' every 0.4 s and a sentence every 10 words, for tests and UI work."""

    def __init__(self) -> None:
        super().__init__("fake")
        self.device = "test"

    def available(self) -> bool:
        return True

    def transcribe_clip(self, path: Path) -> str:
        return "Lời mẫu nhận dạng tự động."

    def align(self, audio: np.ndarray, sr: int, language: Optional[str] = None) -> list[Word]:
        return []

    def clip_words(self, path: Path) -> list[Word]:
        return [Word(0.5 * i, 0.5 * i + 0.4, " " + w) for i, w in enumerate(self.transcribe_clip(path).split())]

    def run(self, path, progress):
        try:
            wav, sr = sf.read(str(path), dtype="float32", always_2d=False)
        except Exception as e:
            raise ValueError(f"Không đọc được file âm thanh này ({e}).") from e
        if wav.ndim > 1:
            wav = wav.mean(axis=1)
        total = len(wav) / sr
        words, t, i = [], 0.2, 0
        while t + 0.3 < total:
            i += 1
            words.append(Word(t, t + 0.3, (" từ" if i % 10 else " cuối.") if i % 23 else " 25", 0.9))
            t += 0.4
        progress(total, total)
        return wav, sr, words


# ---------- import queue ----------
class Importer:
    def __init__(self, ds: Dataset, asr: Transcriber) -> None:
        self.ds, self.asr = ds, asr
        self.inbox = ds.root / "imports"
        self.jobs: dict[str, dict] = {}
        self._q: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def list(self) -> list[dict]:
        with self._lock:
            return sorted((dict(j) for j in self.jobs.values()), key=lambda j: j["created"], reverse=True)

    def busy(self) -> bool:
        with self._lock:
            return any(j["state"] in ("queued", "running") for j in self.jobs.values())

    def submit(self, src, filename: str) -> dict:
        self.inbox.mkdir(parents=True, exist_ok=True)
        jid = new_id("j")
        suffix = re.sub(r"[^a-zA-Z0-9.]", "", Path(filename).suffix)[:8] or ".bin"
        path = self.inbox / f"{jid}{suffix}"
        with path.open("wb") as f:
            shutil.copyfileobj(src, f, 1 << 20)
        job = {"id": jid, "origin": Path(filename).name[:120], "state": "queued", "progress": 0.0, "done_sec": 0.0,
               "total_sec": 0.0, "added": 0, "dropped": 0, "minutes": 0.0, "error": "", "device": "",
               "created": time.time(), "path": str(path)}
        with self._lock:
            self.jobs[jid] = job
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._worker, daemon=True, name="dataset-import")
                self._thread.start()
        self._q.put(jid)
        return self.public(job)

    @staticmethod
    def public(job: dict) -> dict:
        return {k: v for k, v in job.items() if k != "path"}

    def _set(self, jid: str, **kw) -> None:
        with self._lock:
            self.jobs[jid].update(kw)

    def _worker(self) -> None:
        while True:
            try:
                jid = self._q.get(timeout=30)
            except queue.Empty:
                self.asr.unload()  # give the memory back to the TTS model
                with self._lock:
                    if self._q.empty():
                        self._thread = None
                        return
                continue
            job = self.jobs[jid]
            path = Path(job["path"])
            try:
                self._set(jid, state="running")

                def progress(done: float, total: float) -> None:
                    self._set(jid, done_sec=round(done, 1), total_sec=round(total, 1),
                              progress=round(done / total, 3) if total else 0.0, device=self.asr.device)

                wav, sr, words = self.asr.run(path, progress)
                total = len(wav) / sr
                clips = segment_words(words, total)
                added, secs = 0, 0.0
                for a, b, ws in clips:
                    text = clip_text(ws)
                    if not text:
                        continue
                    self.ds.add_clip(text, wav[int(a * sr): int(b * sr)], sr, job["origin"], review_note(ws, text))
                    added += 1
                    secs += b - a
                if not added:
                    raise ValueError("Không tìm thấy đoạn nói nào dùng được (cần giọng nói rõ, 3–15 giây mỗi câu).")
                self._set(jid, state="done", progress=1.0, added=added, minutes=round(secs / 60, 1),
                          dropped=max(0, len(words) - sum(len(ws) for _a, _b, ws in clips)))
            except Exception as e:
                log.exception("Import %s failed", job["origin"])
                self._set(jid, state="error", error=str(e))
            finally:
                path.unlink(missing_ok=True)
