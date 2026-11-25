import numpy as np
from milive.keepalive import KeepAlive, keepalive_tone, _is_headset


def test_tone_is_quiet_high_and_click_free():
    y = keepalive_tone(17000, 400, 0.08)
    f = np.abs(np.fft.rfft(y))
    assert abs(np.argmax(f) * 44100 / len(y) - 17000) < 5
    assert y.max() <= 0.081 and abs(y[0]) < 1e-3 and abs(y[-1]) < 1e-3


def test_only_the_eeg_headphones_are_used():
    assert _is_headset("Headphones (USAMS-YX05)")
    assert not _is_headset("Headphones (Realtek(R) Audio)")      # laptop jack
    assert not _is_headset("Headset (USAMS-YX05 Hands-Free)")    # mic profile
    assert not _is_headset("Speakers (Realtek(R) Audio)")


def test_no_headphones_is_reported_and_logged(tmp_path, monkeypatch):
    k = KeepAlive(log_path=tmp_path / "ka.csv")
    monkeypatch.setattr(k, "_play_linux", lambda: (_ for _ in ()).throw(RuntimeError("no sink")))
    monkeypatch.setattr(k, "_play_sd", lambda: (_ for _ in ()).throw(RuntimeError("no sink")))
    assert k.beat() is False
    assert "NOT connected" in k.status_text()
    assert (tmp_path / "ka.csv").read_text().count("\n") == 2


def test_loop_plays_every_interval(monkeypatch):
    k = KeepAlive(every_s=0.05)
    n = []
    monkeypatch.setattr(k, "beat", lambda: n.append(1) or True)
    k.start()
    import time; time.sleep(0.3)
    k.stop()
    assert len(n) >= 3
