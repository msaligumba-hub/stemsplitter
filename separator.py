"""
Stem separation engine (wraps the open-source Demucs model).

Runs on the NVIDIA GPU when available, otherwise on the CPU (much slower).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import sys

import numpy as np
import soundfile as sf

# Started without a console (desktop shortcut): progress bars printed by the
# model downloader would crash on a missing stdout/stderr, so give them a sink.
if sys.stdout is None or sys.stderr is None:
    _sink = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _sink
    if sys.stderr is None:
        sys.stderr = _sink

# Friendly names and display order for each stem.
STEM_LABELS = {
    "vocals": "Vocals",
    "drums": "Drums",
    "bass": "Bass",
    "guitar": "Guitar",
    "piano": "Keys",
    "other": "Other",
}
STEM_ORDER = ["vocals", "drums", "bass", "guitar", "piano", "other"]

MODELS = {
    "Best: 6 stems, RoFormer (cleanest guitar & keys)": "roformer_6s",
    "Fast: 6 stems, Demucs": "htdemucs_6s",
    "Fast: 4 stems, Demucs (vocals, drums, bass, other)": "htdemucs_ft",
}
# (Demucs random shifts, RoFormer overlap)
QUALITY = {
    "Normal": (1, 2),
    "Max (about 2-3x slower)": (3, 4),
}

AUDIO_TYPES = (".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma", ".aiff", ".aif", ".opus")


class Cancelled(Exception):
    pass


def safe_name(name: str) -> str:
    keep = []
    for ch in name:
        if ch.isalnum() or ch in " ._-(),'&!":
            keep.append(ch)
        else:
            keep.append("_")
    out = "".join(keep).strip(" .")
    return out or "song"


def device_info() -> tuple[str, str]:
    """Return (torch device string, human readable label)."""
    import torch

    if torch.cuda.is_available():
        name = torch.cuda.get_device_name(0)
        return "cuda", f"GPU: {name}"
    if sys.platform == "darwin" and getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps", "GPU: Apple Silicon"
    return "cpu", "CPU only (no supported GPU found): splitting is slower, Fast mode recommended"


def load_audio(path: str, samplerate: int) -> np.ndarray:
    """Load any audio file as float32 stereo, shape (channels=2, samples)."""
    data = None
    sr = None
    try:
        data, sr = sf.read(path, dtype="float32", always_2d=True)  # (n, ch)
    except Exception:
        data = None

    if data is None:
        from tools import ffmpeg_exe

        ffmpeg = ffmpeg_exe()
        if not ffmpeg:
            raise RuntimeError(
                "This file type can't be opened directly.\n\n"
                "Convert it to MP3 or WAV first, or run setup.bat again."
            )
        cmd = [ffmpeg, "-v", "error", "-i", path, "-f", "f32le", "-ac", "2",
               "-ar", str(samplerate), "-"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(cmd, capture_output=True, creationflags=flags)
        if proc.returncode != 0 or not proc.stdout:
            raise RuntimeError("FFmpeg could not read this file:\n" + proc.stderr.decode(errors="ignore")[-500:])
        data = np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, 2)
        sr = samplerate

    if data.shape[0] == 0:
        raise RuntimeError("The audio file is empty.")

    # Channels -> stereo
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    data = np.ascontiguousarray(data.T)  # (2, n)

    if sr != samplerate:
        import torch
        import julius

        t = torch.from_numpy(data)
        t = julius.resample_frac(t, int(sr), int(samplerate))
        data = t.numpy()
    return data.astype(np.float32, copy=False)


class _ProgressHook:
    """Replaces demucs' tqdm so we can report progress and support Cancel."""

    def __init__(self, on_chunk: Callable[[int, int], None], cancel: threading.Event):
        self.on_chunk = on_chunk
        self.cancel = cancel

    def tqdm(self, iterable, **_kw):
        items = list(iterable)
        total = len(items)
        hook = self

        def gen():
            for i, item in enumerate(items):
                if hook.cancel.is_set():
                    raise Cancelled()
                yield item
                hook.on_chunk(i + 1, total)
        return gen()


