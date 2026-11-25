"""Per-subject, day-wise archive of every recording set (added 2026-10-28).

As soon as a recording set (a calibration, or a cued test) is finished - before any model is trained - its runs
are copied here, grouped by subject and by day:

data/subjects/<Subject>/
    subject.json                      all days, sessions, trial counts, and every model trained from the archive
    2026-10-28/                       one folder per day
        day.json                      the sessions of that day
        session_01/                   one recording set (all blocks of one calibration, or one cued test)
            session.json              what is in it: runs, trials per hand, signal check, skipped runs
            runs/<run folder>/        the complete recordings, unchanged (eeg.csv, events.csv, run.json ...)
            trials/
                trials.npz            X (n_trials, 2000, 4) uV, y (1 = left, 2 = right), run, cue_sample, t
                trials.mat            the same for MATLAB
                index.csv             one row per trial: file, hand, run, cue sample, gaps
                csv/trial_001_left.csv   one file per trial: t, A1, C3, C4, A2
        session_02/ ...

EVERY saved trial has the SAME length: 3 s before the cue to 5 s after it (8 s = 2000 samples at 250 Hz).
A trial lasts 8.5-9.5 s (beep, cue at 3 s, end at 7 s, 1.5-2.5 s rest), so the windows never overlap. Trials
whose window runs past the end of a recording (a block stopped early) are left out of trials/ (the full
recording is still in runs/).

The original recordings in data/mi_bci/<subject>/ (or data/mi_live/<subject>/ for the simulator) are not
moved or changed. A run that is already in the archive is never copied twice.
"""
import csv
import json
import re
import shutil
import time
from pathlib import Path

import numpy as np

from mibci import config as C
from mibci.recorder import load_run

EPOCH_S = (-3.0, 5.0)                                   # seconds around the cue
EPOCH_N = int(round((EPOCH_S[1] - EPOCH_S[0]) * C.FS))  # 2000 samples
TRAIN_TYPES = ("screening", "feedback")                # imagery runs: what a model is trained on
ARCHIVE_TYPES = ("screening", "feedback", "movement")  # cued runs worth keeping (movement = real squeeze)
RUN_FILES = ("eeg.csv", "events.csv", "outputs.csv", "run.json", "mi_live_results.json")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SESSION_GAP_S = 45 * 60                                 # backfill: runs < 45 min apart = one recording set


# ------------------------------------------------------------------ names
def safe_name(subject):
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(subject).strip()).strip("_")
    return s or "P00"


def _aliases(root):
    f = Path(root) / "aliases.json"
    try:
        return {k.lower(): v for k, v in json.loads(f.read_text()).items()}
    except Exception:
        return {}


def resolve_subject(subject, root):
    """Folder name for a subject. data/subjects/aliases.json can map other names to the same person,
    e.g. {"P01": "Pratham"}. Case does not matter ("pratham" -> the existing "Pratham" folder)."""
    s = safe_name(subject)
    s = _aliases(root).get(s.lower(), s)
    root = Path(root)
    if root.exists():
        for d in root.iterdir():
            if d.is_dir() and d.name.lower() == s.lower():
                return d.name
    return s


def add_alias(root, alias, subject):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    f = root / "aliases.json"
    a = json.loads(f.read_text()) if f.exists() else {}
    a[safe_name(alias)] = safe_name(subject)
    f.write_text(json.dumps(a, indent=1))


def subject_dir(subject, root):
    return Path(root) / resolve_subject(subject, root)


# ------------------------------------------------------------------ equal-length trials
def run_day(run_path):
    """Day of a run, from its folder name (YYYY-MM-DD_HHMMSS_type) or run.json."""
    name = Path(run_path).name
    if DAY_RE.match(name[:10]):
        return name[:10]
    try:
        return json.loads((Path(run_path) / "run.json").read_text())["started"][:10]
    except Exception:
        return time.strftime("%Y-%m-%d")


def run_start(run_path):
    name = Path(run_path).name
    try:
        return time.mktime(time.strptime(name[:17], "%Y-%m-%d_%H%M%S"))
    except Exception:
        return Path(run_path).stat().st_mtime


