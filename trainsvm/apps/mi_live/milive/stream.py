"""Which trials of a recorded run had EEG that did not arrive on time (Bluetooth stalls / losses). 2026-10-29.

New runs (clock timing) store the answer in run.json -> stream.bad_cues. For OLDER runs it is worked out from
events.csv, which has both the sample and the clock time of every event: between two arrows the clock and the
EEG samples must agree. Only headphone runs are checked this way (the simulator runs faster than real time).
If they differ by more than 0.5 s, EEG went missing or arrived late around those trials,
so the labels no longer match the EEG (2026-10-29 16:09 and 16:17: 21 s on the clock, 9 s of EEG per trial).
"""
import csv
import json
from pathlib import Path

import numpy as np

from mibci import config as C

TOL_S = 0.5


def _events(run_path):
    rows = []
    with open(Path(run_path) / "events.csv") as f:
        for r in csv.DictReader(f):
            try:
                w = float(r["wall_time"]) if r.get("wall_time") else None
            except ValueError:
                w = None
            rows.append((int(r["sample"]), r["event"], w))
    return rows


def bad_cues(run_path):
    """Set of cue samples (relative to the run start) whose EEG cannot be trusted."""
    p = Path(run_path)
    try:
        meta = json.loads((p / "run.json").read_text())
    except Exception:
        meta = {}
    st = meta.get("stream") or {}
    if st.get("timing") == "clock":
        return {int(c) for c in st.get("bad_cues", [])}
    if meta.get("source") != "headphones":         # simulator / converted data: not real time, nothing to check
        return set()
    ev = _events(p)
    if any(w is None for _, _, w in ev):           # no clock times (e.g. converted 2b sessions): trust samples
        return set()
    bad = set()
    # every event pair inside the run, consecutive: clock gap vs sample gap
    marks = [(s, w) for s, name, w in ev]
    cues = [s for s, name, _ in ev if name in ("cue_left", "cue_right")]
    bad_between = []
    for (s0, w0), (s1, w1) in zip(marks, marks[1:]):
        if abs((w1 - w0) - (s1 - s0) / C.FS) > TOL_S:
            bad_between.append((s0, s1))
    for c in cues:                                 # a trial = 3 s before to 5 s after its arrow
        a, b = c - 3 * C.FS, c + 5 * C.FS
        if any(s0 < b and s1 > a for s0, s1 in bad_between):
            bad.add(c)
    return bad


def summary(run_path):
    ev = _events(run_path)
    cues = [(s, w) for s, name, w in ev if name in ("cue_left", "cue_right") and w is not None]
    if len(cues) < 2:
        return dict(cues=len(cues), bad=len(bad_cues(run_path)))
    s = np.array([c[0] for c in cues]) / C.FS
    w = np.array([c[1] for c in cues])
    return dict(cues=len(cues), bad=len(bad_cues(run_path)), arrow_gap_clock_s=[round(float(np.diff(w).min()), 2),
                round(float(np.diff(w).max()), 2)], eeg_per_clock_s=round(float((s[-1] - s[0]) / (w[-1] - w[0])), 2))
