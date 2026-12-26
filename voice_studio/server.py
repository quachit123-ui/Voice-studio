"""Voice Studio server: FastAPI app serving the web UI and the text-to-speech API."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, prosody, sysinfo
from .dataset import Dataset, lang_of, FakeTranscriber, Importer, Transcriber, sentence_cut, stray_tail, typed_words
from .jobs import CHUNK_PIECES, Job, Jobs
from .music import SONG_ID, FakeWorker, Music, Song, guess_duration
from .singers import FakeRunner, Singers
from .engine import GEN_LOCK, QWEN_MAX_BATCH, BaseEngine, FakeEngine, cuda_available, cuda_vram_gb, make_engines

log = logging.getLogger("voice_studio")
WEB_DIR = Path(__file__).parent / "web"
SHORT_TEXT = 3000  # one request, /api/tts
MAX_TEXT = 30000  # a background job, /api/jobs
MIN_REF_SEC, MAX_REF_SEC = 2.0, 15.0
QWEN_REF_V = 4  # version of the rule that makes ref_qwen.wav; voices made by an older one are redone
ID_RE = re.compile(r"^[a-z]_[0-9a-f]{12}$")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def token_for(password: str) -> str:
    return hmac.new(password.encode(), b"voice-studio-v1", hashlib.sha256).hexdigest()


class Store:
    """Voices and history on disk: data/voices/<id>/{ref.wav,meta.json}, data/history/<id>.wav + history.json."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.voices = root / "voices"
        self.hist_dir = root / "history"
        self.voices.mkdir(parents=True, exist_ok=True)
        self.hist_dir.mkdir(parents=True, exist_ok=True)
        self.hist_file = root / "history.json"
        self._lock = threading.Lock()

    # voices
    def list_voices(self) -> list[dict]:
        out = []
        for d in self.voices.iterdir():
            meta = d / "meta.json"
            if d.is_dir() and ID_RE.match(d.name) and meta.exists() and (d / "ref.wav").exists():
                try:
                    out.append(json.loads(meta.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    log.warning("Skipping voice with broken meta: %s", d)
        return sorted(out, key=lambda v: v.get("created", 0), reverse=True)

    def voice_dir(self, vid: str) -> Path:
        if not ID_RE.match(vid):
            raise HTTPException(404, "Không tìm thấy giọng")
        d = self.voices / vid
        if not (d / "ref.wav").exists():
            raise HTTPException(404, "Không tìm thấy giọng")
        return d

    # history
    def history(self) -> list[dict]:
        with self._lock:
            if not self.hist_file.exists():
                return []
            try:
                return json.loads(self.hist_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return []

    def _write_history(self, items: list[dict]) -> None:
        tmp = self.hist_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.hist_file)

    def add_history(self, entry: dict) -> None:
        items = self.history()
        with self._lock:
            items.insert(0, entry)
            self._write_history(items)

    def delete_history(self, hid: str) -> None:
        items = self.history()
        with self._lock:
            self._write_history([h for h in items if h["id"] != hid])
        (self.hist_dir / f"{hid}.wav").unlink(missing_ok=True)


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=SHORT_TEXT)
    voice_id: str
    engine: str = Field(default="vieneu", pattern="^[a-z0-9]{1,20}$")
    temperature: float = Field(default=0.8, ge=0.3, le=1.2)
    speed: float = Field(default=1.0, ge=prosody.MIN_SPEED, le=prosody.MAX_SPEED)


class SpeedRequest(BaseModel):
    speed: float = Field(ge=prosody.MIN_SPEED, le=prosody.MAX_SPEED)


class BatchRequest(BaseModel):
    value: Optional[int] = Field(default=None, ge=1, le=QWEN_MAX_BATCH)


class JobRequest(TTSRequest):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class SongRequest(BaseModel):
    title: str = Field(default="", max_length=80)
    caption: str = Field(default="", max_length=500)
    lyrics: str = Field(default="", max_length=4000)
    instrumental: bool = False
    language: str = Field(default="vi", pattern="^[a-z]{2,3}$|^unknown$")
    duration: int = Field(default=0, ge=0, le=300)  # 0: from the lyrics
    bpm: Optional[int] = Field(default=None, ge=40, le=220)
    keyscale: str = Field(default="", max_length=20)
    seed: int = Field(default=-1, ge=-1, le=2**31 - 1)
    lm: bool = False
    singer: str = Field(default="", pattern=r"^$|^g_[0-9a-f]{12}$")
    pitch: int = Field(default=0, ge=-12, le=12)


class RevoiceRequest(BaseModel):
    singer: str = Field(pattern=r"^g_[0-9a-f]{12}$")
    pitch: int = Field(default=0, ge=-12, le=12)


class LoginRequest(BaseModel):
    password: str


class TextsRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=2000)


