"""The app window's helpers and the macOS app bundle (built here on Linux: only its layout and scripts)."""
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from voice_studio.desktop import URL, attachment_name, local_url

ROOT = Path(__file__).resolve().parent.parent


def test_local_url_only_opens_this_app_or_web_links():
    assert local_url("/studio.html") == URL + "studio.html"
    assert local_url("/?x=1") == URL + "?x=1"
    assert local_url("https://tailscale.com/download") == "https://tailscale.com/download"
    for bad in ("//evil.example/x", "file:///etc/passwd", "javascript:alert(1)", "studio.html", ""):
        assert local_url(bad) is None


def test_attachment_name():
    assert attachment_name('attachment; filename="v_abc.zip"', "x") == "v_abc.zip"
    assert attachment_name("attachment; filename*=utf-8''Gi%E1%BB%8Dng%20m%E1%BB%9Bi.wav", "x") == "Giọng mới.wav"
    assert attachment_name('attachment; filename="../../etc/passwd"', "x") == "passwd"
    assert attachment_name(None, "audio") == "audio"


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell: execute bits and paths")
def test_make_mac_app(tmp_path):
    work = tmp_path / "Voice Studio copy"  # a space in the path, as in "E:\VS voice" or ~/Documents/My Apps
    (work / "scripts").mkdir(parents=True)
    (work / "voice_studio" / "assets").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "make_mac_app.sh", work / "scripts")
    shutil.copy(ROOT / "voice_studio" / "assets" / "icon.icns", work / "voice_studio" / "assets")
    subprocess.run(["bash", str(work / "scripts" / "make_mac_app.sh")], check=True, capture_output=True)
    app = work / "Voice Studio.app" / "Contents"
    info = plistlib.loads((app / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "VoiceStudio" and info["CFBundleIconFile"] == "icon"
    assert (app / "Resources" / "icon.icns").stat().st_size > 1000
    launcher = app / "MacOS" / "VoiceStudio"
    assert launcher.stat().st_mode & 0o111
    subprocess.run(["bash", "-n", str(launcher)], check=True)
    # The launcher remembers the install folder, quoted for the space.
    out = subprocess.run(["bash", "-c", f'eval "$(grep ^ROOT= {launcher.as_posix()!r})"; echo "$ROOT"'],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == str(work)
