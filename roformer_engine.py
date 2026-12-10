"""
"Best" separation: BS-RoFormer models (via the audio-separator package).

Two passes:
  1. A dedicated vocal model pulls the vocals out cleanly.
  2. BS-RoFormer SW splits what's left into drums, bass, guitar, keys, other.
     Anything it still hears as vocals is added back to the vocal stem, so the
     stems always add up to the original song.
"""
from __future__ import annotations

import gc
import logging
import os
import threading
from typing import Callable

import numpy as np

from tools import MODELS_DIR, ffmpeg_exe

def _ensure_diffq():
    """audio-separator imports the 'diffq' library even though our models never
    use it. It can't be installed on Macs without Apple's developer tools, so
    when it's missing we register a stand-in that only errors if actually used."""
    try:
        import diffq  # noqa: F401
    except ImportError:
        import sys
        import types

        stub = types.ModuleType("diffq")

        class _NotAvailable:
            def __init__(self, *a, **k):
                raise RuntimeError("diffq is not installed (not needed by Stem Splitter's models)")

        def _restore(*a, **k):
            raise RuntimeError("diffq is not installed (not needed by Stem Splitter's models)")

        stub.DiffQuantizer = stub.UniformQuantizer = _NotAvailable
        stub.restore_quantized_state = _restore
        sys.modules["diffq"] = stub


_ensure_diffq()

VOCAL_MODEL = "vocals_mel_band_roformer.ckpt"   # ~910 MB, downloaded once
SIX_STEM_MODEL = "BS-Roformer-SW.ckpt"          # ~700 MB, downloaded once


class Cancelled(Exception):
    pass


_devnull = open(os.devnull, "w", encoding="utf-8")


def _make_reporter(on_progress: Callable[[str, float], None], cancel: threading.Event):
    import tqdm as _tqdm

    class Reporter(_tqdm.tqdm):
        def __init__(self, *a, **k):
            k["file"] = _devnull
            k["mininterval"] = 0.25
            super().__init__(*a, **k)

        def __iter__(self):
            for item in super().__iter__():
                if cancel.is_set():
                    raise Cancelled()
                yield item

        def update(self, n=1):
            if cancel.is_set():
                raise Cancelled()
            return super().update(n)

        def display(self, *a, **k):
            if self.total:
                try:
                    on_progress(self.unit or "", min(1.0, self.n / self.total))
                except Exception:
                    pass
            return True

    return Reporter


class RoformerEngine:
    def __init__(self, device: str):
        self.device = device
        self._seps: dict = {}
        self._overlap = None

    def _patch(self, reporter):
        import audio_separator.separator.separator as s_mod
        import audio_separator.separator.architectures.mdxc_separator as m_mod
        from audio_separator.separator import Separator

        s_mod.tqdm = reporter
        m_mod.tqdm = reporter
        # We provide our own FFmpeg; skip the package's console-window check.
        Separator.check_ffmpeg_installed = lambda self: None

    def _get(self, model: str, overlap: int, status: Callable[[str], None]):
        if self._overlap != overlap:
            self.release()
            self._overlap = overlap
        if model not in self._seps:
            from audio_separator.separator import Separator

            ffmpeg_exe()
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            status("Loading AI model (first time downloads it, about 1.6 GB total)...")
            sep = Separator(
                log_level=logging.WARNING,
                model_file_dir=str(MODELS_DIR),
                normalization_threshold=1.0,
                use_autocast=(self.device == "cuda"),
                mdxc_params={"segment_size": 256, "override_model_segment_size": False,
                             "batch_size": 1, "overlap": overlap, "pitch_shift": 0},
            )
            if self.device == "cpu":
                import torch

                sep.torch_device = sep.torch_device_cpu or torch.device("cpu")
                sep.torch_device_mps = None
            sep.load_model(model_filename=model)
            self._seps[model] = sep
        return self._seps[model]

    def release(self):
        self._seps.clear()
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def separate(self, mix: np.ndarray, sr: int, overlap: int,
                 status: Callable[[str], None], progress: Callable[[float], None],
                 cancel: threading.Event) -> dict[str, np.ndarray]:
        """mix: (samples, 2) float32 at 44.1 kHz. Returns stem name -> (samples, 2)."""
        stage = {"lo": 0.0, "hi": 0.4, "label": ""}

        def on_progress(unit, frac):
            if unit.endswith("B"):  # model download
                status(f"Downloading AI model (first time only)... {int(frac * 100)}%")
                progress(frac)
            else:
                progress(stage["lo"] + (stage["hi"] - stage["lo"]) * frac)

        self._patch(_make_reporter(on_progress, cancel))

        # Pass 1: vocals
        stage.update(lo=0.0, hi=0.4)
        vsep = self._get(VOCAL_MODEL, overlap, status)
        if cancel.is_set():
            raise Cancelled()
        status("Pass 1 of 2: isolating vocals...")
        progress(0.0)
        out1 = vsep.separate_numpy(mix, sr)
        vocals = out1["vocals"]
        instrumental = out1.get("other")
        if instrumental is None:
            instrumental = out1.get("instrumental", mix[: len(vocals)] - vocals)

        # Pass 2: instruments
        stage.update(lo=0.4, hi=1.0)
        isep = self._get(SIX_STEM_MODEL, overlap, status)
        if cancel.is_set():
            raise Cancelled()
        status("Pass 2 of 2: separating drums, bass, guitar, keys...")
        out2 = isep.separate_numpy(instrumental, sr)

        n = min(len(vocals), *(len(v) for v in out2.values()))
        stems = {k: v[:n] for k, v in out2.items()}
        stems["vocals"] = vocals[:n] + stems.get("vocals", np.zeros_like(vocals[:n]))
        progress(1.0)
        return stems
