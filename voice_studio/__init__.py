"""Voice Studio: offline text-to-speech with voice cloning."""
import os
from pathlib import Path

__version__ = "0.1.0"

# The downloaded models (VieNeu, Qwen3, Whisper: about 7 GB) live in the install folder, next to the
# app, not in the user profile on C:. Set before any Hugging Face library is imported. HF_HOME set by
# the user wins; an older install whose models are still in the default cache keeps using them.
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"


def _models_home() -> None:
    if os.getenv("HF_HOME"):
        return
    legacy = Path.home() / ".cache" / "huggingface" / "hub"
    old = legacy.is_dir() and any(legacy.glob("models--Qwen--Qwen3-TTS*")) and any(legacy.glob("models--pnnbao-ump--*"))
    if MODELS_DIR.is_dir() or not old:
        os.environ["HF_HOME"] = str(MODELS_DIR)


_models_home()
