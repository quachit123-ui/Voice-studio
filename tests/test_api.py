import io
import time

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from voice_studio.engine import FakeEngine
from voice_studio.server import create_app


def wav_bytes(seconds: float, sr: int = 16000) -> bytes:
    t = np.arange(int(seconds * sr)) / sr
    buf = io.BytesIO()
    sf.write(buf, (0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), sr, format="WAV")
    return buf.getvalue()


def client(tmp_path, password=None):
    c = TestClient(create_app(tmp_path, password=password, engine=FakeEngine()))
    c.__enter__()
    for _ in range(50):
        if c.get("/api/status").json()["state"] == "ready":
            break
        time.sleep(0.05)
    return c


def test_preset_tts_and_history(tmp_path):
    c = client(tmp_path)
    voices = c.get("/api/voices").json()
    vid = voices["presets"][0]["id"]
    r = c.post("/api/tts", json={"text": "Xin chào", "voice_id": vid})
    assert r.status_code == 200, r.text
    entry = r.json()
    assert entry["lang"] == "vi" and entry["voice"] == "Hải Đăng"
    assert c.get(f"/api/history/{entry['id']}/audio").headers["content-type"] == "audio/wav"
    assert c.delete(f"/api/history/{entry['id']}").status_code == 200
    assert c.get("/api/history").json() == []


def test_clone_export_import(tmp_path):
    c = client(tmp_path / "a")
    r = c.post("/api/voices", data={"name": "Tôi"}, files={"file": ("ref.wav", wav_bytes(5), "audio/wav")})
    assert r.status_code == 200, r.text
    v = r.json()
    assert c.post("/api/tts", json={"text": "Hello", "voice_id": v["id"]}).json()["voice"] == "Tôi"
    z = c.get(f"/api/voices/{v['id']}/export").content
    c2 = client(tmp_path / "b")
    r2 = c2.post("/api/voices/import", files={"file": ("v.zip", z, "application/zip")})
    assert r2.json()["imported"] is True
    assert c2.post("/api/voices/import", files={"file": ("v.zip", z, "application/zip")}).json()["imported"] is False


def test_rejects_short_clip_and_bad_ids(tmp_path):
    c = client(tmp_path)
    r = c.post("/api/voices", data={"name": "x"}, files={"file": ("ref.wav", wav_bytes(1), "audio/wav")})
    assert r.status_code == 400
    assert c.get("/api/voices/..%2F..%2Fetc/sample").status_code == 404
    assert c.post("/api/tts", json={"text": "hi", "voice_id": "v_000000000000"}).status_code == 404


def test_password(tmp_path):
    c = client(tmp_path, password="bimat")
    assert c.get("/api/voices").status_code == 401
    assert c.post("/api/login", json={"password": "sai"}).status_code == 401
    tok = c.post("/api/login", json={"password": "bimat"}).json()["token"]
    assert c.get("/api/voices", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert c.get(f"/api/history?token={tok}").status_code == 200


def test_trained_voice(tmp_path):
    import json

    d = tmp_path / "trained" / "giong-cua-toi"
    (d / "model").mkdir(parents=True)
    (d / "model" / "voices_v3_turbo.json").write_text("{}", encoding="utf-8")
    (d / "info.json").write_text(json.dumps({"name": "Giọng của tôi", "slug": "giong-cua-toi", "minutes": 18.5}),
                                 encoding="utf-8")
    (tmp_path / "trained" / "half-done").mkdir()  # a run that never finished is ignored
    c = client(tmp_path)
    trained = c.get("/api/voices").json()["trained"]
    assert [v["id"] for v in trained] == ["trained:giong-cua-toi"]
    assert trained[0]["usable"] is True and "path" not in trained[0]
    r = c.post("/api/tts", json={"text": "Xin chào", "voice_id": "trained:giong-cua-toi"})
    assert r.status_code == 200, r.text
    assert r.json()["voice"] == "Giọng của tôi"
    assert c.post("/api/tts", json={"text": "hi", "voice_id": "trained:khong-co"}).status_code == 404
    assert c.post("/api/tts", json={"text": "hi", "voice_id": "trained:../../x"}).status_code == 404
