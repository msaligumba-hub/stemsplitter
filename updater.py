"""
Automatic updates from GitHub.

On start the app reads version.json from the GitHub repository. If it lists a
newer version, the app offers to update: it downloads the latest app files
(a few hundred KB, not the AI engine), replaces them, installs any new
libraries if needed, and restarts.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = "msaligumba-hub/stemsplitter"
BRANCH = "main"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/version.json"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"

# App files the updater may replace (never .venv, settings, or your songs)
UPDATE_EXTS = {".py", ".txt", ".bat", ".ico", ".json", ".md", ".sh", ".icns"}
SKIP_DIRS = {".github", "installer", ".venv", "__pycache__"}

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


def parse_version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "StemSplitter-Updater",
                                               "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check(current: str) -> dict | None:
    """Return {"version", "notes"} if GitHub has a newer version, else None."""
    data = json.loads(_get(f"{VERSION_URL}?t={int(time.time())}", timeout=8).decode("utf-8"))
    latest = str(data.get("version", "0"))
    if parse_version(latest) > parse_version(current):
        return {"version": latest, "notes": data.get("notes", "")}
    return None


def apply(app_dir: Path, status=lambda s: None) -> bool:
    """Download and install the latest app files. Returns True if new
    libraries must be installed (requirements changed)."""
    status("Downloading update...")
    blob = _get(ZIP_URL, timeout=60)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    names = zf.namelist()
    if not names:
        raise RuntimeError("The update download was empty.")
    root = names[0].split("/")[0] + "/"

    old_req = (app_dir / "requirements.txt").read_text(encoding="utf-8", errors="ignore") \
        if (app_dir / "requirements.txt").exists() else ""
    old_con = (app_dir / "constraints.txt").read_text(encoding="utf-8", errors="ignore") \
        if (app_dir / "constraints.txt").exists() else ""

    files = []
    for n in names:
        if not n.startswith(root) or n.endswith("/"):
            continue
        rel = n[len(root):]
        parts = rel.split("/")
        if len(parts) != 1 or parts[0] in SKIP_DIRS:
            continue  # only top-level app files
        if Path(rel).suffix.lower() not in UPDATE_EXTS:
            continue
        files.append((n, rel))
    if not any(rel == "app.py" for _, rel in files):
        raise RuntimeError("The update package looks incomplete, so nothing was changed.")

    status("Installing update...")
    for n, rel in files:
        data = zf.read(n)
        target = app_dir / rel
        tmp = target.with_name(target.name + ".new")
        tmp.write_bytes(data)
        tmp.replace(target)

    new_req = (app_dir / "requirements.txt").read_text(encoding="utf-8", errors="ignore")
    new_con = (app_dir / "constraints.txt").read_text(encoding="utf-8", errors="ignore") \
        if (app_dir / "constraints.txt").exists() else ""
    return new_req != old_req or new_con != old_con


def restart(app_dir: Path, needs_libraries: bool):
    """Start the updated app (after installing new libraries if needed)."""
    if sys.platform == "darwin":
        if needs_libraries:
            # installs the new libraries, then reopens the app by itself
            subprocess.Popen(["/bin/bash", str(app_dir / "install_mac.sh"), "--update"],
                             cwd=str(app_dir), start_new_session=True)
        else:
            subprocess.Popen([sys.executable, str(app_dir / "app.py")], cwd=str(app_dir),
                             start_new_session=True)
        return
    if sys.platform != "win32":
        subprocess.Popen([sys.executable, str(app_dir / "app.py")], cwd=str(app_dir))
        return
    if needs_libraries:
        # Visible window so you can see the library install progress.
        subprocess.Popen(["cmd", "/c", str(app_dir / "setup.bat"), "/update"],
                         cwd=str(app_dir), creationflags=NEW_CONSOLE)
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        exe = str(pyw if pyw.exists() else sys.executable)
        subprocess.Popen([exe, str(app_dir / "app.py")], cwd=str(app_dir), creationflags=NO_WINDOW)