class ItemUpdate(BaseModel):
    text: Optional[str] = Field(default=None, max_length=500)
    use: Optional[bool] = None


def read_ref_clip(data: bytes) -> tuple[np.ndarray, int]:
    try:
        wav, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    except Exception:
        raise HTTPException(400, "Không đọc được file âm thanh. Hãy dùng WAV, FLAC hoặc OGG.")
    if wav.ndim > 1:
        wav = wav.mean(axis=1)
    dur = len(wav) / sr
    if dur < MIN_REF_SEC:
        raise HTTPException(400, f"Giọng mẫu quá ngắn ({dur:.1f} giây). Cần ít nhất 3 giây.")
    if dur > MAX_REF_SEC:
        wav = wav[: int(MAX_REF_SEC * sr)]
    peak = float(np.max(np.abs(wav))) if len(wav) else 0.0
    if peak < 0.01:
        raise HTTPException(400, "Giọng mẫu gần như im lặng. Hãy thu lại gần micro hơn.")
    return wav, sr


def create_app(data_dir: Path, password: Optional[str] = None, engine: Optional[BaseEngine] = None,
               transcriber: Optional[Transcriber] = None, engines: Optional[dict[str, BaseEngine]] = None) -> FastAPI:
    store = Store(data_dir)
    if engines is None:
        if isinstance(engine, FakeEngine):
            engines = {"vieneu": engine, "qwen": FakeEngine("qwen", presets=False)}
        elif engine is not None:
            engines = {engine.key: engine}
        else:
            engines = make_engines(os.getenv("VS_ENGINE", "vieneu"))
    eng = engines.get("vieneu") or next(iter(engines.values()))  # loads at start; others when picked
    for e in engines.values():
        e.data_dir = data_dir
    fake = isinstance(eng, FakeEngine)

    # Machine settings picked in the page (sentences per batch per engine), kept across restarts.
    settings_f = data_dir / "settings.json"
    try:
        settings = json.loads(settings_f.read_text(encoding="utf-8")) if settings_f.exists() else {}
    except json.JSONDecodeError:
        settings = {}
    for key, n in (settings.get("batch") or {}).items():
        if key in engines and hasattr(engines[key], "batch") and isinstance(n, int):
            engines[key].batch = max(1, min(n, QWEN_MAX_BATCH))
    ds = Dataset(data_dir / "dataset")
    asr = transcriber or (FakeTranscriber() if fake else Transcriber())
    ref_asr = asr if fake or transcriber else Transcriber(cpu_only=True)  # short clips: CPU, leaves the GPU to TTS
    importer = Importer(ds, asr)

    def get_engine(key: str) -> BaseEngine:
        if key not in engines:
            raise HTTPException(404, "Không có mô hình này")
        return engines[key]

    def activate(e: BaseEngine) -> None:
        """Start loading `e`. On a small GPU, first unload the other models living there."""
        if singers.training:
            raise HTTPException(409, "Card đồ hoạ đang bận học giọng hát (trang Làm bài hát). "
                                     "Tạo giọng dùng lại được khi học xong.")
        if not fake and cuda_available() and cuda_vram_gb() < 10:
            busy = {j.req.engine for j in jobs.list() if j.state == "running"}
            if busy and e.key not in busy:
                return  # a job is reading with the other model: do not pull it from under the job
            for other in engines.values():
                if other is not e and other.on_gpu():
                    other.unload()
            music.release()  # ACE-Step gives the GPU back (after the song it is making, if any)
        e.start()

    qwen_ref_lock = threading.Lock()

    def qwen_ref(vid: str, d: Path) -> tuple[Path, Optional[str]]:
        """Reference clip and transcript for Qwen3, worked out once per voice and kept in meta.json.

        Transcribes the clip when no text was typed. A clip that stops mid-sentence is cut after its
        last full sentence into ref_qwen.wav (see sentence_cut); with no full sentence in it, Qwen3
        clones from the voice alone, without a transcript.
        """
        meta_f = d / "meta.json"
        meta = json.loads(meta_f.read_text(encoding="utf-8"))
        stale = lambda m: m.get("qwen_ref_v") != QWEN_REF_V  # worked out by an older rule: redo once
        if stale(meta) and ref_asr.available():
            with qwen_ref_lock:
                meta = json.loads(meta_f.read_text(encoding="utf-8"))
                if stale(meta):
                    try:
                        words = ref_asr.clip_words(d / "ref.wav")
                    except Exception as e:
                        log.warning("Could not transcribe the reference of %s: %s", vid, e)
                        words = None
                    if words is not None:
                        typed = (meta.get("ref_text") or "").strip()
                        heard = re.sub(r"\s+", " ", "".join(w.text for w in words)).strip()
                        wav, sr = sf.read(str(d / "ref.wav"), dtype="float32")
                        if wav.ndim > 1:
                            wav = wav.mean(axis=1)
                        # A typed text is checked against what is heard: it may go on past the clip.
                        spoken = typed_words(words, typed) if typed else words
                        cut = sentence_cut(spoken, wav=wav, sr=sr)
                        meta["qwen_ref_v"] = QWEN_REF_V
                        if cut is None:  # the clip ends a sentence: all of it, with only the words it has
                            text = re.sub(r"\s+", " ", "".join(w.text for w in spoken)).strip()
                            if spoken is words and typed:  # nothing typed was heard: trust the person
                                text = typed
                            meta["qwen_ref"], meta["qwen_ref_text"] = "ref.wav", text
                            tail = stray_tail(wav, sr, words[-1].end) if words else None
                            if tail is not None and spoken is words and typed:
                                tail = None  # the text may well cover that sound
                            if tail is not None:
                                sf.write(d / "ref_qwen.wav", wav[: int(tail * sr)], sr, subtype="PCM_16")
                                meta["qwen_ref"] = "ref_qwen.wav"
                                log.info("Reference of %s: stray sound after its last word cut (%.1fs)", vid, tail)
                        elif cut[0] > 0:
                            sf.write(d / "ref_qwen.wav", wav[: int(cut[0] * sr)], sr, subtype="PCM_16")
                            meta["qwen_ref"], meta["qwen_ref_text"] = "ref_qwen.wav", cut[1]
                            log.info("Reference of %s cut to its last full sentence (%.1fs)", vid, cut[0])
                        else:
                            meta["qwen_ref"], meta["qwen_ref_text"] = "ref.wav", ""
                        if heard and not typed:
                            meta["ref_text"] = heard[:500]
                        meta_f.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        if "qwen_ref" in meta:
            return d / meta["qwen_ref"], meta.get("qwen_ref_text") or None
        return d / "ref.wav", meta.get("ref_text") or None
    token = token_for(password) if password else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        eng.start()
        yield

    app = FastAPI(title="Voice Studio", version=__version__, lifespan=lifespan)
    # Another of your machines (e.g. the Mac) may call this one's API from its own page.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def revalidate_pages(request: Request, call_next):
        """The page files change with each update: make the browser check them (ETag) instead of using an old copy."""
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    def auth(request: Request) -> None:
        if token is None:
            return
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or request.query_params.get("token", "")
        if not hmac.compare_digest(given, token):
            raise HTTPException(401, "Cần đăng nhập")

    @app.get("/api/status")
    def status() -> dict:
        return {
            "app": "voice-studio", "version": __version__, "engine": eng.name, "device": eng.device,
            "state": eng.state, "error": eng.error, "queue": sum(x.queue_length() for x in engines.values()),
            "engines": [e.info() for e in engines.values()],
            "auth_required": token is not None, "host": socket.gethostname(), "max_text": MAX_TEXT,
        }

    @app.get("/api/system", dependencies=[Depends(auth)])
    def system() -> dict:
        """CPU, RAM and GPU load of this machine, for the meter panel."""
        return sysinfo.snapshot()

    @app.post("/api/login")
    def login(body: LoginRequest) -> dict:
        if token is None:
            return {"token": ""}
        if not hmac.compare_digest(token_for(body.password), token):
            time.sleep(0.5)
            raise HTTPException(401, "Sai mật khẩu")
        return {"token": token}

    @app.post("/api/engines/{key}/activate", dependencies=[Depends(auth)])
    def engine_activate(key: str) -> dict:
        e = get_engine(key)
        activate(e)
        return e.info()

    @app.post("/api/engines/{key}/batch", dependencies=[Depends(auth)])
    def engine_batch(key: str, body: BatchRequest) -> dict:
        """Sentences read together. null = back to the number recommended for this machine."""
        e = get_engine(key)
        if not hasattr(e, "batch"):
            raise HTTPException(400, f"{e.name} không có tuỳ chọn này")
        e.batch = body.value
        settings.setdefault("batch", {})
        if body.value is None:
            settings["batch"].pop(key, None)
        else:
            settings["batch"][key] = body.value
        settings_f.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
        return e.info()

    @app.get("/api/voices", dependencies=[Depends(auth)])
    def voices() -> dict:
        trained = [{k: v for k, v in t.items() if k != "path"} for t in eng.trained()]
        return {"presets": eng.presets(), "custom": store.list_voices(), "trained": trained}

    @app.post("/api/voices", dependencies=[Depends(auth)])
    def add_voice(name: str = Form(..., min_length=1, max_length=60), file: UploadFile = File(...),
                  ref_text: str = Form("", max_length=500),
                  engine: str = Form("vieneu", pattern="^[a-z0-9]{1,20}$")) -> dict:
        target = get_engine(engine)
        wav, sr = read_ref_clip(file.file.read())
        vid = new_id("v")
        d = store.voices / vid
        d.mkdir(parents=True)
        sf.write(d / "ref.wav", wav, sr, subtype="PCM_16")
        try:
            target.enroll(d / "ref.wav")
        except Exception as e:
            for f in d.iterdir():
                f.unlink()
            d.rmdir()
            raise HTTPException(400, f"Không phân tích được giọng mẫu: {e}")
        meta = {"id": vid, "name": name.strip(), "kind": "custom", "duration": round(len(wav) / sr, 1),
                "created": time.time(), "source": socket.gethostname(), "engine": target.key}
        if ref_text.strip():
            meta["ref_text"] = ref_text.strip()
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        if not meta.get("ref_text") and not target.supports_presets:  # Qwen3: in the background
            threading.Thread(target=qwen_ref, args=(vid, d), daemon=True).start()
        return meta

    @app.delete("/api/voices/{vid}", dependencies=[Depends(auth)])
    def delete_voice(vid: str) -> dict:
        d = store.voice_dir(vid)
        for f in d.iterdir():
            f.unlink()
        d.rmdir()
        return {"ok": True}

    @app.get("/api/voices/{vid}/sample", dependencies=[Depends(auth)])
    def voice_sample(vid: str) -> FileResponse:
        return FileResponse(store.voice_dir(vid) / "ref.wav", media_type="audio/wav")

    @app.get("/api/voices/{vid}/export", dependencies=[Depends(auth)])
    def export_voice(vid: str) -> Response:
        d = store.voice_dir(vid)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(d / "ref.wav", "ref.wav")
            z.write(d / "meta.json", "meta.json")
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{vid}.zip"'})

    @app.post("/api/voices/import", dependencies=[Depends(auth)])
    def import_voice(file: UploadFile = File(...)) -> dict:
        try:
            with zipfile.ZipFile(io.BytesIO(file.file.read())) as z:
                meta = json.loads(z.read("meta.json").decode("utf-8"))
                ref = z.read("ref.wav")
        except Exception:
            raise HTTPException(400, "File giọng không hợp lệ")
        vid = str(meta.get("id", ""))
        if not ID_RE.match(vid):
            raise HTTPException(400, "File giọng không hợp lệ")
        d = store.voices / vid
        if (d / "ref.wav").exists():
            return {**meta, "imported": False}
        wav, sr = read_ref_clip(ref)
        d.mkdir(parents=True, exist_ok=True)
        sf.write(d / "ref.wav", wav, sr, subtype="PCM_16")
        clean = {k: meta[k] for k in ("id", "name", "duration", "created", "source", "ref_text", "engine") if k in meta}
        clean.update(kind="custom", name=str(clean.get("name", "Giọng nhập"))[:60])
        (d / "meta.json").write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
        return {**clean, "imported": True}

    def resolve_voice(body: TTSRequest | JobRequest, e: BaseEngine) -> dict:
        """The engine arguments for a voice id: preset, cloned reference (+ transcript), or trained voice."""
        v = {"preset": None, "ref_audio": None, "ref_text": None, "trained": None, "name": body.voice_id}
        if body.voice_id.startswith("trained:"):
            v["trained"] = next((t for t in eng.trained() if t["id"] == body.voice_id), None)
            if v["trained"] is None:
                raise HTTPException(404, "Không tìm thấy giọng đã train")
            v["name"] = v["trained"]["name"]
        elif body.voice_id.startswith("preset:"):
            v["preset"] = v["name"] = body.voice_id.split(":", 1)[1]
        else:
            d = store.voice_dir(body.voice_id)
            v["ref_audio"] = d / "ref.wav"
            v["name"] = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("name", body.voice_id)
            if not e.supports_presets:  # Qwen3 clones closer with the reference transcript
                v["ref_audio"], v["ref_text"] = qwen_ref(body.voice_id, d)
        return v

    def save_take(text: str, voice_id: str, voice_name: str, e: BaseEngine, audio: np.ndarray, sr: int,
                  took: float, speed: float = 1.0) -> dict:
        hid = new_id("h")
        sf.write(store.hist_dir / f"{hid}.wav", audio, sr, subtype="PCM_16")
        entry = {"id": hid, "text": text, "voice_id": voice_id, "voice": voice_name,
                 "lang": lang_of(text), "duration": round(len(audio) / sr, 2),
                 "took": round(took, 2), "engine": e.name, "engine_id": e.key, "device": e.device, "created": time.time(),
                 "speed": speed}
        store.add_history(entry)
        return entry

    def speak(e: BaseEngine, text: str, v: dict, temperature: float, speed: float = 1.0) -> np.ndarray:
        """Read text in a voice; prosody tags ([pause], [slow], [emotion:…]…) are acted out, never read aloud."""
        kw = dict(preset=v["preset"], ref_audio=v["ref_audio"], ref_text=v["ref_text"], trained=v["trained"],
                  temperature=temperature)
        if prosody.has_tags(text):
            return prosody.render(text, lambda parts, styles: e.synthesize_parts(parts, styles=styles, **kw),
                                  lambda: e.sample_rate, speed,
                                  (lambda a, sr: ref_asr.align(a, sr, lang_of(text))) if ref_asr.available() else None)
        audio = e.synthesize(text, **kw)
        return prosody.stretch(audio, e.sample_rate, speed)

    @app.post("/api/tts", dependencies=[Depends(auth)])
    def tts(body: TTSRequest) -> dict:
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "Văn bản trống")
        e = get_engine(body.engine)
        v = resolve_voice(body, e)
        activate(e)  # loads it if needed; on a 6 GB GPU also frees the other model
        t = time.time()
        try:
            audio = speak(e, text, v, body.temperature, body.speed)
        except RuntimeError as e:
            raise HTTPException(503, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        finally:
            ref_asr.unload()  # loaded only if a tag sat inside a sentence
        return save_take(text, body.voice_id, v["name"], e, audio, e.sample_rate, time.time() - t, body.speed)

    # ---------- long texts: background jobs, chunk by chunk, with progress ----------
    jobs = Jobs(store.root / "jobs")

    def run_job(job: Job) -> None:
        e = get_engine(job.req.engine)
        try:
            v = resolve_voice(job.req, e)
        except HTTPException as err:
            raise ValueError(err.detail)
        activate(e)
        for i in range(job.done, job.total):
            for attempt in (1, 2):  # one retry: a model hiccup on one chunk should not cost the whole job
                if job.cancelled:
                    return
                try:
                    audio = speak(e, job.chunks[i], v, job.req.temperature, job.req.speed)
                    break
                except ValueError:
                    raise
                except Exception as err:
                    if attempt == 2:
                        raise RuntimeError(f"Đoạn {i + 1}/{job.total} lỗi: {err}") from err
                    log.warning("Job %s chunk %d failed (%s), retrying", job.id, i + 1, err)
            job.save_chunk(i, audio, e.sample_rate)
        audio, sr = job.joined()
        job.entry = save_take(job.text, job.req.voice_id, v["name"], e, audio, sr, job.elapsed(), job.req.speed)

    def run_and_tidy(job: Job) -> None:
        try:
            run_job(job)
        finally:
            ref_asr.unload()  # loaded only if a tag sat inside a sentence

    jobs.start(run_and_tidy)

    @app.post("/api/jobs", dependencies=[Depends(auth)])
    def create_job(body: JobRequest) -> dict:
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "Văn bản trống")
        e = get_engine(body.engine)
        if body.voice_id.startswith("preset:") and not e.supports_presets:
            raise HTTPException(400, f"{e.name} không có giọng có sẵn: hãy chọn một giọng trong “Giọng của tôi”.")
        if body.voice_id.startswith("trained:") and not e.supports_trained:
            raise HTTPException(400, f"Giọng đã train chỉ dùng được với VieNeu, không dùng với {e.name}.")
        if not body.voice_id.startswith(("preset:", "trained:")):
            store.voice_dir(body.voice_id)  # 404 now rather than when the job starts
        per = e.batch_size() if hasattr(e, "batch_size") else CHUNK_PIECES
        return jobs.add(body, text, per).info()

    @app.get("/api/jobs", dependencies=[Depends(auth)])
    def list_jobs() -> list[dict]:
        return [j.info() for j in jobs.list()]

    @app.get("/api/jobs/{jid}", dependencies=[Depends(auth)])
    def get_job(jid: str) -> dict:
        return jobs.get(jid).info()

    @app.post("/api/jobs/{jid}/cancel", dependencies=[Depends(auth)])
    def cancel_job(jid: str) -> dict:
        return jobs.cancel(jid).info()

    @app.post("/api/jobs/{jid}/retry", dependencies=[Depends(auth)])
    def retry_job(jid: str) -> dict:
        return jobs.retry(jid).info()

    @app.get("/api/history", dependencies=[Depends(auth)])
    def history(limit: int = 200) -> list[dict]:
        return store.history()[: max(1, min(limit, 1000))]

    @app.get("/api/history/{hid}/audio", dependencies=[Depends(auth)])
    def history_audio(hid: str, download: bool = False) -> FileResponse:
        f = store.hist_dir / f"{hid}.wav"
        if not ID_RE.match(hid) or not f.exists():
            raise HTTPException(404, "Không tìm thấy bản thu")
        name = f"voice-studio-{hid}.wav"
        return FileResponse(f, media_type="audio/wav", filename=name if download else None)

    @app.post("/api/history/{hid}/speed", dependencies=[Depends(auth)])
    def respeed(hid: str, body: SpeedRequest) -> dict:
        """A copy of a take at another speed (1 = the voice's own), in seconds and without the model."""
        items = {h["id"]: h for h in store.history()}
        entry = items.get(hid)
        if entry is None:
            raise HTTPException(404, "Không tìm thấy bản thu")
        # Always worked out from the take that was read, so trying several speeds does not wear the sound
        src = items.get(entry.get("source_id", ""), entry)
        f = store.hist_dir / f"{src['id']}.wav"
        if not f.exists():
            raise HTTPException(404, "Không tìm thấy bản thu")
        t = time.time()
        audio, sr = sf.read(str(f), dtype="float32")
        audio = prosody.stretch(audio, sr, body.speed / src.get("speed", 1.0))
        new = {**src, "id": new_id("h"), "source_id": src["id"], "speed": body.speed, "created": time.time(),
               "duration": round(len(audio) / sr, 2)}
        sf.write(store.hist_dir / f"{new['id']}.wav", audio, sr, subtype="PCM_16")
        new["took"] = round(time.time() - t, 2)
        store.add_history(new)
        return new

    @app.delete("/api/history/{hid}", dependencies=[Depends(auth)])
    def delete_history(hid: str) -> dict:
        if not ID_RE.match(hid):
            raise HTTPException(404, "Không tìm thấy bản thu")
        store.delete_history(hid)
        return {"ok": True}

    # ---------- Làm bài hát: ACE-Step 1.5 in its own process ----------
    def free_gpu_for_music() -> None:
        if fake or not cuda_available() or cuda_vram_gb() >= 10:
            return
        for e in engines.values():
            if e.on_gpu():
                e.unload()

    tts_busy = lambda: any(j.state == "running" for j in jobs.list())  # noqa: E731
    singers = Singers(data_dir, GEN_LOCK, free_gpu_for_music, tts_busy, runner=FakeRunner() if fake else None)
    music = Music(data_dir, GEN_LOCK, free_gpu_for_music, tts_busy=tts_busy,
                  worker=FakeWorker() if fake else None, singers=singers)

    def singer_or_404(gid: str) -> dict:
        try:
            return singers.get(gid)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy giọng hát này")

    def ready_singer(gid: str) -> dict:
        g = singer_or_404(gid)
        if g.get("state") != "ready":
            raise HTTPException(400, f"Giọng hát “{g['name']}” chưa học xong.")
        return g

    @app.get("/api/music/singers", dependencies=[Depends(auth)])
    def singer_list() -> list[dict]:
        return singers.list()

    @app.post("/api/music/singers", dependencies=[Depends(auth)])
    def singer_create(name: str = Form(..., min_length=1, max_length=40),
                      quality: str = Form("fast", pattern="^(fast|good)$"),
                      consent: bool = Form(False), files: list[UploadFile] = File(...)) -> dict:
        if not singers.available():
            raise HTTPException(400, f"Chưa cài RVC ở {singers.root}. Xem HUONG-DAN-CAI-DAT.txt, phần Giọng hát riêng.")
        if not consent:
            raise HTTPException(400, "Chỉ dùng giọng của chính bạn hoặc của người đã đồng ý. Hãy đánh dấu ô xác nhận.")
        if singers.training or any(g["state"] in ("queued", "training") for g in singers.list()):
            raise HTTPException(409, "Đang học một giọng khác. Đợi xong rồi học tiếp.")
        try:
            return singers.create(name.strip(), [(f.filename or "file", f.file) for f in files], quality)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/music/singers/{gid}", dependencies=[Depends(auth)])
    def singer_delete(gid: str) -> dict:
        singer_or_404(gid)
        singers.delete(gid)
        return {"ok": True}

    def song_or_404(sid: str) -> Song:
        try:
            return music.get(sid)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy bài hát này")

    @app.get("/api/music/status", dependencies=[Depends(auth)])
    def music_status() -> dict:
        return dict(music.status(), rvc_available=singers.available(), rvc_dir=str(singers.root),
                    training=singers.training)

    @app.post("/api/music/songs", dependencies=[Depends(auth)])
    def music_create(body: SongRequest) -> dict:
        if not music.available():
            raise HTTPException(400, f"Chưa cài ACE-Step ở {music.root}. Xem HUONG-DAN-CAI-DAT.txt, phần Làm bài hát.")
        lyrics = body.lyrics.strip()
        instrumental = body.instrumental or not lyrics
        if not body.caption.strip() and instrumental:
            raise HTTPException(400, "Hãy mô tả phong cách nhạc hoặc nhập lời bài hát.")
        if body.lm and not music.lm_available():
            raise HTTPException(400, "Chưa tải mô hình ngôn ngữ acestep-5Hz-lm-0.6B, hãy tắt tuỳ chọn “Bám lời tốt hơn”.")
        req = body.model_dump()
        req["lyrics"], req["instrumental"] = lyrics, instrumental
        if body.singer:
            if instrumental:
                raise HTTPException(400, "Nhạc không lời thì không có giọng hát để đổi.")
            req["singer_name"] = ready_singer(body.singer)["name"]
        req["duration"] = body.duration or guess_duration(lyrics, instrumental)
        return music.add(req).info()

    @app.post("/api/music/songs/{sid}/revoice", dependencies=[Depends(auth)])
    def music_revoice(sid: str, body: RevoiceRequest) -> dict:
        base = music.store.get(sid) if SONG_ID.match(sid) else None
        if not base:
            raise HTTPException(404, "Không tìm thấy bài hát")
        if base.get("instrumental"):
            raise HTTPException(400, "Bài không lời thì không có giọng hát để đổi.")
        g = ready_singer(body.singer)
        title = f"{base['title'].split(' · ')[0]} · {g['name']}"
        return music.add({"revoice_of": sid, "singer": body.singer, "singer_name": g["name"], "pitch": body.pitch,
                          "title": title}).info()

    @app.get("/api/music/jobs", dependencies=[Depends(auth)])
    def music_jobs() -> list[dict]:
        return [s.info() for s in music.songs]

    @app.get("/api/music/jobs/{sid}", dependencies=[Depends(auth)])
    def music_job(sid: str) -> dict:
        return song_or_404(sid).info()

    @app.post("/api/music/jobs/{sid}/cancel", dependencies=[Depends(auth)])
    def music_cancel(sid: str) -> dict:
        song_or_404(sid)
        return music.cancel(sid).info()

    @app.post("/api/music/stop", dependencies=[Depends(auth)])
    def music_stop() -> dict:
        """Free the GPU now (the voice models load again when used)."""
        music.release()
        return music.status()

    @app.get("/api/music/songs", dependencies=[Depends(auth)])
    def music_songs() -> list[dict]:
        return music.store.list()

    @app.get("/api/music/songs/{sid}/audio", dependencies=[Depends(auth)])
    def music_audio(sid: str, download: bool = False, orig: bool = False) -> FileResponse:
        entry = music.store.get(sid) if SONG_ID.match(sid) else None
        f = (music.store.dir / entry["orig"] if orig and entry.get("orig") else music.store.path(entry)) if entry else None
        if not f or not f.exists():
            raise HTTPException(404, "Không tìm thấy bài hát")
        safe = re.sub(r"[^\w\- ]+", "", entry.get("title") or "").strip()[:60] or sid
        media = "audio/mpeg" if f.suffix == ".mp3" else "audio/wav"
        return FileResponse(f, media_type=media, filename=f"{safe}{f.suffix}" if download else None)

    @app.delete("/api/music/songs/{sid}", dependencies=[Depends(auth)])
    def music_delete(sid: str) -> dict:
        if not SONG_ID.match(sid):
            raise HTTPException(404, "Không tìm thấy bài hát")
        music.store.delete(sid)
        return {"ok": True}

    # ---------- Phòng thu giọng: training data ----------
    def ds_item(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy câu này")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/dataset", dependencies=[Depends(auth)])
    def dataset() -> dict:
        return {"items": ds.items(), "summary": ds.summary(), "jobs": [importer.public(j) for j in importer.list()],
                "asr": {"available": asr.available(), "model": asr.model_name},
                "path": dataset_arg()}

    def dataset_arg() -> str:
        """How to name the dataset folder in the train command (relative to where the app runs)."""
        try:
            rel = os.path.relpath(ds.root)
            return str(ds.root) if rel.startswith("..") else rel
        except ValueError:  # another drive on Windows
            return str(ds.root)

    @app.post("/api/dataset/texts", dependencies=[Depends(auth)])
    def dataset_texts(body: TextsRequest) -> dict:
        return {"added": ds.add_texts(body.texts)}

    @app.patch("/api/dataset/items/{iid}", dependencies=[Depends(auth)])
    def dataset_update(iid: str, body: ItemUpdate) -> dict:
        return ds_item(ds.update, iid, text=body.text, use=body.use)

    @app.delete("/api/dataset/items/{iid}", dependencies=[Depends(auth)])
    def dataset_delete(iid: str) -> dict:
        ds_item(ds.delete, iid)
        return {"ok": True}

    @app.put("/api/dataset/items/{iid}/audio", dependencies=[Depends(auth)])
    def dataset_record(iid: str, file: UploadFile = File(...)) -> dict:
        try:
            wav, sr = sf.read(io.BytesIO(file.file.read()), dtype="float32", always_2d=False)
        except Exception:
            raise HTTPException(400, "Không đọc được bản thu.")
        if wav.ndim > 1:
            wav = wav.mean(axis=1)
        return ds_item(ds.set_recording, iid, wav, sr)

    @app.get("/api/dataset/items/{iid}/audio", dependencies=[Depends(auth)])
    def dataset_audio(iid: str) -> FileResponse:
        p = ds_item(ds.audio_path, iid)
        if not p.exists():
            raise HTTPException(404, "Không tìm thấy file âm thanh")
        return FileResponse(p, media_type="audio/wav")

    @app.post("/api/dataset/import", dependencies=[Depends(auth)])
    def dataset_import(file: UploadFile = File(...)) -> dict:
        if not asr.available():
            raise HTTPException(503, "Chưa cài bộ nhận dạng giọng nói. Chạy lại script cài đặt khi có mạng.")
        return importer.submit(file.file, file.filename or "recording")

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def local_addresses() -> list[str]:
    ips = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def main() -> None:
    p = argparse.ArgumentParser(description="Voice Studio: offline text-to-speech with voice cloning")
    p.add_argument("--host", default=os.getenv("VS_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.getenv("VS_PORT", "7861")))
    p.add_argument("--lan", action="store_true", help="cho phép máy khác (LAN/Tailscale) truy cập: host 0.0.0.0")
    p.add_argument("--password", default=os.getenv("VS_PASSWORD"), help="mật khẩu đăng nhập (bắt buộc khi dùng --lan)")
    p.add_argument("--data", default=os.getenv("VS_DATA", str(Path.cwd() / "data")))
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = "0.0.0.0" if args.lan else args.host
    if host not in ("127.0.0.1", "localhost", "::1") and not args.password:
        raise SystemExit("Mở cho máy khác truy cập thì phải đặt mật khẩu: --password <mật khẩu> (hoặc biến VS_PASSWORD).")

    import uvicorn

    app = create_app(Path(args.data), password=args.password or None)
    print(f"\n  Voice Studio {__version__}")
    print(f"  Máy này:   http://127.0.0.1:{args.port}")
    if host == "0.0.0.0":
        for ip in local_addresses():
            print(f"  Máy khác:  http://{ip}:{args.port}")
        print(f"  Tailscale: http://{socket.gethostname()}:{args.port}  (hoặc IP 100.x.x.x trong app Tailscale)")
    print("  Model đang nạp ở nền, lần đầu sẽ tải khoảng 600 MB.\n")
    uvicorn.run(app, host=host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