def epoch_run(run_path):
    """All complete cued trials of one run, each EXACTLY EPOCH_N samples (cue - 3 s .. cue + 5 s)."""
    from .stream import bad_cues
    r = load_run(run_path)
    eeg = np.asarray(r["eeg"], float)
    late = bad_cues(run_path) if r["events"] else set()
    a, n = int(round(EPOCH_S[0] * C.FS)), EPOCH_N
    X, y, cue, dropped, ok = [], [], [], 0, []
    for s, name, c in r["events"]:
        if name not in ("cue_left", "cue_right") or c is None:
            continue
        i0 = s + a
        if i0 < 0 or i0 + n > len(eeg):
            dropped += 1
            continue
        X.append(eeg[i0:i0 + n])
        y.append(int(c))
        cue.append(int(s))
        ok.append(int(s) not in late)
    X = np.array(X, np.float32).reshape(-1, n, eeg.shape[1] if eeg.ndim == 2 and eeg.shape[1] else 4)
    return dict(X=X, y=np.array(y, int), cue=np.array(cue, int), ok=np.array(ok, bool), dropped=dropped,
                n_samples=len(eeg),
                run_type=r["meta"].get("run_type"), meta=r["meta"])


def _write_trials(tdir, parts):
    """parts = [(run_name, epoch_run dict)] -> trials.npz, trials.mat, index.csv, csv/trial_NNN_<hand>.csv"""
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "csv").mkdir(exist_ok=True)
    t = (np.arange(EPOCH_N) + int(round(EPOCH_S[0] * C.FS))) / C.FS
    Xs, ys, runs, cues, types, oks = [], [], [], [], [], []
    rows = []
    k = 0
    for run_name, e in parts:
        for i in range(len(e["y"])):
            k += 1
            hand = C.CLASS_NAME.get(int(e["y"][i]), str(e["y"][i]))
            f = f"trial_{k:03d}_{hand}.csv"
            x = e["X"][i]
            np.savetxt(tdir / "csv" / f, np.column_stack([t, x]), fmt=["%.3f"] + ["%.3f"] * x.shape[1],
                       delimiter=",", header="t," + ",".join(C.CHANNELS), comments="")
            gaps = int(np.isnan(x).any(axis=1).sum())
            rows.append(dict(trial=k, file=f"csv/{f}", hand=hand, label=int(e["y"][i]), run=run_name,
                             run_type=e["run_type"], cue_sample=int(e["cue"][i]), samples=EPOCH_N,
                             seconds=EPOCH_N / C.FS, missing_samples=gaps, stream_ok=int(e["ok"][i])))
        Xs.append(e["X"])
        ys.append(e["y"])
        runs += [run_name] * len(e["y"])
        cues.append(e["cue"])
        oks.append(e["ok"])
        types += [e["run_type"] or ""] * len(e["y"])
    X = np.concatenate(Xs) if Xs else np.zeros((0, EPOCH_N, len(C.CHANNELS)), np.float32)
    y = np.concatenate(ys) if ys else np.zeros(0, int)
    cue = np.concatenate(cues) if cues else np.zeros(0, int)
    ok = np.concatenate(oks) if oks else np.zeros(0, bool)
    np.savez_compressed(tdir / "trials.npz", X=X, y=y, ok=ok, run=np.array(runs), cue_sample=cue, t=t,
                        run_type=np.array(types), channels=np.array(C.CHANNELS), fs=C.FS)
    try:
        from scipy.io import savemat
        savemat(tdir / "trials.mat", dict(X=X, y=y, ok=ok, run=np.array(runs, dtype=object), cue_sample=cue, t=t,
                                          channels=np.array(C.CHANNELS, dtype=object), fs=C.FS),
                do_compression=True)
    except Exception:
        pass
    with open(tdir / "index.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["trial", "file", "hand", "label", "run", "run_type", "cue_sample",
                                          "samples", "seconds", "missing_samples", "stream_ok"])
        w.writeheader()
        w.writerows(rows)
    return len(y), int((y == C.LEFT).sum()), int((y == C.RIGHT).sum())


# ------------------------------------------------------------------ archive
def archived_run_names(subject, root):
    d = subject_dir(subject, root)
    return {p.name for p in d.glob("*/session_*/runs/*") if p.is_dir()} if d.exists() else set()


