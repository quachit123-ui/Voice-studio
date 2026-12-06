"""Download every model the app uses, so it can run offline afterwards.

Run by the install scripts:  uv run python -m voice_studio.setup_models
"""
from __future__ import annotations

import sys
import time


def step(title: str, fn) -> bool:
    print(f"\n== {title}", flush=True)
    t = time.time()
    try:
        fn()
        print(f"   OK ({time.time() - t:.0f} giây)", flush=True)
        return True
    except Exception as e:
        print(f"   LỖI: {type(e).__name__}: {e}", flush=True)
        return False


def vieneu() -> None:
    from vieneu import Vieneu

    Vieneu().infer("Xin chào.")


def vieneu_pytorch() -> None:
    # The PyTorch parts of VieNeu: used on the GPU and by trained voices on a Mac.
    from vieneu import Vieneu

    from .engine import cuda_available

    Vieneu(backend="pytorch", device="cuda" if cuda_available() else "cpu").infer("Xin chào.")


def qwen() -> None:
    from huggingface_hub import snapshot_download

    from .engine import qwen_choice

    repo, device, _dtype = qwen_choice()
    print(f"   {repo} (sẽ chạy trên {device})", flush=True)
    snapshot_download(repo)


def whisper() -> None:
    import os

    from faster_whisper import download_model

    download_model(os.getenv("VS_ASR_MODEL", "large-v3-turbo"))


def main() -> None:
    print("Tải model cho Voice Studio (chỉ cần làm một lần, tổng khoảng 7 GB).")
    results = [
        step("VieNeu-TTS: tiếng Việt (~600 MB)", vieneu),
        step("VieNeu-TTS bản PyTorch: GPU và giọng đã train (~1 GB)", vieneu_pytorch),
        step("Qwen3-TTS: tiếng Anh (~2-4,5 GB)", qwen),
        step("Whisper large-v3-turbo: nhận dạng chữ (~1,6 GB)", whisper),
    ]
    if all(results):
        print("\nĐã tải đủ model. Từ giờ Voice Studio chạy được khi không có mạng.")
    else:
        print("\nCó model chưa tải được (xem LỖI ở trên). Kiểm tra mạng rồi chạy lại script cài đặt.")
        sys.exit(1)


if __name__ == "__main__":
    main()
