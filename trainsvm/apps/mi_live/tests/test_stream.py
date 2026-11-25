"""Arrows on the real clock + trials with late / lost Bluetooth data left out (2026-10-29).
    python -m pytest -q tests"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from mibci.paradigm import Paradigm, make_schedule  # noqa: E402
from mibci.recorder import Recorder, load_run, write_run  # noqa: E402
from mibci.sources import SimulatedSource  # noqa: E402
from milive import settings as S  # noqa: E402
from milive.cued import CuedSession  # noqa: E402
from milive.dsp_extra import check_stream  # noqa: E402
from milive.models import load_model  # noqa: E402
from milive.pipeline import LivePipeline  # noqa: E402
from milive.stream import bad_cues  # noqa: E402

FS = C.FS


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def run_block(root, policy, n=5, seed=1):
    """The headset makes 250 samples/s of real time; `policy(t, chunk_time)` says what Bluetooth does with each
    10-sample chunk: 'now', 'hold' (deliver later, in a burst) or 'lose'. Returns session, run dir, and the
    true device sample of each arrow."""
    clk = Clock()
    src = SimulatedSource(skill=0.8, seed=seed, realtime=False, packet=10)
    p = LivePipeline(load_model(S.BASE_JSON))
    rec = Recorder("TST", "screening", root=root)
    s = CuedSession(Paradigm("screening", make_schedule(n, seed=seed), seed=seed), offset=p.n, recorder=rec,
                    feedback=False, clock=clk)
    produced, held, true_cue = 0, [], []
    k_seen = 0
    while not s.done and clk.t < 400:
        clk.t += 0.02
        new = []
        while produced < clk.t * FS:
            src.set_task(s.cls if s.phase in ("cue", "task") else None)
            x = src.read()
            act = policy(clk.t, produced / FS)
            produced += len(x)
            if act == "now":
                new.append(x)
            elif act == "hold":
                held.append(x)
        if held and policy(clk.t, None) == "release":
            new = held + new
            held = []
        if new:
            x = np.vstack(new)
            s.process(x, p.n + len(x), p.feed(x))
        else:
            s.tick()
        while k_seen < len(s.cue_times):
            true_cue.append(int(round(s.cue_times[k_seen] * FS)))
            k_seen += 1
    rec.close(dict(stream=s.stream_report()))
    return s, rec.dir, np.array(true_cue)


def gaps(s):
    return np.diff(s.cue_times)


def test_normal_link_equal_arrows_aligned_nothing_left_out(tmp_path):
    s, d, true = run_block(tmp_path, lambda t, c: "now" if c is not None else "release")
    rec = np.array([c for c, _ in s.cues])
    assert len(rec) == 10 and gaps(s).min() > 8.45 and gaps(s).max() < 9.55
    assert np.abs(rec - true).max() <= 15                        # label at the EEG sample of that moment
    assert s.bad_cues == [] and s.results()["trials"] == 10 and s.results()["accuracy"] >= 0.8
    st = json.loads((d / "run.json").read_text())["stream"]
    assert st["timing"] == "clock" and st["n_bad"] == 0 and abs(st["samples_per_s"] - FS) < 5
    assert bad_cues(d) == set()


def test_stall_then_burst_arrows_stay_equal_and_data_still_lines_up(tmp_path):
    """Bluetooth holds the data for 1.5 s, then sends it all at once (seen 2026-10-29 21:32)."""
    def policy(t, c):
        if c is None:
            return "release" if (t % 2.0) < 0.5 else "wait"
        return "hold"
    s, d, true = run_block(tmp_path, policy)
    rec = np.array([c for c, _ in s.cues])
    assert gaps(s).min() > 8.45 and gaps(s).max() < 9.55           # before the fix: 0.8 s .. 10 s
    assert np.abs(rec - true).max() <= 15 and s.bad_cues == []      # late but not lost: all trials kept
    assert s.results()["trials"] == 10


def test_slow_link_like_16_09_arrows_equal_but_all_trials_left_out(tmp_path):
    """Only ~42 % of the data arrives (2026-10-29 16:09: 105 samples/s)."""
    rng = np.random.default_rng(0)
    s, d, true = run_block(tmp_path, lambda t, c: ("now" if rng.random() < 0.42 else "lose") if c is not None
                           else "release")
    assert gaps(s).min() > 8.45 and gaps(s).max() < 9.55           # before the fix: 19-25 s
    assert len(s.bad_cues) == 10 and s.results()["trials"] == 0
    st = s.stream_report()
    assert 90 < st["samples_per_s"] < 120
    assert bad_cues(d) == {c - s.offset for c in s.bad_cues}        # training will leave them out


def test_one_short_loss_only_trials_around_it_are_left_out(tmp_path):
    s, d, true = run_block(tmp_path, lambda t, c: ("lose" if c is not None and 30 <= c < 32 else "now")
                           if c is not None else "release")
    rec = np.array([c for c, _ in s.cues])
    bad = set(s.bad_cues)
    assert 1 <= len(bad) <= 3 and s.resyncs == 1
    after = [i for i, (c, _) in enumerate(s.cues) if c not in bad and true[i] / FS > 40]
    assert len(after) >= 5
    for i in after:                                   # re-aligned: label = received sample of that moment
        assert abs(rec[i] - (true[i] - 2 * FS)) <= 15


def test_older_runs_are_checked_from_their_clock_times(tmp_path):
    ev = []
    for k, w in enumerate([0, 9.0, 18.0, 39.0, 48.0]):     # 4th arrow 21 s on the clock but 9 s of EEG
        s0 = int(9.0 * k * FS) + 3 * FS
        ev.append((s0, "cue_left", 1, 1000 + w))
    p = tmp_path / "old"
    write_run(p, np.zeros((60 * FS, 4)), [(s, n, c) for s, n, c, _ in ev], dict(run_type="screening",
                                                                                source="headphones"))
    with open(p / "events.csv", "w") as f:
        f.write("sample,code,event,class,wall_time\n")
        for s0, n, c, w in ev:
            f.write(f"{s0},769,{n},{c},{w}\n")
    assert bad_cues(p) == {ev[2][0], ev[3][0]}
    meta = json.loads((p / "run.json").read_text())
    (p / "run.json").write_text(json.dumps(dict(meta, source="simulator")))
    assert bad_cues(p) == set()                       # simulator runs are not real time: not checked


def test_signal_check_reports_slow_bluetooth():
    ok = dict(level=0, verdict="GOOD", advice=["Signal looks fine."])
    good = check_stream(dict(ok), [(i * 0.04, i * 10) for i in range(400)])
    slow = check_stream(dict(ok), [(i * 0.04, int(i * 4.2)) for i in range(400)])
    stall = check_stream(dict(ok), [(i * 0.04 + (2.0 if i > 200 else 0), i * 10) for i in range(400)])
    assert good["verdict"] == "GOOD" and abs(good["samples_per_s"] - 250) < 1
    assert slow["verdict"] == "BAD" and "Bluetooth" in slow["advice"][0]
    assert stall["verdict"] == "BAD" and stall["longest_pause_s"] > 1.9


def test_sample_driven_mode_unchanged_for_replay(tmp_path):
    src = SimulatedSource(skill=0.8, seed=3, realtime=False, packet=10)
    p = LivePipeline(load_model(S.BASE_JSON))
    s = CuedSession(Paradigm("screening", make_schedule(3, seed=3), seed=3), offset=p.n, feedback=False)
    while not s.done:
        src.set_task(s.cls if s.phase in ("cue", "task") else None)
        x = src.read()
        s.process(x, p.n + len(x), p.feed(x))
    assert s.clock is None and len(s.cues) == 6 and s.stream_report()["timing"] == "samples"
