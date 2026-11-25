"""Trial cleaning before training (2026-10-31): bad trials out, chosen WITHOUT looking at left/right.
    python -m pytest -q tests"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from mibci.recorder import load_run, write_run  # noqa: E402
from milive.personal import UserRun, format_report, train_personal  # noqa: E402

FS = C.FS


def blocks(tmp_path, seed=0, n_blocks=3):
    from test_personal import record_blocks
    return record_blocks(tmp_path / "rec", 0.8, n_blocks=n_blocks, n=8, seed=seed)


def corrupt(src, dst, trials=(2, 5, 9), kind="noise", swap_labels=False):
    r = load_run(src)
    eeg = np.array(r["eeg"], float)
    cues = [s for s, name, c in r["events"] if name in ("cue_left", "cue_right")]
    rng = np.random.default_rng(1)
    for k in trials:
        a, b = cues[k], cues[k] + 4 * FS
        if kind == "noise":                     # muscle / loose pad: big broadband signal on C3 and C4
            eeg[a:b, 1:3] += rng.normal(size=(b - a, 2)) * 150
        else:                                   # Bluetooth gap: missing samples
            eeg[a:a + FS, :] = np.nan
    ev = [(s, n, (3 - c if (swap_labels and c in (1, 2)) else c)) for s, n, c in r["events"]]
    write_run(dst, eeg, ev, r["meta"])
    return dst


def test_bad_trials_are_found_and_the_choice_ignores_labels(tmp_path):
    src = blocks(tmp_path)[0]
    a = UserRun(corrupt(src, tmp_path / "a"))
    b = UserRun(corrupt(src, tmp_path / "b", swap_labels=True))     # every left <-> right
    bad_a = set(np.flatnonzero(~a.trial_ok))
    assert {2, 5, 9} <= bad_a and len(bad_a) <= 4
    assert bad_a == set(np.flatnonzero(~b.trial_ok))                # labels make no difference
    assert len(a.clean.y) <= len(a.all.y) and set(np.unique(a.clean.tid)).isdisjoint({2, 5, 9})


def test_missing_data_trials_are_removed(tmp_path):
    src = blocks(tmp_path)[0]
    u = UserRun(corrupt(src, tmp_path / "m", trials=(3,), kind="nan"))
    assert not u.trial_ok[3] and "missing data" in u.trial_reasons[3]


def test_clean_recordings_lose_almost_nothing(tmp_path):
    for p in blocks(tmp_path, seed=4):
        assert (~UserRun(p).trial_ok).sum() <= 1


def test_training_uses_clean_trials_and_reports_honest_comparison(tmp_path):
    runs = [corrupt(p, tmp_path / f"c{i}") for i, p in enumerate(blocks(tmp_path, seed=2))]
    model, rep, _ = train_personal(runs, "TST", progress=lambda m: None)
    cl = rep["cleaning"]
    assert cl["on"] and cl["removed"] >= 9 and cl["reasons"].get("power outlier", 0) + cl["reasons"].get("artifacts", 0) >= 9
    # tested on ALL trials of the held-out run, cleaned or not: the score cannot be raised by dropping test trials
    best = rep["candidates"][rep["chosen"]]
    if rep["chosen"].split(" | ")[1] != "2b only":
        assert cl["accuracy_without"] is not None
    txt = format_report(rep)
    assert "removed before training" in txt and "never by left/right" in txt
    _, rep0, _ = train_personal(runs, "TST", progress=lambda m: None, clean=False)
    assert rep0["cleaning"]["on"] is False
    for k in rep["candidates"]:                       # exactly the same test trials with and without cleaning
        assert rep0["candidates"][k]["trials"] == rep["candidates"][k]["trials"]
