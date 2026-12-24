"""Prosody tags in the text: pauses, slow / fast passages, emphasis and a spoken style.

    She worked there. [pause 320ms] [slow]They were gifts.[/slow] [emphasis]Why?[/emphasis]

The models read plain text, so the tags never reach them: the text is cut at the tags, each part is
read on its own (all parts of a chunk in one batch), then the parts are joined with the exact pauses
asked for and the slow / emphasised parts are time-stretched (pitch kept) and made a little louder.
Vietnamese names work too: [ngắt 300ms], [chậm]…[/chậm], [nhanh]…[/nhanh], [nhấn]…[/nhấn].

[emotion:Calm, curious.] sets how the text after it is spoken, up to the next [emotion:…] (empty to
stop). Only Qwen3 follows it, and gently: its cloned voices were not trained on instructions.
Other bracketed words, such as VieNeu's [cười], are left in the text for the model.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

import numpy as np

from .engine import split_text

PAUSE_RE = r"\[\s*(?:pause|break|ngắt|nghỉ)\s*(\d+(?:[.,]\d+)?)\s*(ms|s|giây)?\s*\]"
SPAN_NAMES = {"slow": "slow", "chậm": "slow", "fast": "fast", "nhanh": "fast", "emphasis": "emphasis",
              "nhấn": "emphasis"}
SPAN_RE = r"\[\s*(/?)\s*(slow|chậm|fast|nhanh|emphasis|nhấn)\s*\]"
STYLE_RE = r"\[\s*(?:emotion|style|cảm xúc|giọng)\s*:([^\]]*)\]"
TAG_RE = re.compile(f"{PAUSE_RE}|{SPAN_RE}|{STYLE_RE}", re.IGNORECASE)
MAX_STYLE = 300

DEFAULT_GAP = 0.35    # silence between parts with no pause tag between them (about what the model leaves)
KEEP = 0.03           # kept of the model's silence at each end of a part: soft starts and ends stay whole
MAX_PAUSE = 10.0
SLOW_RATE = 0.85      # [slow]: 85 % of the speed
FAST_RATE = 1.12      # [fast]
EMPH_RATE = 0.93      # [emphasis]: a little slower...
EMPH_GAIN_DB = 2.5    # ...and louder
MIN_SPEED, MAX_SPEED = 0.7, 1.4  # the page's speed slider: past this the voice sounds processed


def has_tags(text: str) -> bool:
    return TAG_RE.search(text) is not None


def _pause_sec(value: str, unit: Optional[str]) -> float:
    v = float(value.replace(",", "."))
    sec = v if (unit or "ms").lower() in ("s", "giây") else v / 1000
    return min(max(sec, 0.0), MAX_PAUSE)


def parse(text: str) -> list[dict]:
    """[{"text": str, "fx": ("slow",…), "style": str} | {"pause": seconds}], neighbouring text alike merged.

    A span left open runs to the end of the text; a closing tag with nothing open is ignored."""
    out: list[dict] = []
    open_fx: list[str] = []
    style = ""

    def add_text(s: str) -> None:
        s = re.sub(r"[ \t]+", " ", s)
        if not s.strip():
            return
        fx = tuple(sorted(set(open_fx)))
        if out and "text" in out[-1] and out[-1]["fx"] == fx and out[-1]["style"] == style:
            out[-1]["text"] += s
        else:
            out.append({"text": s, "fx": fx, "style": style})

    pos = 0
    for m in TAG_RE.finditer(text):
        add_text(text[pos:m.start()])
        pos = m.end()
        if m.group(5) is not None:
            style = re.sub(r"\s+", " ", m.group(5)).strip()[:MAX_STYLE]
        elif m.group(1) is not None:
            sec = _pause_sec(m.group(1), m.group(2))
            if out and "pause" in out[-1]:
                out[-1]["pause"] = min(out[-1]["pause"] + sec, MAX_PAUSE)
            else:
                out.append({"pause": sec})
        else:
            name = SPAN_NAMES[m.group(4).lower()]
            if m.group(3):
                if name in open_fx:
                    open_fx.reverse(); open_fx.remove(name); open_fx.reverse()  # the innermost one
            else:
                open_fx.append(name)
    add_text(text[pos:])
    for seg in out:
        if "text" in seg:
            seg["text"] = seg["text"].strip()
    return out


def _tag(seg: dict, style: str = "") -> str:
    """seg as tagged text again; `style` is the style already in force where it goes."""
    if "pause" in seg:
        return f"[pause {round(seg['pause'] * 1000)}ms]"
    s = seg["text"]
    for fx in seg["fx"]:
        s = f"[{fx}]{s}[/{fx}]"
    return s if seg["style"] == style else f"[emotion:{seg['style']}] {s}"


def make_chunks(text: str, per: int) -> list[str]:
    """Chunks of about `per` sentences for a long job, cut only between sentences: tags stay whole.

    A pause right after the last sentence of a chunk stays in that chunk (the chunk then ends on it)."""
    units: list[dict] = []
    for seg in parse(text):
        if "pause" in seg:
            units.append(seg)
        else:
            units += [{"text": s, "fx": seg["fx"], "style": seg["style"]} for s in split_text(seg["text"])]
    chunks: list[list[dict]] = [[]]
    count = 0
    for u in units:
        if "text" in u and count == per:
            chunks.append([])
            count = 0
        chunks[-1].append(u)
        count += "text" in u
    out = []
    for c in chunks:
        if not any("text" in u for u in c):
            continue
        tags, style = [], ""
        for u in c:
            tags.append(_tag(u, style))
            style = u.get("style", style)
        out.append(" ".join(tags))
    return out


def ends_with_pause(chunk: str) -> bool:
    segs = parse(chunk)
    return bool(segs) and "pause" in segs[-1]


# ---------- audio ----------
def trim(audio: np.ndarray, sr: int, keep: float = KEEP, floor_db: float = -45.0) -> np.ndarray:
    """Cut the model's silence at both ends, so a pause tag sets the whole gap."""
    a = np.asarray(audio, np.float32).reshape(-1)
    hop = max(1, int(sr * 0.01))
    n = len(a) // hop
    if n < 3:
        return a
    rms = np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    loud = np.nonzero(20 * np.log10(rms / (rms.max() + 1e-12)) > floor_db)[0]
    if not len(loud):
        return a
    pad = int(keep * sr)
    return a[max(0, loud[0] * hop - pad): min(len(a), (loud[-1] + 1) * hop + pad)]