class Separator:
    def __init__(self):
        self._models = {}
        self._lock = threading.Lock()
        self.device, self.device_label = device_info()
        self._roformer = None

    def release(self):
        """Free GPU memory used by the RoFormer models (after a batch)."""
        if self._roformer is not None:
            self._roformer.release()

    def get_model(self, name: str, status: Callable[[str], None]):
        with self._lock:
            if name not in self._models:
                from demucs.pretrained import get_model

                status("Loading AI model (first time downloads it, please wait)...")
                for stream in ("stdout", "stderr"):
                    if getattr(sys, stream) is None:
                        setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
                model = get_model(name)
                model.eval()
                self._models[name] = model
            return self._models[name]

    def separate(
        self,
        song_path: str,
        out_root: str,
        model_name: str = "htdemucs_6s",
        quality: tuple = (1, 2),
        status: Callable[[str], None] = lambda s: None,
        progress: Callable[[float], None] = lambda p: None,
        cancel: Optional[threading.Event] = None,
        title: Optional[str] = None,
        source: Optional[str] = None,
    ) -> Path:
        """Split one song. Returns the folder containing the stem WAV files."""
        cancel = cancel or threading.Event()
        title = title or Path(song_path).stem
        try:
            return self._separate(song_path, out_root, model_name, quality, status, progress,
                                  cancel, title, source)
        except Cancelled:
            raise
        except Exception as e:
            # Apple GPU can't run every step yet: retry on the CPU, and stay there
            if self.device != "mps":
                raise
            status(f"Apple GPU couldn't run this step, retrying on the CPU ({e.__class__.__name__})...")
            self.device, self.device_label = "cpu", "CPU (Apple GPU fallback)"
            self._models.clear()
            if self._roformer is not None:
                self._roformer.release()
                self._roformer = None
            return self._separate(song_path, out_root, model_name, quality, status, progress,
                                  cancel, title, source)

    def _separate(self, song_path, out_root, model_name, quality, status, progress, cancel,
                  title, source) -> Path:
        if model_name == "roformer_6s":
            return self._separate_roformer(song_path, out_root, quality[1], status, progress,
                                           cancel, title, source)
        return self._separate_demucs(song_path, out_root, model_name, quality[0], status,
                                     progress, cancel, title, source)

    def _separate_roformer(self, song_path, out_root, overlap, status, progress, cancel,
                           title, source) -> Path:
        import roformer_engine as R

        if self._roformer is None:
            self._roformer = R.RoformerEngine(self.device)
        status("Reading audio...")
        sr = 44100
        mix = load_audio(song_path, sr).T.copy()  # (n, 2)
        if float(np.abs(mix).max()) < 1e-6:
            raise RuntimeError("The song seems to be silent.")
        try:
            stems = self._roformer.separate(mix, sr, overlap, status, progress, cancel)
        except R.Cancelled:
            raise Cancelled()
        finally:
            if self.device == "cuda":
                import torch
                torch.cuda.empty_cache()
        status("Saving stems...")
        return self._save(stems, sr, out_root, title, song_path, source, "roformer_6s", overlap)

    def _save(self, stems: dict, sr: int, out_root, title, song_path, source, model_name, q) -> Path:
        out_dir = Path(out_root) / safe_name(title)
        out_dir.mkdir(parents=True, exist_ok=True)
        names = list(stems)
        order = [s for s in STEM_ORDER if s in names] + [s for s in names if s not in STEM_ORDER]
        for stem in order:
            arr = np.clip(stems[stem], -1.0, 1.0)
            sf.write(str(out_dir / f"{stem}.wav"), arr, sr, subtype="PCM_16")
        meta = {
            "title": title,
            "source_file": str(source or song_path),
            "model": model_name,
            "quality": q,
            "samplerate": sr,
            "stems": order,
            "created": time.strftime("%Y-%m-%d %H:%M"),
        }
        (out_dir / "stems.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return out_dir

    def _separate_demucs(self, song_path, out_root, model_name, shifts, status, progress,
                         cancel, title, source) -> Path:
        import torch
        import demucs.apply as dapply
        from demucs.apply import BagOfModels, apply_model

        model = self.get_model(model_name, status)
        if cancel.is_set():
            raise Cancelled()

        status("Reading audio...")
        wav = load_audio(song_path, model.samplerate)
        mix = torch.from_numpy(wav)
        ref = mix.mean(0)
        mean, std = ref.mean(), ref.std()
        if float(std) < 1e-8:
            raise RuntimeError("The song seems to be silent.")
        mix = (mix - mean) / std

        n_models = len(model.models) if isinstance(model, BagOfModels) else 1
        passes = n_models * max(1, shifts)
        state = {"pass": 0}

        def on_chunk(done, total):
            if done == 1 and state["pass"] < passes:
                state["pass"] += 1
            frac = ((state["pass"] - 1) + done / total) / passes
            progress(min(frac, 1.0))

        status("Separating instruments...")
        original_tqdm = dapply.tqdm
        dapply.tqdm = _ProgressHook(on_chunk, cancel)
        try:
            with torch.no_grad():
                sources = apply_model(
                    model, mix[None], device=self.device, shifts=shifts,
                    split=True, overlap=0.25, progress=True, num_workers=0,
                )[0]
        finally:
            dapply.tqdm = original_tqdm
            if self.device == "cuda":
                torch.cuda.empty_cache()

        if cancel.is_set():
            raise Cancelled()

        sources = sources * std + mean
        sources = sources.clamp(-1.0, 1.0).cpu().numpy()  # (stems, 2, n)

        status("Saving stems...")
        stems = {name: sources[i].T for i, name in enumerate(model.sources)}
        out_dir = self._save(stems, model.samplerate, out_root, title, song_path, source,
                             model_name, shifts)
        progress(1.0)
        return out_dir


def list_library(out_root: str) -> list[dict]:
    """Every separated song in the output folder, newest first."""
    root = Path(out_root)
    items = []
    if not root.is_dir():
        return items
    for d in root.iterdir():
        meta_file = d / "stems.json"
        if d.is_dir() and meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            stems = [s for s in meta.get("stems", []) if (d / f"{s}.wav").is_file()]
            if not stems:
                continue
            meta["stems"] = stems
            meta["folder"] = str(d)
            meta["mtime"] = meta_file.stat().st_mtime
            items.append(meta)
    items.sort(key=lambda m: m["mtime"], reverse=True)
    return items
