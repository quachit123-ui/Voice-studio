"""Voice Studio in a window of its own (Windows): no browser tab, no console window.

Started by WINDOWS-2-CHAY.bat / the desktop shortcut with pythonw.exe. Runs the same server as
`voice-studio` on 127.0.0.1 in a background thread and shows the page in a WebView2 window; closing
the window stops everything. If a Voice Studio is already running on the port (the browser version,
or another window), the window just shows that one.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.getenv("VS_PORT", "7861"))
URL = f"http://127.0.0.1:{PORT}/"

LOADING = """<!doctype html><meta charset="utf-8"><body style="margin:0;height:100vh;display:grid;
place-items:center;background:#141110;color:#e8e2dc;font:16px system-ui,'Segoe UI',sans-serif">
<div style="text-align:center"><div style="font-size:22px;font-weight:700;margin-bottom:10px">
<span style="color:#e0452b">&#9679;</span> Voice Studio</div><div style="opacity:.7">Đang khởi động...</div>
</div></body>"""


def answering(timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # models are on disk already; do not wait on the network
    data = Path(os.getenv("VS_DATA", str(ROOT / "data")))
    data.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # pythonw.exe: no console, so log to a file
        log_f = open(data / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log_f
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr,
                        force=True)
    log = logging.getLogger("voice_studio")
    log.info("Voice Studio window starting")

    server = None
    if not answering():
        import uvicorn

        from .server import create_app

        app = create_app(data)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning",
                                               log_config=None))
        threading.Thread(target=server.run, daemon=True).start()

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True  # "Tải WAV" and voice export open a Save dialog
    window = webview.create_window("Voice Studio", html=LOADING, width=1280, height=800, min_size=(900, 600),
                                   background_color="#141110", maximized=True)

    def open_page() -> None:
        deadline = time.time() + 180
        while time.time() < deadline:
            if server is not None and server.started and answering():
                break
            if server is None and answering():
                break
            if server is not None and not server.started and getattr(server, "should_exit", False):
                break
            time.sleep(0.3)
        if answering():
            window.load_url(URL)
        else:
            window.load_html(LOADING.replace("Đang khởi động...",
                                             f"Không mở được. Xem lỗi trong {data / 'app.log'}"))

    # Not private: the page's settings and the microphone permission are kept between runs.
    webview.start(open_page, private_mode=False, storage_path=str(data / "webview"))
    log.info("Voice Studio window closed")
    if server is not None:
        server.should_exit = True
    os._exit(0)  # model threads hold the GPU; do not wait for them


if __name__ == "__main__":
    main()
