"""Signal check with generator / off-50 Hz hum (2026-10-28).   python -m pytest -q tests"""
import sys
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from milive import settings as S  # noqa: E402
from milive.dsp_extra import LEAK_BAD, LEAK_FAIR, Notch, hum_leak, mains_freq, signal_check  # noqa: E402
from milive.models import load_model  # noqa: E402
from milive.pipeline import LivePipeline  # noqa: E402

FS = C.FS
T = np.arange(15 * FS) / FS


def eeg(seed=0, uv=14):
    rng = np.random.default_rng(seed)
    return sosfilt(butter(2, (2, 40), btype="band", fs=FS, output="sos"), rng.normal(size=(len(T), 2)) * uv, axis=0)


def hum(f0, rms_uv, wander=0.0):
    fi = f0 + wander * np.sin(2 * np.pi * 0.3 * T)
    return (np.sqrt(2) * rms_uv * np.sin(2 * np.pi * np.cumsum(fi) / FS))[:, None]


def test_mains_frequency_is_measured():
    for f0 in (48.5, 49.25, 50.0, 51.5):
        f, drift = mains_freq(eeg() + hum(f0, 60))
        assert abs(f - f0) <= 0.125 and drift < 0.1
    assert mains_freq(eeg())[0] == 50.0                      # no hum: stay at 50 Hz


def test_fixed_50hz_notch_leaks_generator_hum_but_tracked_notch_does_not():
    x = eeg() + hum(49.0, 100)
    fixed = hum_leak(x, 50.0)
    tracked = hum_leak(x, mains_freq(x)[0])
    assert fixed.min() > LEAK_BAD and tracked.max() < LEAK_FAIR


def test_steady_generator_is_not_bad_any_more():
    for f0 in (48.7, 51.3):
        r = signal_check(eeg() + hum(f0, 80))
        assert r["verdict"] != "BAD", r
        assert abs(r["mains_hz"] - f0) <= 0.125 and any("not 50 Hz" in a for a in r["advice"])
    assert signal_check(eeg())["verdict"] == "GOOD"


def test_real_problems_are_still_bad():
    unsteady = signal_check(eeg() + hum(49.0, 80, wander=0.8))
    assert unsteady["verdict"] == "BAD" and unsteady["mains_drift_hz"] > 0.3
    assert signal_check(eeg() + hum(50.0, 400))["verdict"] == "BAD"           # amplifier near its limits
    assert signal_check(eeg(uv=0.5))["verdict"] == "BAD"                       # pad not touching
    empty = signal_check(np.zeros((0, 2)))                                     # used to crash (2026-10-27 run)
    assert empty["verdict"] == "BAD" and "no signal" in empty["advice"][0]


def test_pipeline_notch_follows_the_measured_frequency():
    p = LivePipeline(load_model(S.BASE_JSON))
    assert p.notch.f0 == 50.0
    p.set_mains(48.75)
    assert p.notch.f0 == 48.75
    x = np.column_stack([np.zeros(len(T)), hum(48.75, 50)[:, 0], hum(48.75, 50)[:, 0], np.zeros(len(T))])
    y = Notch([1, 2], f0=48.75).process(x)[5 * FS:, 1]
    assert np.std(y) < 1.0                       # 50 uV of hum -> < 1 uV (the notch keeps DC, so std)


def test_tonights_real_checks_are_good_now():
    """Numbers like the evening of 2026-10-28: raw hum 87-235 uV on C4, < 0.4 uV left, EEG 5-9 uV -> GOOD + tip."""
    r = signal_check(eeg() + np.column_stack([hum(49.875, 10)[:, 0], hum(49.875, 230)[:, 0]]))
    assert r["verdict"] == "GOOD" and r["hum_left"][1] < LEAK_FAIR
    assert r["advice"][0] == "Signal looks fine." and any(a.startswith("Tip (C4)") for a in r["advice"])
    assert signal_check(eeg() + hum(49.0, 80, wander=0.8))["verdict"] == "BAD"   # real leak is still caught
