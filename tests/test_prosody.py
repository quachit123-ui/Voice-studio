"""Prosody tags: [pause Nms], [slow]…[/slow], [emphasis]…[/emphasis] (and the Vietnamese names)."""
import numpy as np

from voice_studio import prosody
from voice_studio.engine import split_text
from voice_studio.jobs import make_chunks

from test_studio import client, job_state, speech, wav


def wav_bytes():
    return wav(speech(6.0))

SR = 24_000
TEXT = ("On January 5, 1998, Lee Eun-sun stood in line at a bank in Seoul. [pause 270ms] She worked there. "
        "[pause 320ms] But this time, she was waiting to sell a handful of tiny gold rings. [pause 310ms]\n\n"
        "[slow]They were gifts from her son's first birthday.[/slow] [pause 500ms]\n\n"
        "By then, South Korea was selling cars. [pause 280ms] So how had it come to this? [pause 230ms] "
        "[emphasis]Why did the country need a baby's birthday present?[/emphasis] [pause 480ms]")


def tone(seconds, freq=200.0, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_tags_are_parsed():
    segs = prosody.parse(TEXT)
    assert [s.get("pause") for s in segs if "pause" in s] == [0.27, 0.32, 0.31, 0.5, 0.28, 0.23, 0.48]
    texts = [s for s in segs if "text" in s]
    assert texts[3] == {"text": "They were gifts from her son's first birthday.", "fx": ("slow",), "style": ""}
    assert texts[-1]["fx"] == ("emphasis",)
    assert not any("[" in s["text"] for s in texts)
    vi = prosody.parse("[nhấn]Xin chào[/nhấn] [ngắt 1,5 giây] [cười] nhé [chậm]một [emphasis]hai[/emphasis]")
    assert [{k: v for k, v in x.items() if k not in ("style", "join")} for x in vi] == [
        {"text": "Xin chào", "fx": ("emphasis",)}, {"pause": 1.5}, {"text": "[cười] nhé", "fx": ()},
        {"text": "một", "fx": ("slow",)}, {"text": "hai", "fx": ("emphasis", "slow")}]
    assert prosody.parse("a [PAUSE 2s] b [pause 99s]")[1] == {"pause": 2.0}
    assert prosody.parse("a [pause 99s]")[-1] == {"pause": prosody.MAX_PAUSE}
    assert not prosody.has_tags("Ôi trời [cười].") and prosody.has_tags("a [pause 1s]")


def test_long_tagged_text_is_cut_between_sentences_only():
    chunks = make_chunks(TEXT, 2)
    assert len(chunks) == 4
    assert chunks[1].startswith("But this time") and "[slow]They were gifts" in chunks[1]
    for c in chunks:  # every chunk ends on its pause, and its spans are whole
        assert prosody.ends_with_pause(c)
        assert c.count("[slow]") == c.count("[/slow]") and c.count("[emphasis]") == c.count("[/emphasis]")
    plain = "Đây là một câu thử khá dài, đủ dài để không bị gộp với câu đứng ngay sau nó. " * 3
    assert make_chunks(plain, 2) == [" ".join(split_text(plain)[:2]), split_text(plain)[2]]  # untagged: as before


def test_stretch_keeps_the_pitch():
    x = tone(1.0, 220)
    y = prosody.stretch(x, SR, 0.85)
    assert abs(len(y) - len(x) / 0.85) < SR * 0.01
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    assert abs(np.argmax(spec) * SR / len(y) - 220) < 3
    assert prosody.stretch(x, SR, 1.0) is not None and len(prosody.stretch(x, SR, 1.0)) == len(x)


def test_render_puts_exact_pauses_and_effects():
    read_texts = []

    def read(texts, styles):
        read_texts.extend(texts)
        silence = np.zeros(int(0.2 * SR), np.float32)  # the model's own silence at both ends: trimmed
        return [np.concatenate([silence, tone(1.0), silence]) for _ in texts]

    out = prosody.render("One. [pause 500ms] [slow]Two.[/slow] Three. [emphasis]four[/emphasis] [pause 1s]",
                         read, lambda: SR)
    assert read_texts == ["One.", "Two.", "Three.", "four"]  # one batch, no tags
    hop = SR // 100  # loudness in 10 ms frames: where speech starts and stops
    n = len(out) // hop
    loud = np.sqrt(np.mean(out[:n * hop].reshape(n, hop) ** 2, axis=1)) > 0.01
    edges = np.flatnonzero(np.diff(np.concatenate([[0], loud.astype(int), [0]]))) * hop
    gaps = [(edges[i + 1] - edges[i]) / SR for i in range(1, len(edges) - 1, 2)]
    assert abs(gaps[0] - 0.5) < 0.03     # the pause asked for (the model's own silence is trimmed)
    assert abs(gaps[1] - prosody.DEFAULT_GAP) < 0.03    # no tag: the normal gap between sentences
    spans = [(edges[i + 1] - edges[i]) / SR for i in range(0, len(edges) - 1, 2)]
    assert abs(spans[1] - 1.0 / prosody.SLOW_RATE) < 0.03
    assert np.max(np.abs(out[edges[-2]:edges[-1]])) > 0.3 * 1.2  # emphasis is louder
    assert abs((len(out) - edges[-1]) / SR - 1.0) < 0.03  # ends on its 1 s pause


def test_tags_work_through_the_app(tmp_path):
    c, engines = client(tmp_path)
    r = c.post("/api/tts", json={"text": "Một. [pause 400ms] [chậm]Hai.[/chậm]", "voice_id": "preset:Hải Đăng"})
    assert r.status_code == 200, r.text
    assert [s["text"] for s in engines["vieneu"].seen[-2:]] == ["Một.", "Hai."]
    assert r.json()["text"] == "Một. [pause 400ms] [chậm]Hai.[/chậm]"
    assert c.post("/api/tts", json={"text": "[pause 1s]", "voice_id": "preset:Hải Đăng"}).status_code == 400

    j = c.post("/api/jobs", json={"text": TEXT, "voice_id": "preset:Hải Đăng"}).json()
    done = job_state(c, j["id"], "done")
    assert done["entry"]["text"] == TEXT
    assert not any("[" in s["text"] for s in engines["vieneu"].seen)


STYLED = ("[emotion:Calm, curious.] One sentence here. [pause 200ms] Two sentence here. Three sentence here.\n\n"
          "[emotion:Lively.] [fast]Four sentence here.[/fast] Five sentence here. [emotion:] Six sentence here.")


def test_emotion_sets_the_style_up_to_the_next_one():
    parts = [s for s in prosody.parse(STYLED) if "text" in s]
    assert [p["style"] for p in parts] == ["Calm, curious.", "Calm, curious.", "Lively.", "Lively.", ""]
    assert parts[2] == {"text": "Four sentence here.", "fx": ("fast",), "style": "Lively."}
    assert len(prosody.stretch(tone(1.0), SR, prosody.FAST_RATE)) < SR * 0.92
    # every chunk of a long job carries the style it starts in
    chunks = make_chunks(STYLED, 2)
    again = [s for c in chunks for s in prosody.parse(c) if "text" in s]
    assert [(p["text"], p["style"]) for p in again] == [(t, st) for p in parts for t, st in
                                                       [(x, p["style"]) for x in split_text(p["text"])]]
    assert [ch.split("]")[0] for ch in chunks] == ["[emotion:Calm, curious.", "[emotion:Lively.", "Six sentence here."]


def test_style_reaches_qwen_only(tmp_path):
    c, engines = client(tmp_path)
    q = engines["qwen"]
    vid = c.post("/api/voices", data={"name": "En", "engine": "qwen", "ref_text": "Hello there."},
                 files={"file": ("a.wav", wav_bytes(), "audio/wav")}).json()["id"]
    r = c.post("/api/tts", json={"text": STYLED, "voice_id": vid, "engine": "qwen"})
    assert r.status_code == 200, r.text
    assert [x["style"] for x in q.seen[-5:]] == ["Calm, curious.", "Calm, curious.", "Lively.", "Lively.", ""]
    assert not any("[" in x["text"] for x in q.seen)
    r = c.post("/api/tts", json={"text": STYLED, "voice_id": "preset:Hải Đăng"})
    assert r.status_code == 200 and "style" not in engines["vieneu"].seen[-1] or not engines["vieneu"].seen[-1]["style"]


def test_speed_slider(tmp_path):
    clip = lambda texts, styles: [tone(1.0) for _ in texts]
    slow = prosody.render("One. [pause 500ms] Two.", clip, lambda: SR, 0.8)
    assert abs(len(slow) / SR - (2 / 0.8 + 0.5 - 2 * prosody.KEEP)) < 0.05  # speech slower, the pause as asked
    c, _ = client(tmp_path)
    text = "Đây là một câu thử khá dài để đo tốc độ đọc."
    say = lambda **kw: c.post("/api/tts", json={"text": text, "voice_id": "preset:Hải Đăng", **kw})
    base = say().json()
    fast = say(speed=1.25).json()
    assert base["speed"] == 1 and abs(fast["duration"] - base["duration"] / 1.25) < 0.05
    assert say(speed=3).status_code == 422
    # A finished take at another speed: a copy, always worked out from the take that was read
    a = c.post(f"/api/history/{base['id']}/speed", json={"speed": 0.8}).json()
    b = c.post(f"/api/history/{a['id']}/speed", json={"speed": 1.25}).json()
    assert b["source_id"] == base["id"] and abs(b["duration"] - base["duration"] / 1.25) < 0.05
    assert abs(a["duration"] - base["duration"] / 0.8) < 0.05 and len(c.get("/api/history").json()) == 4
    assert c.get(f"/api/history/{b['id']}/audio").status_code == 200
    assert c.post("/api/history/h_000000000000/speed", json={"speed": 0.8}).status_code == 404
    j = c.post("/api/jobs", json={"text": text, "voice_id": "preset:Hải Đăng", "speed": 0.8}).json()
    assert abs(job_state(c, j["id"], "done")["entry"]["duration"] - a["duration"]) < 0.05


def test_tag_inside_a_sentence_does_not_cut_it():
    from voice_studio.dataset import Word
    text = "They gave Iran [emphasis]a reactor[/emphasis], a small one. [slow]Then it ended.[/slow]"
    u = prosody.utterances(prosody.parse(text))
    assert [x["text"] for x in u] == ["They gave Iran a reactor, a small one.", "Then it ended."]
    assert make_chunks(text + " " + text, 1)[0] == "They gave Iran [emphasis]a reactor[/emphasis], a small one."
    # Titles and new paragraphs are not the middle of a sentence
    assert len(prosody.utterances(prosody.parse("A title\n\n[slow]Then this.[/slow]"))) == 2

    quiet = lambda s: np.zeros(int(s * SR), np.float32)
    clip = np.concatenate([tone(1.0), quiet(0.05), tone(0.8), quiet(0.05), tone(1.0)])  # Iran | a reactor | a small one
    heard = [Word(0, .3, " They"), Word(.3, .6, " gave"), Word(.6, .97, " Iran"), Word(1.0, 1.2, " a"),
             Word(1.2, 1.8, " reactor,"), Word(1.85, 2.1, " a"), Word(2.1, 2.4, " small"), Word(2.4, 2.9, " one.")]
    one = "They gave Iran [emphasis]a reactor[/emphasis], a small one."
    out = prosody.render(one, lambda t, s: [clip], lambda: SR, align=lambda a, sr: heard)
    assert abs(len(out) / SR - (2.05 + 0.85 / prosody.EMPH_RATE)) < 0.04  # only those words are slower: no gap
    level = lambda a, b: np.max(np.abs(out[int(a * SR):int(b * SR)]))
    assert level(0.1, 0.9) < 0.31 and level(1.2, 1.7) > 0.36 and level(2.2, 2.8) < 0.31
    # Words not found in the audio, or no recogniser: the sentence as it was read
    for align in (None, lambda a, sr: [], lambda a, sr: 1 / 0):
        assert len(prosody.render(one, lambda t, s: [clip], lambda: SR, align=align)) == len(clip)
