"""Engine switch (VieNeu / Qwen3), per-engine cloning, and the Phòng thu giọng dataset API."""
import io
import time

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from voice_studio.dataset import Word, segment_words, sentence_cut, trim_silence
from voice_studio.engine import FakeEngine, split_text
from voice_studio.server import create_app


def speech(seconds: float, sr: int = 16000, lead: float = 0.0, tail: float = 0.0) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    x = (0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    return np.concatenate([np.zeros(int(lead * sr), np.float32), x, np.zeros(int(tail * sr), np.float32)])


def wav(x: np.ndarray, sr: int = 16000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV")
    return buf.getvalue()


def client(tmp_path):
    engines = {"vieneu": FakeEngine("vieneu"), "qwen": FakeEngine("qwen", presets=False)}
    c = TestClient(create_app(tmp_path, engines=engines))
    c.__enter__()
    for _ in range(50):
        if c.get("/api/status").json()["state"] == "ready":
            break
        time.sleep(0.05)
    return c, engines


def wait_for(fn, timeout=5.0):
    t = time.time()
    while time.time() - t < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


# ---------- engines ----------
def test_engine_switch_and_qwen_rules(tmp_path):
    c, engines = client(tmp_path)
    ids = [e["id"] for e in c.get("/api/status").json()["engines"]]
    assert ids == ["vieneu", "qwen"]
    assert c.post("/api/engines/qwen/activate").status_code == 200
    wait_for(lambda: engines["qwen"].state == "ready")
    assert c.post("/api/engines/nope/activate").status_code == 404

    # Qwen3 has no presets and no trained voices: clear errors, not a crash.
    r = c.post("/api/tts", json={"text": "Hi", "voice_id": "preset:Hải Đăng", "engine": "qwen"})
    assert r.status_code == 400 and "Giọng của tôi" in r.json()["detail"]

    # A voice cloned for Qwen3 gets its reference transcript (typed here) passed to the engine.
    v = c.post("/api/voices", data={"name": "Eng", "engine": "qwen", "ref_text": "Hello there, this is me."},
               files={"file": ("r.wav", wav(speech(5)), "audio/wav")}).json()
    assert v["engine"] == "qwen" and v["ref_text"] == "Hello there, this is me."
    r = c.post("/api/tts", json={"text": "Good morning.", "voice_id": v["id"], "engine": "qwen"})
    assert r.status_code == 200, r.text
    assert r.json()["engine_id"] == "qwen"
    assert engines["qwen"].seen[-1]["ref_text"] == "Hello there, this is me."
    # The same text through VieNeu goes to the VieNeu engine.
    assert c.post("/api/tts", json={"text": "Xin chào", "voice_id": "preset:Hải Đăng"}).json()["engine_id"] == "vieneu"


def test_qwen_clone_without_text_is_transcribed(tmp_path):
    c, engines = client(tmp_path)
    v = c.post("/api/voices", data={"name": "Eng", "engine": "qwen"},
               files={"file": ("r.wav", wav(speech(5)), "audio/wav")}).json()
    got = wait_for(lambda: next(x for x in c.get("/api/voices").json()["custom"] if x["id"] == v["id"]).get("ref_text"))
    assert got == "Lời mẫu nhận dạng tự động."
    # VieNeu clones do not need a transcript, so none is made.
    v2 = c.post("/api/voices", data={"name": "Việt"}, files={"file": ("r.wav", wav(speech(5)), "audio/wav")}).json()
    assert v2["engine"] == "vieneu" and "ref_text" not in v2


def job_state(c, jid, want, timeout=30.0):
    return wait_for(lambda: (j := c.get(f"/api/jobs/{jid}").json())["state"] == want and j, timeout)


def test_long_text_runs_as_a_background_job(tmp_path):
    c, engines = client(tmp_path)
    text = "Đây là một câu thử để chia đoạn cho văn bản dài. " * 90  # ~4500 chars: over the /api/tts limit
    assert c.post("/api/tts", json={"text": text, "voice_id": "preset:Hải Đăng"}).status_code == 422
    j = c.post("/api/jobs", json={"text": text, "voice_id": "preset:Hải Đăng"}).json()
    assert j["total"] >= 4 and j["state"] in ("queued", "running")
    done = job_state(c, j["id"], "done")
    assert done["done"] == done["total"] and done["entry"]["text"] == text.strip()
    assert c.get("/api/history").json()[0]["id"] == done["entry"]["id"]
    assert c.get(f"/api/history/{done['entry']['id']}/audio").status_code == 200
    assert not (tmp_path / "jobs" / j["id"]).exists()  # chunk files are cleaned up
    assert c.post("/api/jobs", json={"text": "a" * 30001, "voice_id": "preset:Hải Đăng"}).status_code == 422
    # Qwen3 has no presets: refused up front, not when the job runs.
    assert c.post("/api/jobs", json={"text": "Hi.", "voice_id": "preset:Hải Đăng", "engine": "qwen"}).status_code == 400


def test_system_meters(tmp_path):
    c, _ = client(tmp_path)
    m = c.get("/api/system").json()
    assert m["cpu"]["name"] and 0 <= m["cpu"]["percent"] <= 100 and m["cpu"]["threads"] >= 1
    assert 0 < m["ram"]["used_gb"] <= m["ram"]["total_gb"]
    assert m["gpu"] is None or m["gpu"]["used_gb"] <= m["gpu"]["total_gb"]


def test_sentences_per_batch_setting(tmp_path):
    c, engines = client(tmp_path)
    q = lambda: next(e for e in c.get("/api/status").json()["engines"] if e["id"] == "qwen")["batch"]
    assert q() == {"value": 3, "recommended": 3, "max": 8, "custom": False}
    assert c.post("/api/engines/qwen/batch", json={"value": 6}).json()["batch"]["value"] == 6
    assert c.post("/api/engines/qwen/batch", json={"value": 9}).status_code == 422
    assert c.post("/api/engines/vieneu/batch", json={"value": 2}).status_code == 400  # VieNeu chunks itself
    # Jobs cut the text into chunks of exactly one batch.
    v = c.post("/api/voices", data={"name": "Eng", "engine": "qwen", "ref_text": "Hello there, this is me."},
               files={"file": ("r.wav", wav(speech(5)), "audio/wav")}).json()
    text = "This is one sentence that is long enough to stand on its own here. " * 24
    j = c.post("/api/jobs", json={"text": text, "voice_id": v["id"], "engine": "qwen"}).json()
    assert j["total"] == -(-len(split_text(text)) // 6)
    # Kept across restarts; null goes back to the recommended number.
    c2, _ = client(tmp_path)
    assert c2.get("/api/status").json()["engines"][1]["batch"]["value"] == 6
    assert c2.post("/api/engines/qwen/batch", json={"value": None}).json()["batch"] == q() | {"value": 3, "custom": False}


def test_failed_job_retries_from_the_failed_chunk(tmp_path):
    c, engines = client(tmp_path)
    fake = engines["vieneu"]
    real, calls = fake._synthesize, []

    def flaky(text, *a):
        calls.append(text)
        if len(calls) in (2, 3):  # chunk 2 fails twice: past its one automatic retry
            raise RuntimeError("GPU hiccup")
        return real(text, *a)

    fake._synthesize = flaky
    text = "Câu số một của bài. " * 40
    j = c.post("/api/jobs", json={"text": text, "voice_id": "preset:Hải Đăng"}).json()
    err = job_state(c, j["id"], "error")
    assert err["done"] == 1 and "Đoạn 2/" in err["error"]
    before = len(calls)
    assert c.post(f"/api/jobs/{j['id']}/retry").json()["state"] in ("queued", "running")
    done = job_state(c, j["id"], "done")
    assert len(calls) - before == done["total"] - 1  # chunk 1 was not read again
    # Cancelling a queued or failed job works; a finished one stays finished.
    assert c.post(f"/api/jobs/{j['id']}/cancel").json()["state"] == "done"


def test_sentence_cut_ends_reference_after_a_full_sentence():
    def words(*items):
        return [Word(s, e, t) for s, e, t in items]

    # Already ends a sentence: keep the whole clip.
    assert sentence_cut(words((0, 1, " Hello"), (1.2, 2, " there."))) is None
    # Stops mid-sentence: cut between the last full sentence and the next word.
    got = sentence_cut(words((0, 1, " Look"), (1.2, 4, " family."), (4.4, 5, " At"), (5.2, 6, " its")))
    assert got == (4.2, "Look family.")
    # No full sentence long enough: clone from the voice alone.
    assert sentence_cut(words((0, 1, " Short."), (1.2, 2, " and"), (2.2, 3, " cut"))) == (0.0, "")
    assert sentence_cut(words((0, 1, " no"), (1.2, 5, " stop"))) == (0.0, "")


def test_typed_text_longer_than_the_clip_is_cut_where_the_audio_stops():
    # The clip was trimmed at 15 s mid-sentence; the typed text is the whole recording.
    heard = [Word(0, 1, " teaching"), Word(1, 2, " kids"), Word(2, 3, " is"), Word(3, 4, " fun"),
             Word(4, 5, " every"), Word(5, 6, " child"), Word(6, 7, " finds"), Word(7, 7.5, " confidently")]
    typed = "Teaching kids is fun. Every child finds... confidently and joyfully. That's how it begins."
    sr = 1000
    wav = np.full(8 * sr, 0.5, dtype="float32")
    wav[int(7.1 * sr):int(7.4 * sr)] = 0.0  # the real pause sits later than Whisper's word times
    from voice_studio.dataset import typed_words
    got = sentence_cut(typed_words(heard, typed), wav=wav, sr=sr)
    assert got[1] == "Teaching kids is fun. Every child finds..."
    assert 7.1 <= got[0] <= 7.4
    # Typed text that the clip covers to its end keeps the whole clip.
    assert sentence_cut(typed_words(heard[:4], "Teaching kids is fun.")) is None


def test_split_text_keeps_pieces_short():
    text = "First sentence. " * 30 + "A very long run on sentence " * 20
    parts = split_text(text, limit=240)
    assert all(len(p) <= 240 for p in parts) and " ".join(parts).split() == text.split()


# ---------- dataset ----------
def test_dataset_record_edit_and_metadata(tmp_path):
    c, _ = client(tmp_path)
    assert c.get("/api/dataset").json()["items"] == []
    added = c.post("/api/dataset/texts", json={"texts": ["Câu thứ nhất.", "  ", "The second one."]}).json()["added"]
    assert [a["text"] for a in added] == ["Câu thứ nhất.", "The second one."]
    a, b = added

    # Too short once the silence is trimmed.
    r = c.put(f"/api/dataset/items/{a['id']}/audio", files={"file": ("t.wav", wav(speech(1.5, lead=2, tail=2)), "audio/wav")})
    assert r.status_code == 400
    # A good take: leading and trailing silence trimmed.
    r = c.put(f"/api/dataset/items/{a['id']}/audio", files={"file": ("t.wav", wav(speech(5, lead=1.5, tail=2)), "audio/wav")})
    assert r.status_code == 200, r.text
    assert 5 <= r.json()["duration"] <= 5.5 and r.json()["lang"] == "vi"

    meta = tmp_path / "dataset" / "metadata.csv"
    assert meta.read_text(encoding="utf-8") == f"{a['id']}.wav|Câu thứ nhất.\n"  # b has no audio yet
    assert c.get(f"/api/dataset/items/{a['id']}/audio").headers["content-type"] == "audio/wav"

    c.patch(f"/api/dataset/items/{a['id']}", json={"text": "Câu thứ nhất, đã sửa."})
    assert "đã sửa" in meta.read_text(encoding="utf-8")
    c.patch(f"/api/dataset/items/{a['id']}", json={"use": False})
    assert meta.read_text(encoding="utf-8") == ""
    s = c.get("/api/dataset").json()["summary"]
    assert s["total"] == 2 and s["pending"] == 1 and s["used"] == 0

    assert c.delete(f"/api/dataset/items/{a['id']}").status_code == 200
    assert not (tmp_path / "dataset" / "raw_audio" / f"{a['id']}.wav").exists()
    assert c.patch("/api/dataset/items/c_000000000000", json={"text": "x"}).status_code == 404
    assert c.get("/api/dataset/items/..%2F..%2Fx/audio").status_code == 404


def test_dataset_import_long_file(tmp_path):
    c, _ = client(tmp_path)
    j = c.post("/api/dataset/import", files={"file": ("long.wav", wav(speech(40)), "audio/wav")}).json()
    assert j["state"] in ("queued", "running")
    done = wait_for(lambda: next((x for x in c.get("/api/dataset").json()["jobs"] if x["state"] in ("done", "error")), None))
    assert done["state"] == "done", done
    items = c.get("/api/dataset").json()["items"]
    assert len(items) == done["added"] >= 5
    assert all(3 <= it["duration"] <= 15 and it["source"] == "import" and it["origin"] == "long.wav" for it in items)
    assert any("chữ số" in it["review"] for it in items)  # the fake transcript has a "25" in it
    assert not list((tmp_path / "dataset" / "imports").iterdir())  # the upload is removed afterwards
    lines = (tmp_path / "dataset" / "metadata.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(items)


def test_existing_metadata_is_adopted(tmp_path):
    d = tmp_path / "dataset"
    (d / "raw_audio").mkdir(parents=True)
    sf.write(d / "raw_audio" / "cau001.wav", speech(4), 16000)
    (d / "metadata.csv").write_text("file_name|text\ncau001.wav|Câu có sẵn.\nmissing.wav|Thiếu file.\n", encoding="utf-8")
    c, _ = client(tmp_path)
    items = c.get("/api/dataset").json()["items"]
    assert [(i["file"], i["text"]) for i in items] == [("cau001.wav", "Câu có sẵn.")]


# ---------- cutting ----------
def test_segment_words_cuts_at_sentence_ends():
    words, t = [], 0.0
    for k in range(60):  # 6 sentences of 10 words, 0.4 s per word, a 0.6 s pause between sentences
        last = k % 10 == 9
        words.append(Word(t, t + 0.3, " cuối." if last else " từ"))
        t += 0.4 + (0.6 if last else 0)
    clips = segment_words(words, t + 1)
    assert clips and all(3 <= b - a <= 15 for a, b, _ in clips)
    assert all(ws[-1].text.strip().endswith(".") for _a, _b, ws in clips)
    assert sum(len(ws) for _a, _b, ws in clips) == 60
    for (a1, b1, _), (a2, _b2, _) in zip(clips, clips[1:]):
        assert b1 <= a2  # no overlap between clips


def test_trim_silence():
    x = speech(3, lead=1, tail=1)
    y = trim_silence(x, 16000)
    assert 3.0 <= len(y) / 16000 <= 3.5


# ---------- Làm bài hát ----------
def test_song_is_made_listed_downloaded_and_deleted(tmp_path):
    from voice_studio.music import guess_duration

    c, _ = client(tmp_path)
    assert c.get("/api/music/status").json()["available"]
    # Nothing to make: no style and no lyrics.
    assert c.post("/api/music/songs", json={"caption": "", "lyrics": ""}).status_code == 400
    lyrics = "[Verse]\nMột\nHai\n\n[Chorus]\nBa\nBốn"
    j = c.post("/api/music/songs", json={"title": "Chiều mưa", "caption": "piano ballad", "lyrics": lyrics}).json()
    assert j["duration"] == guess_duration(lyrics, False) == 38  # 4 sung lines, tags not counted
    done = wait_for(lambda: (x := c.get(f"/api/music/jobs/{j['id']}").json())["state"] == "done" and x)
    assert done and done["entry"]["title"] == "Chiều mưa" and done["entry"]["seed"] == 1
    songs = c.get("/api/music/songs").json()
    assert [s["id"] for s in songs] == [j["id"]]
    r = c.get(f"/api/music/songs/{j['id']}/audio?download=1")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and "attachment" in r.headers["content-disposition"]
    # Instrumental: lyrics ignored, default length.
    k = c.post("/api/music/songs", json={"caption": "lofi", "lyrics": "la la", "instrumental": True}).json()
    assert k["duration"] == 90
    assert c.delete(f"/api/music/songs/{j['id']}").json()["ok"]
    assert c.get(f"/api/music/songs/{j['id']}/audio").status_code == 404
    assert c.get("/api/music/jobs/s_000000000000").status_code == 404


def test_singer_is_learned_and_sings_songs(tmp_path):
    c, _ = client(tmp_path)
    assert c.get("/api/music/status").json()["rvc_available"]
    short = {"files": ("a.wav", wav(speech(5.0)), "audio/wav")}
    assert c.post("/api/music/singers", data={"name": "Tôi", "consent": "true"}, files=short).status_code == 400
    one_min = [("files", ("a.wav", wav(speech(40.0)), "audio/wav")), ("files", ("b.wav", wav(speech(25.0)), "audio/wav"))]
    assert c.post("/api/music/singers", data={"name": "Tôi"}, files=one_min).status_code == 400  # no consent
    g = c.post("/api/music/singers", data={"name": "Tôi", "consent": "true"}, files=one_min).json()
    assert g["minutes"] == 1.1 and g["files"] == 2
    wait_for(lambda: c.get("/api/music/singers").json()[0]["state"] == "ready")

    body = {"title": "Mưa", "caption": "ballad", "lyrics": "[Verse]\nMột\nHai", "singer": g["id"], "pitch": -3}
    j = c.post("/api/music/songs", json=body).json()
    e = wait_for(lambda: (x := c.get(f"/api/music/jobs/{j['id']}").json())["state"] == "done" and x["entry"])
    assert e["singer_name"] == "Tôi" and e["pitch"] == -3 and e["orig"]
    assert c.get(f"/api/music/songs/{j['id']}/audio?orig=1").status_code == 200
    # Sing it again at another pitch, then delete the first song: the copy keeps its own files.
    k = c.post(f"/api/music/songs/{j['id']}/revoice", json={"singer": g["id"], "pitch": 2}).json()
    e2 = wait_for(lambda: (x := c.get(f"/api/music/jobs/{k['id']}").json())["state"] == "done" and x["entry"])
    assert e2["pitch"] == 2 and e2["lyrics"] == body["lyrics"] and e2["title"] == "Mưa · Tôi"
    c.delete(f"/api/music/songs/{j['id']}")
    assert c.get(f"/api/music/songs/{k['id']}/audio?orig=1").status_code == 200
    assert c.delete(f"/api/music/singers/{g['id']}").json()["ok"]
    assert c.post("/api/music/songs", json=body).status_code == 404


def test_page_files_are_revalidated(tmp_path):
    c, _ = client(tmp_path)
    assert c.get("/music.js").headers["cache-control"] == "no-cache"
    assert c.get("/api/music/status").headers.get("cache-control") != "no-cache"


def test_typed_text_runs_past_a_clip_that_ends_a_sentence(tmp_path):
    # A 63 s recording trimmed to 15 s right at a full stop, with the text of all of it: Qwen3 must only
    # get the words that are in the clip, or it reads the rest into every sentence.
    c, engines = client(tmp_path)
    heard = "Lời mẫu nhận dạng tự động."  # what FakeTranscriber hears
    v = c.post("/api/voices", data={"name": "Brian", "engine": "qwen", "ref_text": heard + " Câu này không có trong đoạn mẫu."},
               files={"file": ("r.wav", wav(speech(5)), "audio/wav")}).json()
    r = c.post("/api/tts", json={"text": "Good morning.", "voice_id": v["id"], "engine": "qwen"})
    assert r.status_code == 200 and engines["qwen"].seen[-1]["ref_text"] == heard


def test_scrap_of_the_next_sentence_is_cut_off_the_reference():
    from voice_studio.dataset import stray_tail
    sr = 16000
    clip = np.concatenate([speech(5, sr, tail=0.7), 0.1 * np.random.default_rng(0).normal(size=int(0.2 * sr)).astype("float32")])
    assert 5.0 < stray_tail(clip, sr, after=4.9) < 5.7           # "...decline.    S"
    assert stray_tail(speech(5, sr, tail=0.7), sr, after=4.9) is None  # only silence after the last word
    assert stray_tail(clip, sr, after=5.95) is None              # that sound is the last word itself
