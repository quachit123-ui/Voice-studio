"""Giọng hát riêng: RVC voices learned from someone's speech, used to re-sing ACE-Step songs.

RVC (Applio) lives in its own folder (default: "rvc" next to voice-studio, or VS_RVC_DIR) with its own
virtual environment; rvc_tool.py runs there, one process per training or conversion.
data/singers/<id>/ holds meta.json, data/*.wav (the uploaded speech, 40 kHz mono) and, once learned,
model.pth + model.index.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import BinaryIO, Callable, Optional

log = logging.getLogger("voice_studio")

ROOT = Path(__file__).resolve().parent.parent
TOOL = Path(__file__).with_name("rvc_tool.py")
SINGER_ID = re.compile(r"^g_[0-9a-f]{12}$")
SR = 40000
MIN_MINUTES = 1.0
MAX_MINUTES = 60.0
# Training length in steps (batches of 8 three-second pieces); about 1.3 s a step on an RTX 3050.
STEPS = {"fast": 2000, "good": 4000}
BATCH = 8


def epochs_for(seconds: float, quality: str) -> int:
    """Epochs that give about STEPS[quality] steps: Applio cuts audio into 3 s pieces overlapping 0.3 s."""
    per_epoch = max(1.0, seconds / 2.7 / BATCH)
    return int(max(20, min(500, round(STEPS.get(quality, STEPS["fast"]) / per_epoch))))

Progress = Callable[[float, str], None]


def rvc_dir() -> Path:
    return Path(os.getenv("VS_RVC_DIR", str(ROOT.parent / "rvc")))


def rvc_python(d: Path) -> Path:
    return d / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def decode_to_wav(src: BinaryIO, dst: Path) -> float:
    """Any audio/video file -> 40 kHz mono 16-bit WAV. Returns seconds."""
    import av
    import numpy as np
    import soundfile as sf

    chunks = []
    with av.open(src, mode="r") as box:  # an upload is a "w+b" temp file: av would guess write mode
        stream = next((s for s in box.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("file không có âm thanh")
        rs = av.AudioResampler(format="s16", layout="mono", rate=SR)
        for frame in box.decode(stream):
            for f in rs.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None):
            chunks.append(f.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("file rỗng")
    x = np.concatenate(chunks)
    sf.write(dst, x, SR, subtype="PCM_16")
    return len(x) / SR


class Runner:
    """Runs rvc_tool.py with Applio's Python and relays its @@ events."""

    def __init__(self, root: Path, log_file: Path) -> None:
        self.root = root
        self.log_file = log_file
        self.proc: Optional[subprocess.Popen] = None

    def available(self) -> bool:
        return rvc_python(self.root).exists() and (self.root / "core.py").exists()

    def run(self, args: list[str], on_progress: Progress) -> dict:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        cmd = [str(rvc_python(self.root)), str(TOOL), *args, "--root", str(self.root)]
        result: dict = {}
        with open(self.log_file, "a", encoding="utf-8", buffering=1) as logf:
            logf.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} {args[0]}\n")
            self.proc = p = subprocess.Popen(cmd, cwd=str(self.root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, encoding="utf-8", errors="replace", env=env, creationflags=flags)
            for line in p.stdout:
                if not line.startswith("@@"):
                    if "\r" not in line:  # skip progress-bar redraws
                        logf.write(line)
                    continue
                try:
                    ev = json.loads(line[2:])
                except json.JSONDecodeError:
                    continue
                if ev.get("event") == "progress":
                    on_progress(float(ev.get("value", 0)), ev.get("desc", ""))
                elif ev.get("event") in ("done", "error"):
                    result = ev
            p.wait()
            self.proc = None
        if result.get("event") == "done":
            return result
        raise RuntimeError(result.get("message") or f"RVC dừng giữa chừng (xem {self.log_file})")

    def kill(self) -> None:
        p = self.proc
        if p is not None and p.poll() is None:
            p.kill()


class FakeRunner:
    """Tests: no Applio. Training writes empty model files; converting copies the song."""

    def __init__(self) -> None:
        self.proc = None

    def available(self) -> bool:
        return True

    def run(self, args: list[str], on_progress: Progress) -> dict:
        a = dict(zip(args[1::2], args[2::2]))
        on_progress(0.5, "Đang chạy")
        if args[0] == "train":
            d = Path(a["--data"]).parent
            (d / "fake.pth").write_bytes(b"x")
            (d / "fake.index").write_bytes(b"x")
            return {"model": str(d / "fake.pth"), "index": str(d / "fake.index"), "seconds": 0}
        shutil.copyfile(a["--song"], a["--out"])
        return {"path": a["--out"], "seconds": 0}

    def kill(self) -> None:
        pass


class Singers:
    def __init__(self, data_dir: Path, gen_lock: threading.Lock, free_gpu: Callable[[], None],
                 busy: Callable[[], bool], runner=None) -> None:
        self.dir = data_dir / "singers"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.root = rvc_dir()
        self.runner = runner or Runner(self.root, data_dir / "rvc.log")
        self.gen_lock = gen_lock
        self.free_gpu = free_gpu
        self.busy = busy
        self._lock = threading.Lock()
        self.training: Optional[str] = None
        self._live: dict[str, dict] = {}  # progress of the voice being learned
        for d in self.dir.iterdir():  # a training cut off by closing the app
            m = self._meta(d.name)
            if m and m.get("state") in ("queued", "training"):
                self._save(d.name, dict(m, state="error", error="Phần mềm đã tắt giữa lúc học. Hãy học lại."))

    # ----- storage
    def _meta(self, gid: str) -> Optional[dict]:
        f = self.dir / gid / "meta.json"
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        except json.JSONDecodeError:
            return None

    def _save(self, gid: str, meta: dict) -> None:
        f = self.dir / gid / "meta.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)

    def info(self, meta: dict) -> dict:
        out = {k: v for k, v in meta.items() if k not in ("model", "index")}
        out.update(self._live.get(meta["id"], {}))
        if out.get("started") and out.get("state") == "training":
            out["elapsed"] = round(time.time() - out["started"])
        return out

    def list(self) -> list[dict]:
        metas = [m for d in self.dir.iterdir() if SINGER_ID.match(d.name) and (m := self._meta(d.name))]
        return [self.info(m) for m in sorted(metas, key=lambda m: -m["created"])]

    def get(self, gid: str) -> dict:
        m = self._meta(gid) if SINGER_ID.match(gid) else None
        if not m:
            raise KeyError(gid)
        return m

    def available(self) -> bool:
        return self.runner.available()

    # ----- learning
    def create(self, name: str, files: list[tuple[str, BinaryIO]], quality: str = "fast") -> dict:
        gid = "g_" + secrets.token_hex(6)
        d = self.dir / gid
        data = d / "data"
        data.mkdir(parents=True)
        total, bad = 0.0, []
        try:
            for i, (fname, fobj) in enumerate(files):
                try:
                    total += decode_to_wav(fobj, data / f"{i:03d}.wav")
                except Exception as e:  # noqa: BLE001 - reported per file
                    bad.append(f"{fname} ({e})")
            if total / 60 < MIN_MINUTES:
                raise ValueError(f"Chỉ có {total / 60:.1f} phút giọng đọc được. Cần ít nhất {MIN_MINUTES:.0f} phút, "
                                 "tốt nhất 10–30 phút." + (f" Không đọc được: {', '.join(bad)}." if bad else ""))
            if total / 60 > MAX_MINUTES:
                raise ValueError(f"Giọng dài {total / 60:.0f} phút, quá {MAX_MINUTES:.0f} phút. Hãy chọn bớt file.")
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise
        meta = {"id": gid, "name": name, "minutes": round(total / 60, 1), "files": len(files) - len(bad),
                "skipped": bad, "epochs": epochs_for(total, quality), "quality": quality, "state": "queued",
                "created": time.time(), "error": None}
        self._save(gid, meta)
        threading.Thread(target=self._train, args=(gid,), daemon=True, name="singer-train").start()
        return self.info(meta)

    def _train(self, gid: str) -> None:
        live = self._live[gid] = {"progress": 0.0, "desc": "Đang chờ card đồ hoạ rảnh"}
        while self.busy():
            time.sleep(2)
        meta = self.get(gid)
        try:
            self.free_gpu()
            with self.gen_lock:  # the GPU is ours until the voice is learned
                self.training = gid
                meta.update(state="training", started=time.time())
                self._save(gid, meta)

                def progress(v: float, desc: str) -> None:
                    live.update(progress=max(live["progress"], v), desc=desc or live["desc"])

                res = self.runner.run(["train", "--name", gid, "--data", str(self.dir / gid / "data"),
                                       "--epochs", str(meta["epochs"]), "--batch", str(BATCH)], progress)
            d = self.dir / gid
            shutil.copyfile(res["model"], d / "model.pth")
            if res.get("index"):
                shutil.copyfile(res["index"], d / "model.index")
            meta.update(state="ready", took=round(time.time() - meta["started"]), error=None)
            self._cleanup_logs(gid)
        except Exception as e:  # noqa: BLE001
            if (self.dir / gid).exists():
                log.warning("Singer %s failed: %s", gid, e)
                meta.update(state="error", error=str(e))
        finally:
            self.training = None
            self._live.pop(gid, None)
            if (self.dir / gid).exists():
                self._save(gid, meta)

    def _cleanup_logs(self, gid: str) -> None:
        """Applio keeps checkpoints and features in logs/<name> (about 1 GB); we only need the final files."""
        if isinstance(self.runner, Runner):
            shutil.rmtree(self.root / "logs" / gid, ignore_errors=True)

    def delete(self, gid: str) -> None:
        self.get(gid)
        if self.training == gid:
            self.runner.kill()
        shutil.rmtree(self.dir / gid, ignore_errors=True)
        self._cleanup_logs(gid)

    def rename(self, gid: str, name: str) -> dict:
        meta = self.get(gid)
        meta["name"] = name
        self._save(gid, meta)
        return self.info(meta)

    # ----- singing (called by Music with the GPU lock held)
    def convert(self, gid: str, song: Path, out: Path, pitch: int, on_progress: Progress) -> None:
        meta = self.get(gid)
        d = self.dir / gid
        if meta.get("state") != "ready" or not (d / "model.pth").exists():
            raise RuntimeError(f"Giọng hát “{meta['name']}” chưa học xong.")
        idx = d / "model.index"
        self.runner.run(["convert", "--model", str(d / "model.pth"), "--index", str(idx) if idx.exists() else "",
                         "--song", str(song), "--out", str(out), "--pitch", str(pitch)], on_progress)
