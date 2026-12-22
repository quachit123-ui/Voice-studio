"""Background jobs for long texts: read chunk by chunk, with progress, cancel and retry.

One worker reads one job at a time. Each finished chunk is saved to data/jobs/<id>/<n>.wav, so a
job that fails on chunk 37 can be retried from chunk 37 instead of from the start.
"""
from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import soundfile as sf
from fastapi import HTTPException

from . import prosody
from .engine import split_text

log = logging.getLogger("voice_studio.jobs")

CHUNK_PIECES = 4      # sentence-sized pieces per chunk, unless the engine reads a set number together
GAP_SEC = 0.25        # silence between chunks, the same as between sentences inside a chunk
KEEP_FINISHED = 20    # finished jobs still listed, so a page opened later can see how they ended


def make_chunks(text: str, per: int = CHUNK_PIECES) -> list[str]:
    if prosody.has_tags(text):  # cut only between sentences, so a [slow]…[/slow] span stays whole
        return prosody.make_chunks(text, per)
    pieces = split_text(text)
    return [" ".join(pieces[i:i + per]) for i in range(0, len(pieces), per)]


class Job:
    def __init__(self, req: Any, text: str, folder: Path, per: int = CHUNK_PIECES) -> None:
        self.id = f"j_{secrets.token_hex(6)}"
        self.req, self.text = req, text
        # A chunk is one batch for the engine: a partial last batch would run at a fraction of the speed.
        self.chunks = make_chunks(text, per)
        self.total = len(self.chunks)
        self.done = 0
        self.state = "queued"  # queued | running | done | error | cancelled
        self.error: Optional[str] = None
        self.entry: Optional[dict] = None
        self.cancelled = False
        self.created = time.time()
        self.folder = folder / self.id
        self._work = 0.0       # seconds spent reading, over every run of this job
        self._run_start: Optional[float] = None
        self._srs: list[int] = []

    def elapsed(self) -> float:
        return self._work + (time.time() - self._run_start if self._run_start else 0.0)

    def save_chunk(self, i: int, audio: np.ndarray, sr: int) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        sf.write(self.folder / f"{i:05d}.wav", np.asarray(audio, np.float32), sr, subtype="PCM_16")
        self._srs.append(sr)
        self.done = i + 1

    def joined(self) -> tuple[np.ndarray, int]:
        parts, sr = [], None
        for i in range(self.total):
            a, r = sf.read(str(self.folder / f"{i:05d}.wav"), dtype="float32")
            if sr is None:
                sr = r
            elif r != sr:
                raise RuntimeError("Các đoạn có tần số lấy mẫu khác nhau")
            gap = 0.0 if prosody.ends_with_pause(self.chunks[i]) else GAP_SEC  # the chunk ends on its own pause
            parts += [a.reshape(-1), np.zeros(int(gap * sr), np.float32)]
        return np.concatenate(parts[:-1]), int(sr)

    def remove_files(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)

    def info(self) -> dict:
        per = self.elapsed() / self.done if self.done else None
        left = self.total - self.done
        return {"id": self.id, "state": self.state, "done": self.done, "total": self.total,
                "error": self.error, "entry": self.entry, "engine": self.req.engine, "voice_id": self.req.voice_id,
                "chars": len(self.text), "preview": self.text[:80], "created": self.created,
                "elapsed": round(self.elapsed(), 1),
                "eta": round(per * left, 1) if per is not None and self.state in ("queued", "running") else None}


class Jobs:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        shutil.rmtree(folder, ignore_errors=True)  # chunks of jobs from a previous run: their jobs are gone
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()

    def start(self, run: Callable[[Job], None]) -> None:
        threading.Thread(target=self._worker, args=(run,), daemon=True, name="jobs").start()

    def add(self, req: Any, text: str, per: int = CHUNK_PIECES) -> Job:
        job = Job(req, text, self.folder, per)
        with self._lock:
            self._jobs[job.id] = job
            self._trim()
        self._wake.set()
        return job

    def get(self, jid: str) -> Job:
        job = self._jobs.get(jid)
        if job is None:
            raise HTTPException(404, "Không tìm thấy việc này")
        return job

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)

    def cancel(self, jid: str) -> Job:
        job = self.get(jid)
        with self._lock:
            if job.state in ("queued", "running", "error"):
                job.cancelled = True
                if job.state != "running":  # a running job stops after its current chunk
                    job.state = "cancelled"
                    job.remove_files()
        return job

    def retry(self, jid: str) -> Job:
        job = self.get(jid)
        with self._lock:
            if job.state != "error":
                raise HTTPException(409, "Chỉ thử lại được việc đã lỗi")
            job.state, job.error = "queued", None
        self._wake.set()
        return job

    def _trim(self) -> None:
        finished = [j for j in sorted(self._jobs.values(), key=lambda j: j.created)
                    if j.state in ("done", "cancelled")]
        for j in finished[:-KEEP_FINISHED] if len(finished) > KEEP_FINISHED else []:
            del self._jobs[j.id]

    def _next(self) -> Optional[Job]:
        with self._lock:
            queued = [j for j in self._jobs.values() if j.state == "queued" and not j.cancelled]
            if not queued:
                return None
            job = min(queued, key=lambda j: j.created)
            job.state = "running"
            job._run_start = time.time()
            return job

    def _worker(self, run: Callable[[Job], None]) -> None:
        while True:
            job = self._next()
            if job is None:
                self._wake.wait(timeout=5)
                self._wake.clear()
                continue
            try:
                run(job)
                with self._lock:
                    job.state = "cancelled" if job.cancelled else "done"
                if job.state == "done":
                    log.info("Job %s done: %d chunks in %.0fs", job.id, job.total, job.elapsed())
            except Exception as e:
                log.exception("Job %s failed", job.id)
                with self._lock:
                    job.state = "cancelled" if job.cancelled else "error"
                    job.error = str(e)
            finally:
                job._work += time.time() - (job._run_start or time.time())
                job._run_start = None
                if job.state in ("done", "cancelled"):
                    job.remove_files()
                with self._lock:
                    self._trim()
