"""Tests for the per-subject, day-wise archive and the two training options (2026-10-28).
    python -m pytest -q tests"""
import csv
import json
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from mibci.recorder import list_runs, write_run  # noqa: E402
from milive import archive as AR  # noqa: E402
from milive.personal import format_report, train_personal, user_runs  # noqa: E402

FS = C.FS
N = AR.EPOCH_N


def fake_run(root, subject, stamp, run_type="screening", n_trials=6, cut_last=False, seed=0, empty=False):
    """A recorded run in the Recorder format, named <stamp>_<run_type> (stamp = 'YYYY-MM-DD_HHMMSS')."""
    rng = np.random.default_rng(seed)
    lead, trial = 5 * FS, int(9 * FS)
    n = 0 if empty else lead + n_trials * trial + 2 * FS
    events, labels = [], [C.LEFT, C.RIGHT] * (n_trials // 2)
    for k, c in enumerate(labels):
        t0 = lead + k * trial
        events += [(t0, "trial_start", None), (t0 + 3 * FS, "cue_left" if c == C.LEFT else "cue_right", c),
                   (t0 + 7 * FS, "task_end", None)]
    if cut_last:                       # block stopped 2 s after the last cue: that trial is incomplete
        n = events[-2][0] + 2 * FS
    eeg = rng.normal(size=(n, 4)) * 10
    p = Path(root) / subject / f"{stamp}_{run_type}"
    write_run(p, eeg, events, dict(subject=subject, run_type=run_type, started=stamp, fs=FS, channels=C.CHANNELS))
    return p


def test_session_saved_by_subject_and_day_with_equal_length_trials(tmp_path):
    src, arc = tmp_path / "mi_bci", tmp_path / "subjects"
    runs = [fake_run(src, "Pratham", f"2026-10-28_10{m:02d}00", seed=m) for m in (0, 5, 10)]
    s = AR.archive_session(runs, "Pratham", arc, kind="calibration")
    assert s == arc / "Pratham" / "2026-10-28" / "session_01"
    m = json.loads((s / "session.json").read_text())
    assert m["trials"] == 18 and m["left"] == 9 and m["right"] == 9 and m["trial_samples"] == N == 2000
    assert sorted(p.name for p in (s / "runs").iterdir()) == sorted(r.name for r in runs)
    for r in runs:                                       # full recordings copied unchanged
        assert (s / "runs" / r.name / "eeg.csv").read_bytes() == (r / "eeg.csv").read_bytes()
    z = np.load(s / "trials" / "trials.npz")
    assert z["X"].shape == (18, N, 4) and len(z["y"]) == 18 and len(z["t"]) == N
    assert np.isclose(z["t"][0], -3.0) and np.isclose(z["t"][-1], 5.0 - 1 / FS)
    files = sorted((s / "trials" / "csv").glob("trial_*.csv"))
    assert len(files) == 18
    lens = {len(f.read_text().strip().splitlines()) - 1 for f in files}
    assert lens == {N}                                    # every trial file has the same duration
    idx = list(csv.DictReader(open(s / "trials" / "index.csv")))
    assert len(idx) == 18 and {r["samples"] for r in idx} == {str(N)}
    assert idx[0]["file"].endswith("_left.csv") and idx[1]["file"].endswith("_right.csv")
    # trial 1 really is the EEG from cue-3 s to cue+5 s of the first run
    eeg = np.loadtxt(runs[0] / "eeg.csv", delimiter=",", skiprows=1)[:, 1:]
    cue = int(idx[0]["cue_sample"])
    assert np.allclose(z["X"][0], eeg[cue - 3 * FS: cue + 5 * FS], atol=1e-3)
    assert (s / "trials" / "trials.mat").exists()
    assert (s.parent / "day.json").exists() and (arc / "Pratham" / "subject.json").exists()


def test_second_set_same_day_is_session_02_and_days_are_separate(tmp_path):
    src, arc = tmp_path / "mi_bci", tmp_path / "subjects"
    a = AR.archive_session([fake_run(src, "P", "2026-10-27_100000")], "P", arc)
    b = AR.archive_session([fake_run(src, "P", "2026-10-28_100000")], "P", arc)
    c = AR.archive_session([fake_run(src, "P", "2026-10-28_180000")], "P", arc)
    assert (a.parent.name, a.name) == ("2026-10-27", "session_01")
    assert (b.parent.name, b.name) == ("2026-10-28", "session_01")
    assert (c.parent.name, c.name) == ("2026-10-28", "session_02")
    day = json.loads((c.parent / "day.json").read_text())
    assert [s["session"] for s in day["sessions"]] == ["session_01", "session_02"] and day["trials"] == 12
    subj = json.loads((arc / "P" / "subject.json").read_text())
    assert [d["day"] for d in subj["days"]] == ["2026-10-27", "2026-10-28"] and subj["total_trials"] == 18


def test_no_duplicates_stopped_block_and_empty_run(tmp_path):
    src, arc = tmp_path / "mi_bci", tmp_path / "subjects"
    r1 = fake_run(src, "P", "2026-10-28_100000")
    cut = fake_run(src, "P", "2026-10-28_101000", cut_last=True)
    empty = fake_run(src, "P", "2026-10-28_102000", empty=True)
    s = AR.archive_session([r1, cut, empty], "P", arc)
    m = json.loads((s / "session.json").read_text())
    assert [r["run"] for r in m["runs"]] == [r1.name, cut.name]
    assert m["runs"][1]["trials"] == 5 and m["runs"][1]["trials_cut_off"] == 1
    assert m["skipped"][0]["why"].startswith("empty")
    assert np.load(s / "trials" / "trials.npz")["X"].shape == (11, N, 4)   # still all the same length
    assert AR.archive_session([r1, cut], "P", arc) is None                   # nothing new: nothing copied
    assert len(list((arc / "P").glob("*/session_*"))) == 1


def test_subject_names_aliases_and_case(tmp_path):
    arc = tmp_path / "subjects"
    src = tmp_path / "mi_bci"
    AR.archive_session([fake_run(src, "Pratham", "2026-10-28_100000")], "Pratham", arc)
    assert AR.resolve_subject("pratham", arc) == "Pratham"
    AR.add_alias(arc, "P01", "Pratham")
    assert AR.resolve_subject("P01", arc) == "Pratham"
    AR.archive_session([fake_run(src, "P01", "2026-10-29_100000")], "P01", arc)
    assert [d.name for d in sorted((arc / "Pratham").iterdir()) if d.is_dir()] == ["2026-10-28", "2026-10-29"]
    assert not (arc / "P01").exists()
    assert AR.safe_name(" a/b:c ") == "a_b_c"


def test_archived_runs_all_days_only_imagery_and_load_trials(tmp_path):
    src, arc = tmp_path / "mi_bci", tmp_path / "subjects"
    AR.archive_session([fake_run(src, "P", "2026-10-26_100000", "movement"),
                        fake_run(src, "P", "2026-10-26_100500")], "P", arc)
    AR.archive_session([fake_run(src, "P", "2026-10-28_100000", "feedback")], "P", arc)
    runs = AR.archived_runs("P", arc)
    assert [r.name for r in runs] == ["2026-10-26_100500_screening", "2026-10-28_100000_feedback"]
    assert [r.name for r in AR.archived_runs("P", arc, days=["2026-10-28"])] == ["2026-10-28_100000_feedback"]
    s = AR.summary("P", arc)
    assert s["days"] == ["2026-10-26", "2026-10-28"] and s["runs"] == 2 and s["trials"] == 12
    t = AR.load_trials("P", arc)
    assert t["X"].shape == (18, N, 4) and t["day"].count("2026-10-26") == 12   # movement trials are kept too


def test_backfill_groups_old_runs_into_day_sessions(tmp_path):
    src, arc = tmp_path / "mi_bci", tmp_path / "subjects"
    for st in ("2026-10-26_100000", "2026-10-26_101000", "2026-10-26_150000", "2026-10-27_120000"):
        fake_run(src, "P", st)
    (src / "P" / "decoders_live").mkdir()                    # not a run: ignored
    made = AR.backfill("P", src, arc, progress=lambda m: None)
    assert [(s.parent.name, s.name) for s in made] == [("2026-10-26", "session_01"), ("2026-10-26", "session_02"),
                                                      ("2026-10-27", "session_01")]
    assert len(json.loads((made[0] / "session.json").read_text())["runs"]) == 2
    assert AR.backfill("P", src, arc, progress=lambda m: None) == []        # second time: nothing new


def test_training_option_1_today_vs_option_2_all_saved_days(tmp_path):
    """Option 1 = today's runs + 2b (as before). Option 2 = every archived day + 2b; the report shows the days
    and the held-out accuracy per day."""
    from test_personal import record_blocks
    src, arc = tmp_path / "mi_live", tmp_path / "subjects"
    blocks = record_blocks(tmp_path / "rec", 0.8, n_blocks=4, n=8)
    import time
    today = time.strftime("%Y-%m-%d")
    names = [f"2026-10-01_10{k}000_screening" for k in range(2)] + \
            [f"{today}_09{k}000_screening" for k in range(2)]
    for b, nm in zip(blocks, names):
        dst = src / "TST" / nm
        shutil.copytree(b, dst)
    runs = list_runs("TST", None, src)
    AR.archive_session(runs[:2], "TST", arc)
    AR.archive_session(runs[2:], "TST", arc)
    opt1 = user_runs("TST", src, today_only=True)
    opt2 = AR.archived_runs("TST", arc)
    assert [p.name for p in opt1] == names[2:] and [p.name for p in opt2] == names
    _, r1, _ = train_personal(opt1, "TST", progress=lambda m: None, mode="current")
    m2, r2, _ = train_personal(opt2, "TST", out_dir=tmp_path / "dec", progress=lambda m: None, mode="all")
    assert r1["days"] == [today] and len(r1["runs"]) == 2 and r1["mode"] == "current"
    assert r2["days"] == ["2026-10-01", today] and len(r2["runs"]) == 4 and r2["trials"] == 2 * r1["trials"]
    assert set(r2["by_day"]) == {"2026-10-01", today}
    assert sum(v["trials"] for v in r2["by_day"].values()) == r2["trials"]
    assert r2["verdict"].startswith("PROMISING") and r2["accuracy"] >= 0.8
    assert "all saved days (2)" in m2.name and json.loads(Path(r2["model_path"]).read_text())["meta"]["train_mode"] == "all"
    txt = format_report(r2)
    assert "ALL saved recordings" in txt and "per day" in txt
    AR.log_training("TST", arc, r2, "all")
    tr = json.loads((arc / "TST" / "subject.json").read_text())["trainings"]
    assert tr[-1]["mode"] == "all" and tr[-1]["days"] == r2["days"]
