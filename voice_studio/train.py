"""Train a voice with VieNeu-TTS LoRA fine-tuning (needs an NVIDIA GPU, ~6 GB VRAM).

Steps: check dataset -> prepare_dataset.py (CPU) -> train_lora.py --merge (GPU) -> make_voice.py.
The result lands in data/trained/<slug>/ and shows up in the web app as a "Giọng đã train" voice.

Dataset layout (one speaker only):
    <dataset>/metadata.csv     one line per clip:  file_name|text
    <dataset>/raw_audio/       the clips (3-15 s each), any sample rate
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import soundfile as sf

VIENEU_REPO = "https://github.com/pnnbao97/VieNeu-TTS.git"
VIENEU_COMMIT = "4db9e023f2d03d4f192bb0955c290e42637bb456"  # tested with vieneu 3.8.6
TOOLS = Path(__file__).resolve().parents[1] / "tools" / "VieNeu-TTS"


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s.encode("ascii", "ignore").decode()).strip("-").lower()
    return s or "giong"


def ensure_tools() -> Path:
    """Clone the VieNeu-TTS repo (fine-tune scripts are not in the pip package), pinned to a tested commit."""
    if not (TOOLS / "finetune" / "train_lora.py").exists():
        TOOLS.parent.mkdir(parents=True, exist_ok=True)
        print(f"Tải công cụ fine-tune của VieNeu-TTS vào {TOOLS} ...")
        subprocess.run(["git", "clone", "--filter=blob:none", VIENEU_REPO, str(TOOLS)], check=True)
    subprocess.run(["git", "-C", str(TOOLS), "fetch", "--quiet", "origin", VIENEU_COMMIT], check=False)
    subprocess.run(["git", "-C", str(TOOLS), "checkout", "--quiet", VIENEU_COMMIT], check=True)
    return TOOLS / "finetune"


def check_dataset(ds: Path) -> tuple[list[tuple[str, str, float]], list[str]]:
    meta, audio_dir = ds / "metadata.csv", ds / "raw_audio"
    if not meta.exists():
        raise SystemExit(f"Không thấy {meta}. Mỗi dòng phải có dạng: ten_file.wav|văn bản đọc trong file")
    raw = meta.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):  # Excel/Notepad BOM: VieNeu's reader would miss the first file
        meta.write_bytes(raw[3:])
    rows, problems = [], []
    with meta.open(encoding="utf-8", newline="") as f:
        for i, line in enumerate(csv.reader(f, delimiter="|", quoting=csv.QUOTE_NONE), 1):
            if not line or not line[0].strip():
                continue
            if i == 1 and line[0].strip().lower() == "file_name":
                continue
            if len(line) < 2 or not line[1].strip():
                problems.append(f"dòng {i}: thiếu văn bản")
                continue
            name, text = line[0].strip(), line[1].strip()
            p = audio_dir / name
            if not p.exists():
                problems.append(f"dòng {i}: không có file {name}")
                continue
            try:
                dur = sf.info(str(p)).duration
            except Exception:
                problems.append(f"dòng {i}: không đọc được {name}")
                continue
            if not 3.0 <= dur <= 15.0:
                problems.append(f"dòng {i}: {name} dài {dur:.1f}s (cần 3-15s, sẽ bị bỏ qua)")
            rows.append((name, text, dur))
    return rows, problems


def pick_reference(ds: Path, rows: list[tuple[str, str, float]]) -> Path:
    """A 4-8 s clip near the median loudness makes a good speaker embedding."""
    good = [r for r in rows if 4.0 <= r[2] <= 8.0] or [r for r in rows if 3.0 <= r[2] <= 15.0]
    good.sort(key=lambda r: abs(r[2] - 6.0))
    return ds / "raw_audio" / good[0][0]


def run(cmd: list[str], cwd: Path) -> None:
    print("\n$ " + " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Train giọng của bạn bằng VieNeu-TTS LoRA (cần GPU NVIDIA).")
    ap.add_argument("--name", required=True, help='tên giọng hiển thị trong app, ví dụ "Giọng của tôi"')
    ap.add_argument("--dataset", required=True, help="thư mục có metadata.csv và raw_audio/")
    ap.add_argument("--data", default="data", help="thư mục data của Voice Studio (mặc định ./data)")
    ap.add_argument("--epochs", type=float, default=3.0)
    ap.add_argument("--r", type=int, default=16, help="dung lượng LoRA (giọng khó hoặc data nhiều: 32)")
    ap.add_argument("--description", default="", help='mô tả, ví dụ "Nam · Bắc · Phong cách tự nhiên"')
    ap.add_argument("--gender", default="", choices=["", "male", "female"])
    ap.add_argument("--low-vram", action="store_true", default=True, help="batch nhỏ + gradient checkpointing (mặc định bật, hợp GPU 6 GB)")
    ap.add_argument("--no-low-vram", dest="low_vram", action="store_false")
    ap.add_argument("--prepare-only", action="store_true", help="chỉ kiểm tra và chuẩn bị dữ liệu (chạy được trên CPU)")
    args = ap.parse_args()

    ds = Path(args.dataset).resolve()
    slug = slugify(args.name)
    out_dir = Path(args.data).resolve() / "trained" / slug

    print(f"== Kiểm tra dữ liệu: {ds}")
    rows, problems = check_dataset(ds)
    usable = [r for r in rows if 3.0 <= r[2] <= 15.0]
    minutes = sum(r[2] for r in usable) / 60
    print(f"   {len(usable)} câu dùng được, tổng {minutes:.1f} phút")
    for p in problems[:20]:
        print("   ! " + p)
    if len(problems) > 20:
        print(f"   ! ... và {len(problems) - 20} vấn đề khác")
    if len(usable) < 20:
        raise SystemExit("Quá ít dữ liệu: cần ít nhất vài chục câu (khuyên dùng 100-300 câu, 10-30 phút).")
    if minutes < 10:
        print("   ! Dưới 10 phút: vẫn train được nhưng giọng có thể chưa giống. Nên thu thêm.")

    try:
        import peft  # noqa: F401
        import torch
    except ImportError:
        raise SystemExit("Chưa cài gói train. Chạy scripts\\setup_finetune.ps1 trước.")
    if not args.prepare_only:
        if not torch.cuda.is_available():
            raise SystemExit("Train cần GPU NVIDIA (CUDA). Máy này không có hoặc chưa nhận GPU.")
        print(f"   GPU: {torch.cuda.get_device_name(0)}, "
              f"{torch.cuda.get_device_properties(0).total_memory / 2**30:.1f} GB VRAM")

    ft = ensure_tools()
    py = sys.executable
    # VieNeu's scripts refuse paths outside their working directory, so run them from the
    # folder that holds both the dataset and the output.
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        work = Path(os.path.commonpath([ds, out_dir]))
    except ValueError:
        raise SystemExit(f"Dữ liệu ({ds}) và thư mục data ({out_dir.parents[1]}) phải nằm cùng một ổ đĩa. "
                         "Hãy chép thư mục dữ liệu vào trong thư mục voice-studio.")
    t0 = time.time()

    print("\n== Bước 1/3: chuẩn bị dữ liệu (phiên âm, mã hoá âm thanh) ...")
    run([py, ft / "prepare_dataset.py", "--dataset-dir", ds], cwd=work)
    if args.prepare_only:
        print(f"\nXong bước chuẩn bị: {ds / 'train.parquet'}")
        return

    print("\n== Bước 2/3: train LoRA trên GPU (có thể mất 20-90 phút) ...")
    runs = out_dir / "runs"
    cmd = [py, ft / "train_lora.py", "--data", ds / "train.parquet", "--run", slug, "--output-dir", runs,
           "--epochs", args.epochs, "--r", args.r, "--alpha", args.r * 2, "--merge"]
    if args.low_vram:
        cmd += ["--batch-size", 2, "--grad-accum", 8, "--grad-checkpoint", "--num-workers", 0]
    run(cmd, cwd=work)
    merged = runs / slug / "merged"
    if not merged.exists():
        raise SystemExit(f"Train xong nhưng không thấy model đã merge ở {merged}.")

    print("\n== Bước 3/3: đóng gói giọng ...")
    ref = pick_reference(ds, usable)
    cmd = [py, ft / "make_voice.py", "--audio", ref, "--name", args.name, "--out", merged, "--default"]
    if args.description:
        cmd += ["--description", args.description]
    if args.gender:
        cmd += ["--gender", args.gender]
    run(cmd, cwd=work)

    final = out_dir / "model"
    if final.exists():
        shutil.rmtree(final)
    shutil.move(str(merged), str(final))
    shutil.copy2(ref, out_dir / "ref.wav")
    info = {"name": args.name, "slug": slug, "created": time.time(), "clips": len(usable),
            "minutes": round(minutes, 1), "epochs": args.epochs, "r": args.r, "vieneu_commit": VIENEU_COMMIT}
    (out_dir / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nXong sau {(time.time() - t0) / 60:.0f} phút. Model: {final}")
    print("Khởi động lại Voice Studio, giọng mới nằm ở tab “Đã train”.")
    print(f"(Có thể xoá {runs} để tiết kiệm dung lượng: chỉ là checkpoint trung gian.)")


if __name__ == "__main__":
    main()
