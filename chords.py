"""
Chord and key detection.

Uses the separated stems: the chord instruments (guitar, keys, other) without
drums or vocals, plus the bass stem to find each chord's root. Steps:
  1. Beat tracking on the full mix, so chords line up with the music.
  2. Chroma (how much of each of the 12 notes is sounding) per beat.
  3. Song key from the overall chroma (Krumhansl-Schmuckler).
  4. Each beat is matched against major, minor, 7th, sus and power-chord
     shapes; chords that belong to the key get a small boost.
  5. A smoothing pass (Viterbi) so chords don't flicker beat to beat.
Results are saved as chords.json in the song folder.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NAMES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
FLAT_KEYS_MAJOR = {5, 10, 3, 8, 1, 6}      # F Bb Eb Ab Db Gb
FLAT_KEYS_MINOR = {2, 7, 0, 5, 10, 3}      # Dm Gm Cm Fm Bbm Ebm

# chord quality -> (intervals, suffix, weight for a full match)
QUALITIES = {
    "maj": ((0, 4, 7), "", 1.0),
    "min": ((0, 3, 7), "m", 1.0),
    "7": ((0, 4, 7, 10), "7", 0.92),
    "maj7": ((0, 4, 7, 11), "maj7", 0.9),
    "m7": ((0, 3, 7, 10), "m7", 0.9),
    "sus4": ((0, 5, 7), "sus4", 0.88),
    "sus2": ((0, 2, 7), "sus2", 0.86),
}
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
SR = 22050
HOP = 512


def note_name(pc: int, flats: bool) -> str:
    return (NAMES_FLAT if flats else NAMES_SHARP)[pc % 12]


def chord_label(root: int, quality: str, transpose: int = 0, flats: bool = False) -> str:
    if quality == "N":
        return "N.C."
    return note_name(root + transpose, flats) + QUALITIES[quality][1]


def key_label(key: dict, transpose: int = 0) -> str:
    if not key:
        return "?"
    pc = (key["tonic"] + transpose) % 12
    minor = key["mode"] == "minor"
    flats = pc in (FLAT_KEYS_MINOR if minor else FLAT_KEYS_MAJOR)
    return note_name(pc, flats) + ("m" if minor else "")


def uses_flats(key: dict, transpose: int = 0) -> bool:
    if not key:
        return False
    pc = (key["tonic"] + transpose) % 12
    return pc in (FLAT_KEYS_MINOR if key["mode"] == "minor" else FLAT_KEYS_MAJOR)


def _load_mono(path: Path, target_sr: int = SR) -> np.ndarray:
    import librosa

    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    y = y.mean(axis=1)
    if sr != target_sr:
        y = librosa.resample(y, orig_sr=sr, target_sr=target_sr, res_type="soxr_hq")
    return y


def detect_key(chroma_sum: np.ndarray) -> dict:
    c = chroma_sum / (chroma_sum.sum() + 1e-9)
    best = None
    for tonic in range(12):
        for mode, prof in (("major", MAJOR_PROFILE), ("minor", MINOR_PROFILE)):
            r = np.corrcoef(c, np.roll(prof, tonic))[0, 1]
            if best is None or r > best[0]:
                best = (r, tonic, mode)
    return {"tonic": int(best[1]), "mode": best[2], "confidence": float(best[0])}


def _diatonic(key: dict) -> set:
    """(root, triad quality) pairs that belong to the key."""
    t = key["tonic"]
    if key["mode"] == "major":
        steps = [(0, "maj"), (2, "min"), (4, "min"), (5, "maj"), (7, "maj"), (9, "min")]
    else:
        steps = [(0, "min"), (3, "maj"), (5, "min"), (7, "min"), (7, "maj"), (8, "maj"), (10, "maj")]
    return {((t + s) % 12, q) for s, q in steps}


def _templates():
    labels, mats = [], []
    for root in range(12):
        for q, (iv, _suffix, w) in QUALITIES.items():
            v = np.zeros(12)
            for i in iv:
                v[(root + i) % 12] = 1.0
            v[root] += 0.5  # root matters most
            mats.append(w * v / np.linalg.norm(v))
            labels.append((root, q))
    return labels, np.array(mats)


def analyze(folder: str, stems: list[str], progress=lambda p: None) -> dict:
    import librosa

    folder = Path(folder)
    harmonic_names = [s for s in stems if s in ("guitar", "piano", "other")]
    if not harmonic_names:
        harmonic_names = [s for s in stems if s not in ("drums", "vocals", "bass")]

    progress(0.05)
    harm = None
    for s in harmonic_names:
        y = _load_mono(folder / f"{s}.wav")
        harm = y if harm is None else harm[: len(y)] + y[: len(harm)]
    progress(0.25)
    bass = _load_mono(folder / "bass.wav") if "bass" in stems else None
    drums = _load_mono(folder / "drums.wav") if "drums" in stems else None
    if harm is None:
        raise RuntimeError("No chord instruments found in this song's stems.")
    n = len(harm)

    # Beats: drums are the clearest rhythm source, fall back to the harmony
    rhythm = drums if drums is not None and np.abs(drums).max() > 1e-3 else harm
    if bass is not None:
        rhythm = rhythm[:n] + 0.5 * bass[: len(rhythm[:n])]
    tempo, beats = librosa.beat.beat_track(y=rhythm, sr=SR, hop_length=HOP, units="frames")
    progress(0.45)

    chroma = librosa.feature.chroma_cqt(y=harm, sr=SR, hop_length=HOP, bins_per_octave=36)
    progress(0.7)
    if bass is not None:
        bass_chroma = librosa.feature.chroma_cqt(y=bass[:n], sr=SR, hop_length=HOP,
                                                 fmin=librosa.note_to_hz("E1"), n_octaves=3)
    else:
        bass_chroma = np.zeros_like(chroma)
    frames = chroma.shape[1]
    progress(0.8)

    # Beat segments (fall back to half-second blocks if no beats were found)
    if len(beats) < 8:
        step = int(0.5 * SR / HOP)
        beats = np.arange(0, frames, step)
    bounds = librosa.util.fix_frames(beats, x_min=0, x_max=frames)
    sync = librosa.util.sync(chroma, bounds, aggregate=np.median)
    bsync = librosa.util.sync(bass_chroma, bounds, aggregate=np.median)
    energy = librosa.util.sync(librosa.feature.rms(y=harm, hop_length=HOP)[:, :frames], bounds, aggregate=np.mean)[0]

    key = detect_key(chroma.sum(axis=1))
    diatonic = _diatonic(key)
    labels, T = _templates()

    norm = sync / (np.linalg.norm(sync, axis=0, keepdims=True) + 1e-9)
    scores = T @ norm  # (chords, beats)
    bnorm = bsync / (bsync.max(axis=0, keepdims=True) + 1e-9)
    for i, (root, q) in enumerate(labels):
        scores[i] += 0.18 * bnorm[root]                       # bass plays the root
        if (root, "maj" if q in ("maj", "7", "maj7", "sus4", "sus2") else "min") in diatonic:
            scores[i] += 0.06                                  # belongs to the key
    # "No chord" state for silence
    quiet = energy < (0.08 * np.percentile(energy, 90) + 1e-9)
    n_scores = np.where(quiet, 1.2, 0.0)[None, :]
    scores = np.vstack([scores, n_scores])
    labels = labels + [(0, "N")]

    prob = np.exp((scores - scores.max(axis=0, keepdims=True)) * 18.0)
    prob = prob / prob.sum(axis=0, keepdims=True)
    trans = librosa.sequence.transition_loop(len(labels), 0.72)
    path = librosa.sequence.viterbi(prob, trans)
    progress(0.95)

    times = librosa.frames_to_time(bounds, sr=SR, hop_length=HOP)
    duration = n / SR
    segs = []
    for i, state in enumerate(path):
        t0 = float(times[i])
        t1 = float(times[i + 1]) if i + 1 < len(times) else duration
        root, q = labels[state]
        if segs and segs[-1][2] == root and segs[-1][3] == q:
            segs[-1][1] = t1
        else:
            segs.append([t0, t1, int(root), q])
    # Merge very short blips into their neighbour
    cleaned = []
    for s in segs:
        if cleaned and (s[1] - s[0]) < 0.35:
            cleaned[-1][1] = s[1]
        else:
            cleaned.append(s)
    bpm = float(np.atleast_1d(tempo)[0])
    result = {"key": key, "bpm": round(bpm, 1), "chords": cleaned, "version": 1}
    (folder / "chords.json").write_text(json.dumps(result), encoding="utf-8")
    progress(1.0)
    return result


def load(folder: str) -> dict | None:
    f = Path(folder) / "chords.json"
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None