def stretch(audio: np.ndarray, sr: int, rate: float) -> np.ndarray:
    """Change the speed, not the pitch (WSOLA). rate < 1 is slower."""
    x = np.asarray(audio, np.float32).reshape(-1)
    win = int(sr * 0.03) // 2 * 2
    if abs(rate - 1) < 1e-3 or len(x) < 2 * win:
        return x
    hs, tol = win // 2, win // 4               # output hop; how far a frame may move to line up
    ha = hs * rate                              # input hop
    w = np.hanning(win + 1)[:win].astype(np.float32)
    xp = np.pad(x, (tol, win + 2 * tol))
    n_out = int(len(x) / rate)
    y = np.zeros(n_out + 2 * win, np.float32)
    wsum = np.zeros_like(y)
    prev, k = tol, 0
    while k * hs + win <= len(y):
        nominal = int(round(k * ha)) + tol
        if nominal + win + tol > len(xp):
            break
        if k == 0:
            best = nominal
        else:  # the frame that best continues what was just written
            target = xp[prev + hs: prev + hs + win]
            region = xp[nominal - tol: nominal + tol + win]
            best = nominal - tol + int(np.argmax(np.correlate(region, target, "valid")))
        y[k * hs: k * hs + win] += xp[best: best + win] * w
        wsum[k * hs: k * hs + win] += w
        prev, k = best, k + 1
    y = np.where(wsum > 1e-3, y / np.maximum(wsum, 1e-3), 0.0).astype(np.float32)
    return y[:n_out]


def apply_fx(audio: np.ndarray, sr: int, fx: tuple, speed: float = 1.0) -> np.ndarray:
    rate, gain_db = speed, 0.0
    if "slow" in fx:
        rate *= SLOW_RATE
    if "fast" in fx:
        rate *= FAST_RATE
    if "emphasis" in fx:
        rate *= EMPH_RATE
        gain_db += EMPH_GAIN_DB
    out = stretch(audio, sr, rate)
    if gain_db and len(out):
        peak = float(np.max(np.abs(out))) or 1.0
        out = out * min(10 ** (gain_db / 20), 0.98 / peak)
    return out.astype(np.float32)


def render(text: str, read: Callable[[list[str], list[str]], list[np.ndarray]],
           sample_rate: Callable[[], int], speed: float = 1.0) -> np.ndarray:
    """Read tagged text: `read(texts, styles)` turns texts into clips (one batch); `sample_rate` is asked after.

    speed changes the speech, on top of [slow] / [fast]; pauses asked for with a tag keep their length."""
    segs = parse(text)
    parts = [s for s in segs if "text" in s]
    if not parts:
        raise ValueError("Văn bản trống (chỉ có nhãn ngữ điệu)")
    clips = iter(read([s["text"] for s in parts], [s["style"] for s in parts]))
    sr = int(sample_rate())
    out: list[np.ndarray] = []
    gap: Optional[float] = None    # silence owed before the next part; None at the start
    for s in segs:
        if "pause" in s:
            gap = (gap or 0.0) + s["pause"] if out else None  # a pause before any speech is dropped
            continue
        clip = apply_fx(trim(next(clips), sr), sr, s["fx"], speed)
        if out:
            sec = (DEFAULT_GAP if gap is None else gap) - 2 * KEEP  # the kept ends are part of the pause
            out.append(np.zeros(int(max(sec, 0.0) * sr), np.float32))
        out.append(clip)
        gap = None
    if gap:  # a pause at the very end is kept: the next chunk of a long job follows after it
        out.append(np.zeros(int(max(gap - KEEP, 0.0) * sr), np.float32))
    return np.concatenate(out) if out else np.zeros(0, np.float32)