def archive_session(run_paths, subject, root, kind="calibration", signal=None, note=None):
    """Copy one recording set into <root>/<Subject>/<day>/session_NN/ and cut its equal-length trials.
    Returns the session folder (None if there was nothing new to save)."""
    root = Path(root)
    subj = resolve_subject(subject, root)
    done = archived_run_names(subj, root)
    keep, skipped = [], []
    for p in sorted({Path(q) for q in run_paths}, key=lambda q: q.name):
        if p.name in done:
            skipped.append(dict(run=p.name, why="already in the archive"))
            continue
        try:
            rt = json.loads((p / "run.json").read_text()).get("run_type")
        except Exception:
            skipped.append(dict(run=p.name, why="no run.json (recording not finished)"))
            continue
        if rt not in ARCHIVE_TYPES:
            skipped.append(dict(run=p.name, why=f"run type {rt} is not a cued run"))
            continue
        e = epoch_run(p)
        if e["n_samples"] == 0:
            skipped.append(dict(run=p.name, why="empty recording (0 samples)"))
            continue
        keep.append((p, e))
    if not keep:
        return None
    day = run_day(keep[0][0])
    ddir = root / subj / day
    ddir.mkdir(parents=True, exist_ok=True)
    k = 1
    while (ddir / f"session_{k:02d}").exists():
        k += 1
    sdir = ddir / f"session_{k:02d}"
    (sdir / "runs").mkdir(parents=True)
    runs_info = []
    for p, e in keep:
        dst = sdir / "runs" / p.name
        dst.mkdir()
        for f in RUN_FILES:
            if (p / f).exists():
                shutil.copy2(p / f, dst / f)
        y = e["y"]
        runs_info.append(dict(run=p.name, run_type=e["run_type"], block=e["meta"].get("block"),
                              trials_late_or_lost=int((~e["ok"]).sum()),
                              seconds=round(e["n_samples"] / C.FS, 1), trials=int(len(y)),
                              left=int((y == C.LEFT).sum()), right=int((y == C.RIGHT).sum()),
                              trials_cut_off=e["dropped"], stopped_early=bool(e["meta"].get("stopped_early")),
                              source=str(p)))
    n, nl, nr = _write_trials(sdir / "trials", [(p.name, e) for p, e in keep])
    man = dict(subject=subj, day=day, session=sdir.name, kind=kind,
               saved=time.strftime("%Y-%m-%d %H:%M:%S"), fs=C.FS, channels=C.CHANNELS,
               trial_window_s=list(EPOCH_S), trial_samples=EPOCH_N, trial_seconds=EPOCH_N / C.FS,
               trials=n, left=nl, right=nr, imagery_trials=int(sum(r["trials"] for r in runs_info
                                                                    if r["run_type"] in TRAIN_TYPES)),
               runs=runs_info, skipped=skipped, signal_check=signal, note=note)
    (sdir / "session.json").write_text(json.dumps(man, indent=1, default=str))
    _update_day(ddir)
    _update_subject(root / subj)
    return sdir


def _update_day(ddir):
    ses = []
    for s in sorted(ddir.glob("session_*")):
        try:
            m = json.loads((s / "session.json").read_text())
        except Exception:
            continue
        ses.append(dict(session=s.name, kind=m["kind"], saved=m["saved"], runs=len(m["runs"]), trials=m["trials"],
                        left=m["left"], right=m["right"]))
    (ddir / "day.json").write_text(json.dumps(dict(day=ddir.name, sessions=ses,
                                                   trials=sum(s["trials"] for s in ses)), indent=1))


def _update_subject(sdir):
    f = sdir / "subject.json"
    old = json.loads(f.read_text()) if f.exists() else {}
    days = []
    for d in sorted(p for p in sdir.iterdir() if p.is_dir() and DAY_RE.match(p.name)):
        try:
            j = json.loads((d / "day.json").read_text())
        except Exception:
            continue
        days.append(dict(day=d.name, sessions=len(j["sessions"]), trials=j["trials"]))
    old.update(subject=sdir.name, days=days, total_trials=sum(d["trials"] for d in days),
               trial_samples=EPOCH_N, trial_window_s=list(EPOCH_S), updated=time.strftime("%Y-%m-%d %H:%M:%S"))
    old.setdefault("trainings", [])
    f.write_text(json.dumps(old, indent=1))


