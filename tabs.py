"""
Tabs from stems: turns an isolated bass or guitar stem into notes and
works out where to play them (string and fret).

- Notes: Spotify's Basic Pitch model (ONNX version, runs on any computer).
- "Lead line" mode keeps one note at a time (best for bass lines and solos).
- Fingering: picks string/fret positions that keep the hand in one area and
  avoid big jumps, like a player would.
- Export: MIDI (opens in Guitar Pro, MuseScore, Songsterr...) and a text tab.
Notes are saved per stem as notes_<stem>.json in the song folder.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

INSTRUMENTS = {
    # name: (string names high->low for display, open-string MIDI notes low->high, max fret, freq range)
    "bass": (["G", "D", "A", "E"], [28, 33, 38, 43], 20, (30.0, 400.0)),
    "guitar": (["e", "B", "G", "D", "A", "E"], [40, 45, 50, 55, 59, 64], 22, (75.0, 1400.0)),
}
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(midi: int) -> str:
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def _model_path() -> str:
    import basic_pitch

    return str(Path(basic_pitch.__file__).parent / "saved_models" / "icassp_2022" / "nmp.onnx")


def detect_notes(folder: str, stem: str, instrument: str, progress=lambda p: None) -> list:
    """Run Basic Pitch on a stem. Returns [[start, end, midi, velocity], ...]."""
    logging.disable(logging.WARNING)  # basic_pitch warns about optional backends
    try:
        from basic_pitch.inference import predict
    finally:
        logging.disable(logging.NOTSET)
    lo, hi = INSTRUMENTS[instrument][3]
    path = Path(folder) / f"{stem}.wav"
    if not path.is_file():
        raise RuntimeError(f"This song has no {stem} stem.")
    progress(0.1)
    _out, _midi, events = predict(
        str(path), _model_path(),
        onset_threshold=0.55 if instrument == "bass" else 0.5,
        frame_threshold=0.3,
        minimum_note_length=90 if instrument == "bass" else 70,
        minimum_frequency=lo, maximum_frequency=hi,
        melodia_trick=True,
    )
    progress(0.9)
    notes = sorted([[float(s), float(e), int(p), float(a)] for s, e, p, a, *_ in events])
    (Path(folder) / f"notes_{stem}.json").write_text(json.dumps({"instrument": instrument, "notes": notes}),
                                                    encoding="utf-8")
    progress(1.0)
    return notes


def load_notes(folder: str, stem: str) -> dict | None:
    f = Path(folder) / f"notes_{stem}.json"
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def remove_overtones(notes: list) -> list:
    """Drop notes that are just overtones (octave, octave+fifth, 2 octaves...)
    of a lower note that is already sounding."""
    out = []
    by_start = sorted(notes, key=lambda n: (n[0], n[2]))
    for n in by_start:
        overtone = False
        for m in by_start:
            if m is n or m[2] >= n[2]:
                continue
            sounding = m[0] - 0.08 <= n[0] < m[1]
            if sounding and (n[2] - m[2]) in (12, 19, 24, 28, 31, 36) and n[3] < 1.3 * m[3]:
                overtone = True
                break
        if not overtone:
            out.append(n)
    return out


def fix_octave_jumps(line: list) -> list:
    """In a single-note line, a lone note an octave away from both neighbours
    (which are close to each other) is almost always an octave mistake."""
    out = [list(n) for n in line]
    for i in range(1, len(out) - 1):
        p, c, nx = out[i - 1][2], out[i][2], out[i + 1][2]
        for shift in (-12, 12):
            moved = c + shift
            if abs(moved - p) <= 5 and abs(moved - nx) <= 5 and abs(c - p) >= 8 and abs(c - nx) >= 8:
                out[i][2] = moved
                break
    return out


def lead_line(notes: list, prefer: str = "high") -> list:
    """Keep one note at a time: the highest (solos) or lowest (bass) of
    overlapping notes, and trim overlaps."""
    if not notes:
        return []
    notes = remove_overtones(notes)
    notes = sorted(notes, key=lambda n: (n[0], -n[2] if prefer == "high" else n[2]))
    out = []
    for n in notes:
        if out and n[0] < out[-1][1] - 0.03:
            prev = out[-1]
            better = n[2] > prev[2] if prefer == "high" else n[2] < prev[2]
            if abs(n[0] - prev[0]) < 0.05:          # started together: keep one
                if better and n[3] >= 0.6 * prev[3]:
                    out[-1] = list(n)
                continue
            prev[1] = n[0]                           # later note cuts the previous one
        out.append(list(n))
    return fix_octave_jumps([n for n in out if n[1] - n[0] > 0.04])


def _positions(midi: int, opens: list, max_fret: int):
    return [(s, midi - o) for s, o in enumerate(opens) if 0 <= midi - o <= max_fret]


def fingering(notes: list, instrument: str, transpose: int = 0) -> list:
    """Assign (string index low->high, fret) to each note with a small dynamic
    programme over positions. Returns [[start, end, midi, string, fret], ...]."""
    _names, opens, max_fret, _r = INSTRUMENTS[instrument]
    seq = []
    for n in notes:
        m = n[2] + transpose
        # fold notes that are out of range back into range by octaves
        while m < opens[0]:
            m += 12
        while m > opens[-1] + max_fret:
            m -= 12
        seq.append((n[0], n[1], m))
    if not seq:
        return []
    cands = [_positions(m, opens, max_fret) for _s, _e, m in seq]
    # cost of a position on its own: prefer lower frets, slight bonus for open strings
    def own(p):
        s, f = p
        return 0.04 * f + (0.15 if f > 12 else 0) - (0.05 if f == 0 else 0)

    INF = 1e9
    cost = [own(p) for p in cands[0]]
    back = [[-1] * len(cands[0])]
    for i in range(1, len(seq)):
        gap = seq[i][0] - seq[i - 1][1]
        move_w = 0.25 if gap > 1.0 else 1.0          # long rests make jumps cheap
        new_cost, new_back = [], []
        for p in cands[i]:
            best, arg = INF, 0
            for j, q in enumerate(cands[i - 1]):
                fret_jump = 0 if (p[1] == 0 or q[1] == 0) else abs(p[1] - q[1])
                c = cost[j] + move_w * (0.3 * fret_jump + 0.12 * abs(p[0] - q[0]))
                if c < best:
                    best, arg = c, j
            new_cost.append(best + own(p))
            new_back.append(arg)
        cost, back = new_cost, back + [new_back]
    k = min(range(len(cost)), key=cost.__getitem__)
    choice = [0] * len(seq)
    for i in range(len(seq) - 1, -1, -1):
        choice[i] = k
        k = back[i][k]
    return [[s, e, m, cands[i][choice[i]][0], cands[i][choice[i]][1]] for i, (s, e, m) in enumerate(seq)]


def export_midi(notes: list, path: str, instrument: str, transpose: int = 0, bpm: float = 120.0):
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm or 120.0)
    program = 33 if instrument == "bass" else 27   # Electric Bass (finger) / Electric Guitar (clean)
    inst = pretty_midi.Instrument(program=program, name=instrument.title())
    for s, e, m, v in notes:
        inst.notes.append(pretty_midi.Note(velocity=int(40 + 87 * min(1.0, v)), pitch=int(m + transpose),
                                           start=float(s), end=float(max(e, s + 0.05))))
    pm.instruments.append(inst)
    pm.write(path)


def export_text_tab(fingered: list, path: str, instrument: str, bpm: float, title: str = "",
                    beats_per_bar: int = 4, bars_per_line: int = 2):
    """Plain-text tab on a 16th-note grid, using the detected tempo."""
    names, opens, _mf, _r = INSTRUMENTS[instrument]
    n_str = len(opens)
    bpm = bpm if bpm and 40 <= bpm <= 240 else 100.0
    step = 60.0 / bpm / 4                       # one 16th note
    cols_per_bar = beats_per_bar * 4
    end = max((n[1] for n in fingered), default=0)
    total_cols = int(end / step) + 1
    W = 3                                       # characters per 16th note
    grid = [["---"] * total_cols for _ in range(n_str)]
    for s, _e, _m, string, fret in fingered:
        c = int(round(s / step))
        if 0 <= c < total_cols:
            row = n_str - 1 - string           # high string on top
            grid[row][c] = str(fret).ljust(W, "-")
    lines = [f"{title}  ({instrument} tab, {bpm:.0f} BPM, generated by Stem Splitter - check by ear)", ""]
    bars = (total_cols + cols_per_bar - 1) // cols_per_bar
    for b0 in range(0, bars, bars_per_line):
        t0 = b0 * cols_per_bar * step
        lines.append(f"{int(t0 // 60)}:{int(t0 % 60):02d}")
        for r in range(n_str):
            segs = []
            for b in range(b0, min(bars, b0 + bars_per_line)):
                segs.append("".join(grid[r][b * cols_per_bar:(b + 1) * cols_per_bar]).ljust(cols_per_bar * W, "-"))
            lines.append(f"{names[r]:<2}|" + "|".join(segs) + "|")
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")
