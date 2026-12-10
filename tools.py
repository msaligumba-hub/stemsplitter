"""Shared helpers: app folders and a bundled FFmpeg (no separate install needed)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

if sys.platform == "win32":
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home()) / "StemSplitter"
elif sys.platform == "darwin":
    DATA_DIR = Path.home() / "Library" / "Application Support" / "StemSplitter"
else:
    DATA_DIR = Path.home() / ".local" / "share" / "StemSplitter"
MODELS_DIR = DATA_DIR / "models"
DOWNLOADS_DIR = DATA_DIR / "downloads"
BIN_DIR = DATA_DIR / "bin"

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_ffmpeg_path: str | None = None


def ffmpeg_exe() -> str | None:
    """Path to ffmpeg. Uses the copy bundled with the imageio-ffmpeg package,
    copied once as bin\\ffmpeg.exe so other libraries can find it on PATH."""
    global _ffmpeg_path
    if _ffmpeg_path and os.path.exists(_ffmpeg_path):
        return _ffmpeg_path

    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    local = BIN_DIR / name
    if not local.exists():
        src = None
        try:
            import imageio_ffmpeg

            src = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            src = shutil.which("ffmpeg")
        if src:
            try:
                BIN_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, local)
            except Exception:
                _ffmpeg_path = src
                return src
    if local.exists():
        _ffmpeg_path = str(local)
        if str(BIN_DIR) not in os.environ.get("PATH", ""):
            os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.environ.get("PATH", "")
        return _ffmpeg_path
    _ffmpeg_path = shutil.which("ffmpeg")
    return _ffmpeg_path
