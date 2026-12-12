"""Voice Studio in a window of its own (Windows and macOS): no browser tab, no console window.

Windows: started by WINDOWS-2-CHAY.bat / the desktop shortcut with pythonw.exe (WebView2).
macOS: started by "Voice Studio.app", which scripts/make_mac_app.sh builds at install time (WKWebView).

Runs the same server as `voice-studio` on 127.0.0.1 in a background thread and shows the page only once
the server answers; closing the window stops everything. If a Voice Studio is already running on the
port (the browser version, or another window), the window just shows that one.

macOS limits of the window, handled here:
- The microphone: a WKWebView inside a plain Python process cannot ask macOS for the microphone, so
  recording opens the same page in the default browser (the server keeps running while the window is open).
- Downloads: WKWebView would play a WAV instead of saving it, so download links open a Save dialog here.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from email.message import Message
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.getenv("VS_PORT", "7861"))
URL = f"http://127.0.0.1:{PORT}/"
ICON = Path(__file__).resolve().parent / "assets" / "icon.png"
MAC = sys.platform == "darwin"
log = logging.getLogger("voice_studio")

LOADING = """<!doctype html><meta charset="utf-8"><body style="margin:0;height:100vh;display:grid;
place-items:center;background:#141110;color:#e8e2dc;font:16px system-ui,-apple-system,'Segoe UI',sans-serif">
<div style="text-align:center"><div style="font-size:22px;font-weight:700;margin-bottom:10px">
<span style="color:#e0452b">&#9679;</span> Voice Studio</div><div style="opacity:.7">Đang khởi động...</div>
</div></body>"""

# Injected into every page on macOS (see the module docstring).
MAC_SHIM = r"""(() => {
  if (window.__vsApp) return; window.__vsApp = true;
  const api = () => (window.pywebview && window.pywebview.api) || null;
  if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = async () => {
    const a = api(); if (a) a.open_browser(location.pathname + location.search);
    throw new Error('Cửa sổ app trên Mac chưa dùng được micro, nên trang này vừa mở trong trình duyệt: hãy thu âm ở đó. ' +
      'Giữ cửa sổ app mở trong lúc thu.');
  };
  document.addEventListener('click', e => {
    const el = e.target.closest && e.target.closest('a[href]'); if (!el) return;
    const u = new URL(el.href, location.href);
    if (u.origin !== location.origin) { e.preventDefault(); const a = api(); if (a) a.open_browser(u.href); return; }
    if (el.hasAttribute('download') || u.searchParams.get('download') === '1') {
      e.preventDefault(); const a = api(); if (a) a.save(u.pathname + u.search);
    }
  }, true);
})();"""


def answering(timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def local_url(target: str) -> str | None:
    """The URL to open for a path of this app ("/studio.html") or a public web link; None for anything else."""
    if target.startswith("/") and not target.startswith("//"):
        return URL.rstrip("/") + target
    u = urllib.parse.urlsplit(target)
    if u.scheme in ("http", "https") and u.netloc:
        return target
    return None


def attachment_name(disposition: str | None, fallback: str) -> str:
    """File name from a Content-Disposition header (plain or RFC 5987 filename*), safe to save as."""
    name = None
    if disposition:
        m = Message()
        m["content-disposition"] = disposition
        name = m.get_filename()
    name = Path(name or fallback).name.strip()
    return name or fallback


class Api:
    """Exposed to the page as window.pywebview.api (macOS shim)."""

    def __init__(self) -> None:
        self._window = None

    def open_browser(self, target: str) -> bool:
        url = local_url(str(target))
        if url:
            webbrowser.open(url)
        return bool(url)

    def save(self, path: str) -> str:
        path = str(path)
        if not path.startswith("/api/"):
            return "bad path"
        import webview

        try:
            with urllib.request.urlopen(URL.rstrip("/") + path, timeout=120) as r:
                data = r.read()
                name = attachment_name(r.headers.get("Content-Disposition"),
                                       Path(urllib.parse.urlsplit(path).path).name or "voice-studio")
            picked = self._window.create_file_dialog(webview.SAVE_DIALOG,
                                                     directory=str(Path.home() / "Downloads"), save_filename=name)
            if not picked:
                return "cancelled"
            dest = Path(picked[0] if isinstance(picked, (list, tuple)) else picked)
            dest.write_bytes(data)
            log.info("Saved %s", dest)
            return "saved"
        except Exception as e:  # shown nowhere else: keep it in the log
            log.exception("Save failed for %s", path)
            return f"error: {e}"


def name_mac_app() -> None:
    """Show "Voice Studio" (not "Python") in the menu bar; the Dock icon is set by webview.start(icon=...)."""
    try:
        from Foundation import NSBundle

        bundle = NSBundle.mainBundle()
        info = bundle.localizedInfoDictionary() or bundle.infoDictionary()
        if info is not None:
            info["CFBundleName"] = "Voice Studio"
    except Exception:
        pass


def main() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # models are on disk already; do not wait on the network
    data = Path(os.getenv("VS_DATA", str(ROOT / "data")))
    data.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # pythonw.exe: no console, so log to a file
        log_f = open(data / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log_f
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr,
                        force=True)
    log.info("Voice Studio window starting")
    if MAC:
        name_mac_app()

    server = None
    if not answering():
        import uvicorn

        from .server import create_app

        app = create_app(data)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning",
                                               log_config=None))
        threading.Thread(target=server.run, daemon=True).start()

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True  # Windows: "Tải WAV" and voice export open a Save dialog
    api = Api()
    window = webview.create_window("Voice Studio", html=LOADING, width=1280, height=800, min_size=(900, 600),
                                   background_color="#141110", maximized=True, js_api=api if MAC else None)
    api._window = window
    if MAC:
        def shim() -> None:
            if window.get_current_url() and window.get_current_url().startswith(URL):
                window.evaluate_js(MAC_SHIM)

        window.events.loaded += shim

    def open_page() -> None:
        deadline = time.time() + 300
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
    # The PNG icon is for the macOS Dock only: on Windows WinForms needs an .ico and crashes on a PNG.
    webview.start(open_page, private_mode=False, storage_path=str(data / "webview"),
                  icon=str(ICON) if MAC and ICON.exists() else None)
    log.info("Voice Studio window closed")
    if server is not None:
        server.should_exit = True
    os._exit(0)  # model threads hold the GPU; do not wait for them


if __name__ == "__main__":
    main()
