"""Giọng hát riêng: RVC (Applio) runner, started by Voice Studio with Applio's own Python.

    python rvc_tool.py train   --root <applio> --name NAME --data DIR [--epochs 200] [--batch 8]
    python rvc_tool.py convert --root <applio> --model X.pth --index X.index --song IN --out OUT [--pitch 0]

It imports nothing from voice_studio (that venv has other library versions). Lines starting with
"@@" are JSON events for Voice Studio: progress {value 0..1, desc}, done {...}, error {message};
everything else is Applio's own log.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SR = 40000
SEPARATOR_MODEL = "UVR-MDX-NET-Voc_FT.onnx"


def say(event: str, **kw) -> None:
    print("@@" + json.dumps({"event": event, **kw}, ensure_ascii=False), flush=True)


def progress(value: float, desc: str) -> None:
    say("progress", value=round(max(0.0, min(1.0, value)), 3), desc=desc)


def cores() -> int:
    return max(1, min(8, (os.cpu_count() or 4) - 1))


def train(a, core) -> dict:
    progress(0.01, "Tải mô hình nền (chỉ lần đầu)")
    core.run_prerequisites_script(pretraineds_hifigan=True, models=True, exe=True)
    core.pretrained_selector("HiFi-GAN", SR)

    progress(0.04, "Cắt và chuẩn hoá giọng")
    r = core.run_preprocess_script(a.name, a.data, SR, cores(), "Automatic", False, 3.0, 0.3, "none")
    if "failed" in r:
        raise RuntimeError("Không cắt được file giọng (xem log).")
    progress(0.10, "Phân tích cao độ và đặc trưng giọng")
    r = core.run_extract_script(a.name, "rmvpe", cores(), "0", SR, "contentvec", None, 2)
    if "failed" in r:
        raise RuntimeError("Không phân tích được giọng (xem log).")

    pg, pd = core.pretrained_selector("HiFi-GAN", SR)
    cmd = [sys.executable, str(Path(a.root) / "rvc" / "train" / "train.py"), a.name, str(max(10, a.epochs // 4)),
           str(a.epochs), pg, pd, "0", str(a.batch), str(SR), "True", "False", "False", "True", "HiFi-GAN", "False"]
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=a.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    for line in proc.stdout:
        print(line.rstrip(), flush=True)
        m = re.search(r"\| epoch=(\d+) \|", line)
        if m:
            ep = int(m.group(1))
            left = (time.time() - t0) / ep * (a.epochs - ep)
            progress(0.15 + 0.80 * ep / a.epochs, f"Đang học: vòng {ep}/{a.epochs} · còn khoảng {max(1, round(left / 60))} phút")
    if proc.wait() != 0:
        raise RuntimeError("Học giọng bị lỗi (xem log).")

    progress(0.96, "Tạo chỉ mục giọng")
    core.run_index_script(a.name, "Auto")
    d = Path(a.root) / "logs" / a.name
    models = sorted(d.glob(f"{a.name}_*e_*s.pth"), key=lambda p: p.stat().st_mtime)
    index = d / f"{a.name}.index"
    if not models:
        raise RuntimeError("Học xong nhưng không thấy file mô hình.")
    return {"model": str(models[-1]), "index": str(index) if index.exists() else "", "seconds": round(time.time() - t0)}


def separate(song: str, work: Path, root: str) -> tuple[str, str]:
    from audio_separator.separator import Separator

    sep = Separator(output_dir=str(work), model_file_dir=str(Path(root) / "rvc" / "models" / "uvr"),
                    output_format="WAV", log_level=30)
    sep.load_model(model_filename=SEPARATOR_MODEL)
    vocals = instrumental = None
    for f in sep.separate(song):
        f = str(work / Path(f).name)
        if "(Vocals)" in f:
            vocals = f
        elif "(Instrumental)" in f:
            instrumental = f
    if not vocals or not instrumental:
        raise RuntimeError("Không tách được giọng hát khỏi nhạc.")
    return vocals, instrumental


def convert(a, core) -> dict:
    import numpy as np
    import soundfile as sf
    import soxr

    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="vs-rvc-") as tmp:
        work = Path(tmp)
        progress(0.05, "Tách giọng hát khỏi nhạc đệm")
        vocals, inst = separate(a.song, work, a.root)
        progress(0.45, "Đổi giọng hát sang giọng của bạn")
        out_voc = str(work / "converted.wav")
        core.run_infer_script(a.pitch, a.index_rate, 1.0, 0.33, "rmvpe", vocals, out_voc, a.model, a.index or "",
                              False, 1.0, False, 155.0, "WAV", "contentvec")
        progress(0.90, "Ghép lại với nhạc đệm")
        v, vsr = sf.read(out_voc, dtype="float32", always_2d=True)
        m, msr = sf.read(inst, dtype="float32", always_2d=True)
        if vsr != msr:
            v = soxr.resample(v, vsr, msr)
        if v.shape[1] != m.shape[1]:
            v = np.repeat(v[:, :1], m.shape[1], axis=1)
        n = max(len(v), len(m))
        mix = np.zeros((n, m.shape[1]), np.float32)
        mix[: len(m)] += m
        mix[: len(v)] += v * a.vocal_gain
        peak = float(np.abs(mix).max() or 1.0)
        if peak > 0.98:
            mix *= 0.98 / peak
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        fmt = "MP3" if out.suffix.lower() == ".mp3" else "WAV"
        sf.write(str(out), mix, msr, format=fmt)
    return {"path": str(out), "seconds": round(time.time() - t0, 1)}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["train", "convert"])
    p.add_argument("--root", required=True)
    p.add_argument("--name")
    p.add_argument("--data")
    p.add_argument("--epochs", type=int, default=200)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--model")
    p.add_argument("--index", default="")
    p.add_argument("--song")
    p.add_argument("--out")
    p.add_argument("--pitch", type=int, default=0)
    p.add_argument("--index-rate", type=float, default=0.5)
    p.add_argument("--vocal-gain", type=float, default=1.0)
    a = p.parse_args()
    a.root = str(Path(a.root).resolve())
    os.chdir(a.root)  # Applio uses paths relative to its own folder
    sys.path.insert(0, a.root)
    try:
        import core
        result = train(a, core) if a.cmd == "train" else convert(a, core)
        say("done", **result)
    except Exception as e:  # noqa: BLE001 - reported to Voice Studio
        import traceback
        traceback.print_exc()
        say("error", message=str(e) or e.__class__.__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
