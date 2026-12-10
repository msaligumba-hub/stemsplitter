"""
Practice mixer: plays all stems together with per-stem volume, mute and solo,
A-B looping, and exporting the current mix to WAV or MP3.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import soundfile as sf


class Mixer:
    def __init__(self):
        self.lock = threading.RLock()
        self.names: list[str] = []
        self.data: np.ndarray | None = None  # (stems, samples, 2) float32
        self.sr = 44100
        self.length = 0
        self.pos = 0
        self.playing = False
        self.volumes: list[float] = []
        self.mutes: list[bool] = []
        self.solos: list[bool] = []
        self.master = 1.0
        self.loop_on = False
        self.loop_a = 0          # loop points in samples of the buffer being played
        self.loop_b = 0
        self.loop_a_sec = 0.0    # loop points in song time
        self.loop_b_sec = 0.0
        self.stream = None
        self.error: str | None = None
        # speed / key
        self.orig_data: np.ndarray | None = None
        self.orig_length = 0
        self.speed = 1.0
        self.semitones = 0
        self._cache: dict = {}

    # ---------- loading ----------
    def load(self, folder: str, stems: list[str]):
        self.close()
        arrays, sr = [], None
        for s in stems:
            a, r = sf.read(str(Path(folder) / f"{s}.wav"), dtype="float32", always_2d=True)
            if a.shape[1] == 1:
                a = np.repeat(a, 2, axis=1)
            a = a[:, :2]
            if sr is None:
                sr = r
            elif r != sr:
                raise RuntimeError("Stems have different sample rates.")
            arrays.append(a)
        n = max(a.shape[0] for a in arrays)
        data = np.zeros((len(arrays), n, 2), dtype=np.float32)
        for i, a in enumerate(arrays):
            data[i, : a.shape[0]] = a
        with self.lock:
            self.names = list(stems)
            self.data = data
            self.orig_data = data
            self.orig_length = n
            self.speed, self.semitones = 1.0, 0
            self._cache = {(1.0, 0): data}
            self.sr = sr
            self.length = n
            self.pos = 0
            self.playing = False
            self.volumes = [1.0] * len(stems)
            self.mutes = [False] * len(stems)
            self.solos = [False] * len(stems)
            self.loop_on = False
            self.loop_a_sec, self.loop_b_sec = 0.0, n / sr
            self._update_loop_samples()
        self._open_stream()

    def _open_stream(self):
        self.error = None
        try:
            import sounddevice as sd

            self.stream = sd.OutputStream(
                samplerate=self.sr, channels=2, dtype="float32",
                blocksize=1024, callback=self._callback,
            )
            self.stream.start()
        except Exception as e:  # no audio device, etc.
            self.stream = None
            self.error = str(e)

    def close(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    # ---------- mixing ----------
    def gains(self) -> np.ndarray:
        any_solo = any(self.solos)
        g = []
        for v, m, s in zip(self.volumes, self.mutes, self.solos):
            audible = s if any_solo else not m
            g.append(v if audible else 0.0)
        return np.asarray(g, dtype=np.float32)

    def _render(self, start: int, end: int, gains: np.ndarray) -> np.ndarray:
        block = np.tensordot(gains, self.data[:, start:end], axes=1)
        return block * self.master

    def _callback(self, outdata, frames, _time, _status):
        with self.lock:
            if not self.playing or self.data is None:
                outdata.fill(0)
                return
            gains = self.gains()
            filled = 0
            while filled < frames:
                limit = self.loop_b if self.loop_on else self.length
                if self.pos >= limit:
                    if self.loop_on:
                        self.pos = self.loop_a
                        continue
                    self.playing = False
                    self.pos = 0
                    break
                take = min(frames - filled, limit - self.pos)
                outdata[filled: filled + take] = self._render(self.pos, self.pos + take, gains)
                self.pos += take
                filled += take
            if filled < frames:
                outdata[filled:].fill(0)
            np.clip(outdata, -1.0, 1.0, out=outdata)

    # ---------- transport ----------
    def play(self):
        with self.lock:
            if self.data is None:
                return
            if self.loop_on and not (self.loop_a <= self.pos < self.loop_b):
                self.pos = self.loop_a
            self.playing = True
        if self.stream is None:
            self._open_stream()

    def pause(self):
        with self.lock:
            self.playing = False

    def stop(self):
        with self.lock:
            self.playing = False
            self.pos = self.loop_a if self.loop_on else 0

    # Times below are SONG time (as in the original recording), whatever the speed.
    def seek_seconds(self, sec: float):
        with self.lock:
            self.pos = int(max(0, min(self.length - 1, sec / self.speed * self.sr)))

    @property
    def position_seconds(self) -> float:
        return self.pos / self.sr * self.speed if self.sr else 0.0

    @property
    def duration_seconds(self) -> float:
        return self.orig_length / self.sr if self.sr else 0.0

    def _update_loop_samples(self):
        self.loop_a = int(max(0, self.loop_a_sec / self.speed * self.sr))
        self.loop_b = int(min(self.length, self.loop_b_sec / self.speed * self.sr))
        if self.loop_b <= self.loop_a:
            self.loop_b = self.length

    def set_loop(self, a_sec: float | None = None, b_sec: float | None = None):
        with self.lock:
            if a_sec is not None:
                self.loop_a_sec = max(0.0, a_sec)
            if b_sec is not None:
                self.loop_b_sec = min(self.duration_seconds, b_sec)
            if self.loop_b_sec <= self.loop_a_sec:
                self.loop_b_sec = self.duration_seconds
            self._update_loop_samples()

    # ---------- speed / key ----------
    def render(self, speed: float, semitones: int, progress=lambda p: None, cancel=None) -> np.ndarray:
        """Make a speed/key-changed copy of every stem (runs in a background thread).
        Uses Rubber Band (via Pedalboard): tempo changes keep the pitch, key
        changes keep the tempo."""
        key = (round(speed, 3), int(semitones))
        if key in self._cache:
            return self._cache[key]
        import os
        from concurrent.futures import ThreadPoolExecutor
        import pedalboard

        src, sr = self.orig_data, self.sr
        done = [0]

        def one(i):
            if cancel is not None and cancel.is_set():
                return None
            out = pedalboard.time_stretch(np.ascontiguousarray(src[i].T), sr, stretch_factor=speed,
                                          pitch_shift_in_semitones=float(semitones), high_quality=False)
            done[0] += 1
            progress(done[0] / len(src))
            return out

        workers = max(1, min(len(src), (os.cpu_count() or 2)))
        with ThreadPoolExecutor(workers) as ex:
            outs = list(ex.map(one, range(len(src))))
        if any(o is None for o in outs):
            return None
        m = min(o.shape[1] for o in outs)
        data = np.empty((len(outs), m, 2), dtype=np.float32)
        for i, o in enumerate(outs):
            data[i] = o[:, :m].T
        # keep the original plus the two most recent versions
        for k in [k for k in self._cache if k != (1.0, 0)][:-1]:
            self._cache.pop(k, None)
        self._cache[key] = data
        return data

    def apply(self, data: np.ndarray, speed: float, semitones: int):
        """Swap in a rendered version, keeping the same spot in the song."""
        with self.lock:
            t = self.position_seconds
            self.data = data
            self.speed = speed
            self.semitones = semitones
            self.length = data.shape[1]
            self.pos = int(max(0, min(self.length - 1, t / speed * self.sr)))
            self._update_loop_samples()

    # ---------- export ----------
    def export(self, path: str, progress=lambda p: None):
        """Write the current mix (with mutes, solos and volumes) to WAV or MP3."""
        with self.lock:
            if self.data is None:
                raise RuntimeError("No song loaded.")
            gains = self.gains()
            data, sr, n, master = self.data, self.sr, self.length, self.master
        if not gains.any():
            raise RuntimeError("Every track is muted, so the export would be silent.")

        chunk = sr * 10
        ext = Path(path).suffix.lower()
        if ext == ".mp3":
            import lameenc

            enc = lameenc.Encoder()
            enc.set_bit_rate(320)
            enc.set_in_sample_rate(sr)
            enc.set_channels(2)
            enc.set_quality(2)
            with open(path, "wb") as f:
                for start in range(0, n, chunk):
                    end = min(n, start + chunk)
                    block = np.clip(np.tensordot(gains, data[:, start:end], axes=1) * master, -1, 1)
                    f.write(enc.encode((block * 32767).astype("<i2").tobytes()))
                    progress(end / n)
                f.write(enc.flush())
        else:
            with sf.SoundFile(path, "w", samplerate=sr, channels=2, subtype="PCM_16") as f:
                for start in range(0, n, chunk):
                    end = min(n, start + chunk)
                    block = np.clip(np.tensordot(gains, data[:, start:end], axes=1) * master, -1, 1)
                    f.write(block)
                    progress(end / n)
