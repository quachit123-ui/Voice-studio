"""ACE-Step song worker: run with ACE-Step's own Python, driven by Voice Studio over stdin/stdout.

ACE-Step lives in its own folder and virtual environment (its PyTorch and transformers versions differ
from Voice Studio's), so Voice Studio starts this file as a separate process:

    <ace-step>/.venv/Scripts/python.exe music_worker.py --root <ace-step>

It must not import anything from voice_studio. Requests arrive as one JSON object per line on stdin;
replies go to stdout as lines starting with "@@" (ACE-Step's libraries print their own lines there
too, which the server ignores). Tuned for small GPUs: DiT in INT8 with CPU offload, the 0.6B
language model only when a request asks for it.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback


def say(event: str, **kw) -> None:
    sys.stdout.write("@@" + json.dumps({"event": event, **kw}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="ACE-Step folder (has acestep/ and checkpoints/)")
    ap.add_argument("--model", default="acestep-v15-turbo")
    ap.add_argument("--lm-model", default="acestep-5Hz-lm-0.6B")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    sys.path.insert(0, root)
    os.chdir(root)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    t0 = time.time()
    import torch
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    big = torch.cuda.is_available() and torch.cuda.get_device_properties(0).total_memory / 2**30 >= 12
    dit = AceStepHandler()
    msg, ok = dit.initialize_service(project_root=root, config_path=args.model, device="auto",
                                     offload_to_cpu=not big, offload_dit_to_cpu=not big,
                                     quantization=None if big else "int8_weight_only", compile_model=False)
    if not ok:
        say("fatal", message=f"Không nạp được ACE-Step: {msg}")
        return
    device = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
    say("ready", seconds=round(time.time() - t0, 1), device=device)

    llm = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = req.get("id", "")
        if req.get("cmd") == "quit":
            break
        try:
            use_lm = bool(req.get("lm"))
            if use_lm and llm is None:
                from acestep.llm_inference import LLMHandler
                say("progress", id=rid, value=0.02, desc="Đang nạp mô hình ngôn ngữ...")
                llm = LLMHandler()
                msg, ok = llm.initialize(checkpoint_dir=os.path.join(root, "checkpoints"), lm_model_path=args.lm_model,
                                         backend="pt", device="auto", offload_to_cpu=not big)
                if not ok:
                    llm = None
                    raise RuntimeError(f"Không nạp được mô hình ngôn ngữ: {msg}")
            lyrics = (req.get("lyrics") or "").strip()
            instrumental = bool(req.get("instrumental")) or not lyrics
            params = GenerationParams(
                task_type="text2music", thinking=use_lm, caption=req.get("caption", ""),
                lyrics="[Instrumental]" if instrumental else lyrics, instrumental=instrumental,
                bpm=req.get("bpm") or None, keyscale=req.get("keyscale") or "", timesignature=req.get("timesignature") or "",
                vocal_language=req.get("language") or "unknown", duration=req.get("duration") or -1,
                inference_steps=8, guidance_scale=1.0, seed=int(req.get("seed", -1)))

            def progress(value, desc=None, *_a, **_k):
                say("progress", id=rid, value=float(value), desc=str(desc or ""))

            out_dir = os.path.join(root, "output", "voice-studio", rid or "song")
            seed_in = int(req.get("seed", -1))
            t = time.time()
            r = generate_music(dit, llm if use_lm else None, params=params,
                               config=GenerationConfig(batch_size=1, audio_format=req.get("format", "mp3"),
                                                       mp3_bitrate="320k", use_random_seed=seed_in < 0,
                                                       seeds=[seed_in] if seed_in >= 0 else None),
                               save_dir=out_dir, progress=progress)
            if not r.success or not r.audios:
                raise RuntimeError(r.status_message or r.error or "ACE-Step không tạo được bài")
            src = r.audios[0].get("path")
            dst = req["out"]
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            shutil.rmtree(out_dir, ignore_errors=True)
            seed = r.audios[0].get("params", {}).get("seed") if isinstance(r.audios[0].get("params"), dict) else None
            say("done", id=rid, path=dst, seconds=round(time.time() - t, 1), seed=seed)
        except Exception as e:  # report and keep serving
            traceback.print_exc(file=sys.stderr)
            say("error", id=rid, message=str(e) or type(e).__name__)


if __name__ == "__main__":
    main()
