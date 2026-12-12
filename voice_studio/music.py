"""Songs with ACE-Step 1.5: a queue in Voice Studio, the model in its own process (see music_worker.py).

ACE-Step is installed in its own folder (default: the "ace-step" folder next to voice-studio, or
VS_ACESTEP_DIR) with its own virtual environment. Voice Studio starts music_worker.py there with that
environment's Python, keeps it loaded between songs, and stops it to give the GPU back to the voice
models: on a 6 GB card the two cannot be in memory together.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("voice_studio")

ROOT = Path(__file__).resolve().parent.parent
WORKER = Path(__file__).with_name("music_worker.py")
SONG_ID = re.compile(r"^s_[0-9a-f]{12}$")
KEEP_FINISHED = 20
IDLE_STOP = 15 * 60  # free the RAM ACE-Step holds after this long without a song
TAG = re.compile(r"^\s*\[[^\]]*\]\s*$")


def acestep_dir() -> Path:
    return Path(os.getenv("VS_ACESTEP_DIR", str(ROOT.parent / "ace-step")))


def acestep_python(d: Path) -> Path:
    return d / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def guess_duration(lyrics: str, instrumental: bool) -> int:
    """Seconds for a song when none is given: about 4.5 s per sung line plus intro and outro."""
    if instrumental:
        return 90
    lines = [x for x in lyrics.splitlines() if x.strip() and not TAG.match(x)]
    return int(max(30, min(240, 20 + 4.5 * len(lines))))


class Worker:
    """The ACE-Step process. One request at a time (the caller serialises)."""

    def __init__(self, root: Path, log_file: Path) -> None:
        self.root = root
        self.log_file = log_file
        self.proc: Optional[subprocess.Popen] = None
        self.events: "queue.Queue[dict]" = queue.Queue()
        self.device = ""
        self.state = "off"  # off | loading | ready

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> None:
        if self.running():
            return
        self.events = queue.Queue()
        self.state = "loading"
        err = open(self.log_file, "a", encoding="utf-8", buffering=1)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", HF_HUB_OFFLINE="1")
        self.proc = subprocess.Popen([str(acestep_python(self.root)), str(WORKER), "--root", str(self.root)],
                                     cwd=str(self.root), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                     text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags)
        threading.Thread(target=self._read, args=(self.proc, self.events), daemon=True).start()
        ev = self._next(timeout=600)
        if ev.get("event") != "ready":
            self.stop()
            raise RuntimeError(ev.get("message") or f"ACE-Step không khởi động được (xem {self.log_file})")
        self.device = ev.get("device", "")
        self.state = "ready"
        log.info("ACE-Step ready on %s in %ss", self.device, ev.get("seconds"))

    @staticmethod
    def _read(proc: subprocess.Popen, events: "queue.Queue[dict]") -> None:
        for line in proc.stdout:  # each process has its own queue: a late "exit" never reaches the next one
            if line.startswith("@@"):
                try:
                    events.put(json.loads(line[2:]))
                except json.JSONDecodeError:
                    pass
        events.put({"event": "exit"})

    def _next(self, timeout: float) -> dict:
        try:
            ev = self.events.get(timeout=timeout)
        except queue.Empty:
            return {"event": "fatal", "message": "ACE-Step không trả lời"}
        if ev.get("event") == "exit":
            return {"event": "fatal", "message": f"ACE-Step đã dừng (xem {self.log_file})"}
        return ev

    def generate(self, req: dict, on_progress: Callable[[float, str], None]) -> dict:
        self.start()
        self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        while True:
            ev = self._next(timeout=3600)
            kind = ev.get("event")
            if kind == "progress":
                on_progress(ev.get("value", 0.0), ev.get("desc", ""))
            elif kind == "done":
                return ev
            elif kind in ("error", "fatal"):
                if kind == "fatal":
                    self.stop()
                raise RuntimeError(ev.get("message") or "ACE-Step lỗi")

    def kill(self) -> None:
        p = self.proc
        if p is not None and p.poll() is None:
            p.kill()

    def stop(self) -> None:
        p, self.proc = self.proc, None
        self.state = "off"
        if p is None:
            return
        try:
            if p.poll() is None:
                p.stdin.write('{"cmd":"quit"}\n')
                p.stdin.flush()
                p.wait(timeout=10)
        except Exception:
            pass
        if p.poll() is None:
            p.kill()
        log.info("ACE-Step stopped")


class SongStore:
    """data/songs/<id>.<ext> + songs.json, newest first."""

    def __init__(self, root: Path) -> None:
        self.dir = root / "songs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = root / "songs.json"
        self._lock = threading.Lock()

    def list(self) -> list[dict]:
        with self._lock:
            try:
                return json.loads(self.file.read_text(encoding="utf-8")) if self.file.exists() else []
            except json.JSONDecodeError:
                return []

    def _write(self, items: list[dict]) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.file)

    def add(self, entry: dict) -> None:
        items = self.list()
        with self._lock:
            self._write([entry] + items)

    def get(self, sid: str) -> Optional[dict]:
        return next((s for s in self.list() if s["id"] == sid), None)

    def path(self, entry: dict) -> Path:
        return self.dir / entry["file"]

    def delete(self, sid: str) -> None:
        entry = self.get(sid)
        items = self.list()
        with self._lock:
            self._write([s for s in items if s["id"] != sid])
        if entry:
            self.path(entry).unlink(missing_ok=True)
            if entry.get("orig"):
                (self.dir / entry["orig"]).unlink(missing_ok=True)


class Song:
    def __init__(self, req: dict) -> None:
        self.id = "s_" + secrets.token_hex(6)
        self.req = req
        self.state = "queued"  # queued | running | done | error | cancelled
        self.progress = 0.0
        self.desc = "Đang chờ"
        self.error: Optional[str] = None
        self.entry: Optional[dict] = None
        self.created = time.time()
        self.started: Optional[float] = None
        self.finished: Optional[float] = None

    def info(self) -> dict:
        end = self.finished or time.time()
        return {"id": self.id, "state": self.state, "progress": round(self.progress, 3), "desc": self.desc,
                "error": self.error, "entry": self.entry, "title": self.req.get("title", ""),
                "duration": self.req.get("duration"), "lm": self.req.get("lm", False),
                "elapsed": round(end - self.started, 1) if self.started else 0.0,
                "singer": self.req.get("singer_name", ""), "revoice": bool(self.req.get("revoice_of"))}


class Music:
    """Queue of songs, one at a time, on the GPU between voice-model work.

    `free_gpu` unloads the voice models; `tts_busy` says a voice job is reading (do not take the GPU
    from it); `gen_lock` is the voice engines' lock, held while ACE-Step generates so a voice model
    cannot load into the GPU in the middle of a song.
    """

    def __init__(self, data_dir: Path, gen_lock: threading.Lock, free_gpu: Callable[[], None],
                 tts_busy: Callable[[], bool], worker: Optional[Worker] = None, singers=None) -> None:
        self.store = SongStore(data_dir)
        self.root = acestep_dir()
        self.worker = worker or Worker(self.root, data_dir / "music.log")
        self.gen_lock = gen_lock
        self.free_gpu = free_gpu
        self.tts_busy = tts_busy
        self.singers = singers  # Singers: re-sing a song in someone's own voice (RVC)
        self.songs: list[Song] = []
        self.q: "queue.Queue[Song]" = queue.Queue()
        self._lock = threading.Lock()
        self.current: Optional[Song] = None
        threading.Thread(target=self._run, daemon=True).start()

    # ----- what is installed
    def available(self) -> bool:
        if not isinstance(self.worker, Worker):
            return True
        return acestep_python(self.root).exists() and (self.root / "checkpoints" / "acestep-v15-turbo").is_dir()

    def lm_available(self) -> bool:
        if not isinstance(self.worker, Worker):
            return True
        return (self.root / "checkpoints" / "acestep-5Hz-lm-0.6B").is_dir()

    def status(self) -> dict:
        return {"available": self.available(), "lm_available": self.lm_available(), "dir": str(self.root),
                "worker": self.worker.state, "device": self.worker.device,
                "queue": sum(1 for s in self.songs if s.state in ("queued", "running"))}

    # ----- queue
    def add(self, req: dict) -> Song:
        s = Song(req)
        with self._lock:
            self.songs.append(s)
            done = [x for x in self.songs if x.state in ("done", "error", "cancelled")]
            for old in done[:-KEEP_FINISHED]:
                self.songs.remove(old)
        self.q.put(s)
        return s

    def get(self, sid: str) -> Song:
        for s in self.songs:
            if s.id == sid:
                return s
        raise KeyError(sid)

    def cancel(self, sid: str) -> Song:
        s = self.get(sid)
        if s.state == "queued":
            s.state, s.desc, s.finished = "cancelled", "Đã huỷ", time.time()
        elif s.state == "running":
            s.state, s.desc = "cancelled", "Đang dừng..."
            if self.current is s:  # still waiting for the GPU: nothing to stop
                self.worker.kill()
                if self.singers:
                    self.singers.runner.kill()  # the only way to stop ACE-Step mid-song; it reloads for the next one
        return s

    def release(self) -> None:
        """Give the GPU back to the voice models (waits for a song in progress to finish)."""
        if not self.worker.running():
            return
        with self.gen_lock:
            if self.current is None:
                self.worker.stop()

    def _run(self) -> None:
        while True:
            try:
                s = self.q.get(timeout=60)
            except queue.Empty:
                if self.worker.running() and self.current is None and self.q.empty() and self._idle() > IDLE_STOP:
                    with self.gen_lock:
                        self.worker.stop()
                continue
            if s.state != "queued":
                continue
            self._last = time.time()
            try:
                self._one(s)
            except Exception as e:
                if s.state == "cancelled":
                    s.desc = "Đã huỷ"
                else:
                    log.warning("Song %s failed: %s", s.id, e)
                    s.state, s.error, s.desc = "error", str(e), "Lỗi"
            finally:
                s.finished = time.time()
                self.current = None
                self._last = time.time()

    _last = 0.0

    def _idle(self) -> float:
        return time.time() - self._last

    def _one(self, s: Song) -> None:
        if s.req.get("revoice_of"):
            return self._revoice(s)
        s.state, s.started, s.desc = "running", time.time(), "Đang chờ mô hình giọng đọc xong việc"
        while self.tts_busy() and s.state == "running":
            time.sleep(1)
        if s.state != "running":
            return
        s.desc = "Đang chờ học giọng hát xong" if self.singers and self.singers.training else "Đang giải phóng card đồ hoạ"
        self.free_gpu()
        with self.gen_lock:
            self.current = s
            if not self.worker.running():
                s.desc = "Đang nạp ACE-Step (lần đầu khoảng 30 giây)"
            fmt = "mp3" if isinstance(self.worker, Worker) else "wav"
            out = self.store.dir / f"{s.id}.{fmt}"
            req = dict(s.req, id=s.id, out=str(out), format=fmt)

            singer = s.req.get("singer")
            share = 0.6 if singer else 1.0  # the rest of the bar is for the voice change

            def progress(v: float, desc: str) -> None:
                s.progress = max(s.progress, min(1.0, v) * share)
                s.desc = desc or s.desc

            t = time.time()
            res = self.worker.generate(req, progress)
            orig = None
            if singer and s.state == "running":
                orig = out.with_name(f"{s.id}_goc{out.suffix}")
                out.replace(orig)
                self._sing(s, singer, orig, out, 0.6)
        if s.state == "cancelled":
            out.unlink(missing_ok=True)
            if orig:
                orig.unlink(missing_ok=True)
            return
        entry = {"id": s.id, "title": s.req.get("title") or "Bài hát không tên", "caption": s.req.get("caption", ""),
                 "lyrics": s.req.get("lyrics", ""), "instrumental": s.req.get("instrumental", False),
                 "language": s.req.get("language", ""), "duration": s.req.get("duration"),
                 "bpm": s.req.get("bpm"), "keyscale": s.req.get("keyscale", ""), "lm": s.req.get("lm", False),
                 "seed": res.get("seed"), "took": round(time.time() - t, 1), "file": out.name,
                 "device": self.worker.device, "created": time.time()}
        if orig:
            entry.update(orig=orig.name, singer=singer, singer_name=s.req.get("singer_name", ""),
                         pitch=s.req.get("pitch", 0))
        self.store.add(entry)
        s.entry, s.state, s.progress, s.desc = entry, "done", 1.0, "Xong"

    def _sing(self, s: Song, singer: str, src: Path, out: Path, start: float) -> None:
        def progress(v: float, desc: str) -> None:
            s.progress = max(s.progress, start + (1 - start) * min(1.0, v))
            s.desc = desc or s.desc
        s.desc = "Đang nạp mô hình giọng hát"
        self.singers.convert(singer, src, out, int(s.req.get("pitch", 0)), progress)

    def _revoice(self, s: Song) -> None:
        """An existing song sung again in a learned voice (or another pitch): no ACE-Step needed."""
        base = self.store.get(s.req["revoice_of"])
        if not base:
            raise RuntimeError("Bài gốc đã bị xoá.")
        s.state, s.started = "running", time.time()
        src = self.store.dir / (base.get("orig") or base["file"])
        while self.tts_busy() and s.state == "running":
            s.desc = "Đang chờ mô hình giọng đọc xong việc"
            time.sleep(1)
        if s.state != "running":
            return
        self.free_gpu()
        out = self.store.dir / f"{s.id}{src.suffix}"
        orig = out.with_name(f"{s.id}_goc{src.suffix}")
        with self.gen_lock:
            self.current = s
            t = time.time()
            shutil.copyfile(src, orig)  # each song owns its files, so deleting one never breaks another
            try:
                self._sing(s, s.req["singer"], orig, out, 0.0)
            except Exception:
                orig.unlink(missing_ok=True)
                raise
        if s.state == "cancelled":
            out.unlink(missing_ok=True)
            orig.unlink(missing_ok=True)
            return
        keep = {k: v for k, v in base.items() if k not in ("id", "file", "orig", "created", "took", "title")}
        entry = dict(keep, id=s.id, title=s.req.get("title") or base["title"], file=out.name, orig=orig.name,
                     singer=s.req["singer"], singer_name=s.req.get("singer_name", ""), pitch=s.req.get("pitch", 0),
                     took=round(time.time() - t, 1), created=time.time())
        self.store.add(entry)
        s.entry, s.state, s.progress, s.desc = entry, "done", 1.0, "Xong"


class FakeWorker:
    """Tests: writes a short tone instead of starting ACE-Step."""

    def __init__(self) -> None:
        self.state, self.device, self._on = "off", "test", False

    def running(self) -> bool:
        return self._on

    def generate(self, req: dict, on_progress: Callable[[float, str], None]) -> dict:
        import numpy as np
        import soundfile as sf

        self._on, self.state = True, "ready"
        on_progress(0.5, "Đang tạo")
        sr = 8000
        t = np.arange(int(sr * 0.5)) / sr
        sf.write(req["out"], (0.2 * np.sin(2 * np.pi * 440 * t)).astype("float32"), sr)
        return {"event": "done", "path": req["out"], "seconds": 0.1, "seed": 1}

    def stop(self) -> None:
        self._on, self.state = False, "off"

    kill = stop