def log_training(subject, root, rep, mode):
    """Remember in subject.json which model was trained from what."""
    sdir = subject_dir(subject, root)
    if not (sdir / "subject.json").exists():
        return
    f = sdir / "subject.json"
    j = json.loads(f.read_text())
    j.setdefault("trainings", []).append(dict(
        when=rep.get("created"), mode=mode, runs=len(rep.get("runs", [])), trials=rep.get("trials"),
        days=rep.get("days"), chosen=rep.get("chosen"), accuracy=rep.get("accuracy"),
        p_corrected=rep.get("p_corrected"), verdict=rep.get("verdict"), model=rep.get("model_path")))
    f.write_text(json.dumps(j, indent=1, default=float))


# ------------------------------------------------------------------ reading it back
def archived_runs(subject, root, types=TRAIN_TYPES, days=None):
    """Every archived run of a subject (all days unless days=[...]), oldest first: training option 2."""
    d = subject_dir(subject, root)
    if not d.exists():
        return []
    out = []
    for p in d.glob("*/session_*/runs/*"):
        if not (p.is_dir() and DAY_RE.match(p.parents[2].name)):
            continue
        if days is not None and p.parents[2].name not in days:
            continue
        try:
            rt = json.loads((p / "run.json").read_text()).get("run_type")
        except Exception:
            continue
        if rt in types:
            out.append(p)
    return sorted(out, key=lambda p: p.name)


def summary(subject, root, types=TRAIN_TYPES):
    """dict(days=[...], runs=n, trials=n) over the archive (imagery runs)."""
    runs = archived_runs(subject, root, types)
    days = sorted({p.parents[2].name for p in runs})
    trials = 0
    for p in {r.parents[1] for r in runs}:
        try:
            m = json.loads((p / "session.json").read_text())
            trials += sum(r["trials"] for r in m["runs"] if r["run_type"] in types)
        except Exception:
            pass
    return dict(subject=resolve_subject(subject, root), days=days, runs=len(runs), trials=trials)


def load_trials(subject, root, days=None):
    """All equal-length trials of a subject in one array: X (n, 2000, 4), y, ok (False = EEG late / lost over
    Bluetooth, do not use), day, session, run."""
    d = subject_dir(subject, root)
    X, y, day, ses, run, ok = [], [], [], [], [], []
    for f in sorted(d.glob("*/session_*/trials/trials.npz")):
        dd = f.parents[2].name
        if not DAY_RE.match(dd) or (days is not None and dd not in days):
            continue
        z = np.load(f)
        X.append(z["X"])
        y.append(z["y"])
        if "ok" in z.files:
            ok.append(z["ok"])
        else:                                   # saved before 2026-10-29: check the copied recordings now
            from .stream import bad_cues
            late = {r: bad_cues(f.parents[1] / "runs" / r) for r in set(z["run"])}
            ok.append(np.array([int(c) not in late[r] for r, c in zip(z["run"], z["cue_sample"])], bool))
        day += [dd] * len(z["y"])
        ses += [f.parents[1].name] * len(z["y"])
        run += list(z["run"])
    if not X:
        return dict(X=np.zeros((0, EPOCH_N, len(C.CHANNELS)), np.float32), y=np.zeros(0, int), ok=np.zeros(0, bool),
                    day=[], session=[], run=[])
    return dict(X=np.concatenate(X), y=np.concatenate(y), ok=np.concatenate(ok), day=day, session=ses, run=run)


# ------------------------------------------------------------------ import older recordings
def backfill(subject, src_root, root, as_subject=None, progress=print):
    """Put the recordings made before the archive existed into it: runs of one day that are less than
    45 min apart become one session. Already archived runs are skipped. Returns the new session folders."""
    src = Path(src_root) / subject
    if not src.exists():
        return []
    runs = []
    for p in sorted(q for q in src.iterdir() if q.is_dir() and (q / "eeg.csv").exists()):
        try:
            rt = json.loads((p / "run.json").read_text()).get("run_type")
        except Exception:
            continue
        if rt in ARCHIVE_TYPES:
            runs.append(p)
    groups, cur = [], []
    for p in runs:
        if cur and (run_day(p) != run_day(cur[-1]) or run_start(p) - run_start(cur[-1]) > SESSION_GAP_S):
            groups.append(cur)
            cur = []
        cur.append(p)
    if cur:
        groups.append(cur)
    made = []
    for g in groups:
        s = archive_session(g, as_subject or subject, root, kind="imported",
                            note=f"imported from {src} on {time.strftime('%Y-%m-%d')}")
        if s is not None:
            made.append(s)
            progress(f"  {s.parent.name}/{s.name}: {len(g)} run(s)")
    return made
