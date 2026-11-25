"""Signal steps mi_live adds in front of mi_bci's filters, and the signal check.

Notch: causal 50 Hz IIR notch (Q = 30), filter state kept between calls, so it gives the same numbers
however the samples are split. BCI IV 2b was recorded with a 50 Hz notch, so this makes our input match the
training data. Found on 2026-10-26: 50 Hz hum of 54-69 uV at C3 (EEG 6-8 uV); about 9 uV of it passed the
8-30 Hz band-pass and steered the decoder.
2026-10-28: the notch can sit on the MEASURED mains frequency (mains_freq, 45-55 Hz). A generator often runs at
48-52 Hz; a fixed 50 Hz notch then removes little (at 49 Hz ~77 % of the hum is left and ~3 uV per 100 uV of hum
reaches 8-30 Hz). The signal check now judges the hum that is LEFT AFTER the notch in the decoder band. Large raw
hum that the notch removes is only a tip (evening 2026-10-28: every check was FAIR for that reason alone, with
0.1-0.36 uV left after the filter and normal 5-9 uV EEG).
Missing samples (NaN, from dropped Bluetooth packets) are held at the last good value instead of 0, which
would have made a big step.
"""
import numpy as np
from scipy.signal import butter, iirnotch, sosfilt, tf2sos, welch

from mibci import config as C

FS = C.FS


class Notch:
    def __init__(self, cols, f0=50.0, q=30.0, fs=FS):
        self.q, self.fs = q, fs
        self.set_f0(f0)
        self.cols = list(cols)
        self.zi = np.zeros((self.sos.shape[0], 2, len(self.cols)))
        self.offset = None
        self.last = None

    def set_f0(self, f0):
        """Move the notch to f0 Hz (the measured mains / generator frequency). Filter memory is kept."""
        self.f0 = float(f0)
        b, a = iirnotch(self.f0, self.q, fs=self.fs)
        self.sos = tf2sos(b, a)

    def process(self, x):
        """x: (n, n_channels). Returns a copy with the chosen columns notch-filtered (offset removed)."""
        x = np.array(x, float, copy=True)
        if len(x) == 0:
            return x
        xs = x[:, self.cols]
        bad = np.isnan(xs)
        if bad.any():                                   # hold the last good value
            for j in range(xs.shape[1]):
                col = xs[:, j]
                prev = self.last[j] if self.last is not None else np.nan
                for i in np.flatnonzero(np.isnan(col)):
                    col[i] = prev if i == 0 else col[i - 1]
                if np.isnan(col).all():
                    col[:] = 0.0
                elif np.isnan(col).any():               # leading NaN before any good value
                    col[np.isnan(col)] = col[~np.isnan(col)][0]
        if self.offset is None:
            self.offset = xs[0].copy()
        self.last = xs[-1].copy()
        y, self.zi = sosfilt(self.sos, xs - self.offset, axis=0, zi=self.zi)
        x[:, self.cols] = y
        return x


MAINS_RANGE = (45.0, 55.0)
LEAK_FAIR, LEAK_BAD = 0.75, 1.5     # uV of hum left in 8-30 Hz after the notch (EEG there is ~4-8 uV)
HUM_CONTACT, HUM_EXTREME = 25.0, 300.0


def _hp(m, fs=FS):
    m = np.nan_to_num(np.asarray(m, float))
    return sosfilt(butter(2, 1.0, btype="highpass", fs=fs, output="sos"), m - m[0], axis=0)


def mains_freq(m, fs=FS, already_hp=False):
    """Frequency (Hz) of the strongest hum peak in 45-55 Hz, 0.125 Hz steps, both channels together.
    Returns 50.0 when there is no clear peak (no hum = nothing to track). Also the drift (Hz, SD over 4 s pieces)."""
    x = np.asarray(m, float) if already_hp else _hp(m, fs)[fs:]
    if len(x) < 4 * fs:
        return 50.0, 0.0
    f, P = welch(x, fs=fs, nperseg=min(len(x), 8 * fs), axis=0)
    sel = (f >= MAINS_RANGE[0]) & (f <= MAINS_RANGE[1])
    p = P[sel].sum(1)
    k = int(np.argmax(p))
    if p[k] < 20 * np.median(p):                      # no clear line: keep 50 Hz
        return 50.0, 0.0
    f0 = float(f[sel][k])
    pk = []
    for i in range(0, len(x) - 4 * fs + 1, 2 * fs):   # drift: peak of each 4 s piece
        ff, PP = welch(x[i:i + 4 * fs], fs=fs, nperseg=4 * fs, axis=0)
        ss = (ff >= MAINS_RANGE[0]) & (ff <= MAINS_RANGE[1])
        pk.append(ff[ss][np.argmax(PP[ss].sum(1))])
    return f0, float(np.std(pk)) if len(pk) > 1 else 0.0


def hum_leak(m, f0, fs=FS, already_hp=False):
    """uV of hum that is STILL in the 8-30 Hz decoder band after the notch at f0 (per channel)."""
    x = np.asarray(m, float) if already_hp else _hp(m, fs)
    y = Notch(list(range(x.shape[1])), f0=f0, fs=fs).process(x)
    h = sosfilt(butter(4, MAINS_RANGE, btype="bandpass", fs=fs, output="sos"), y, axis=0)   # only the hum
    z = sosfilt(butter(4, (8, 30), btype="bandpass", fs=fs, output="sos"), h, axis=0)[2 * fs:]
    return np.sqrt(np.mean(z ** 2, axis=0)) if len(z) else np.zeros(x.shape[1])


def signal_check(m, fs=FS):
    """m: (n, 2) montaged C3, C4 (uV), ~10-15 s. Returns numbers + verdict + advice."""
    m = np.nan_to_num(np.asarray(m, float))
    if len(m) < 4 * fs:
        return dict(rms_8_30=[0.0, 0.0], hum_50=[0.0, 0.0], hum_left=[0.0, 0.0], mains_hz=50.0, mains_drift_hz=0.0,
                    slow_1_4=[0.0, 0.0], ptp=[0.0, 0.0], alpha_peak_hz=0.0, level=2, verdict="BAD",
                    advice=[f"Too little data ({len(m) / fs:.1f} s) - no signal was received."])
    full = _hp(m, fs)
    m = full[fs:]                                                   # drop 1 s
    f0, drift = mains_freq(m, fs, already_hp=True)
    leak = hum_leak(full, f0, fs, already_hp=True)
    clean = Notch([0, 1], f0=f0, fs=fs).process(full)[fs:]          # what the decoder gets
    f, P = welch(m, fs=fs, nperseg=2 * fs, axis=0)
    fc, Pc = welch(clean, fs=fs, nperseg=2 * fs, axis=0)
    band = lambda F, PP, lo, hi: PP[(F >= lo) & (F < hi)].sum(0) * (F[1] - F[0])   # noqa: E731  power in band
    rms = np.sqrt(band(fc, Pc, 8, 30))
    hum = np.sqrt(band(f, P, f0 - 1, f0 + 1))
    low = np.sqrt(band(fc, Pc, 1, 4))
    alpha_peak = float(fc[(fc >= 7) & (fc <= 14)][np.argmax(Pc[(fc >= 7) & (fc <= 14)].mean(1))])
    ptp = np.ptp(clean, axis=0)
    res = dict(rms_8_30=rms.round(1).tolist(), hum_50=hum.round(1).tolist(), hum_left=leak.round(2).tolist(),
               mains_hz=round(f0, 3), mains_drift_hz=round(drift, 2), slow_1_4=low.round(1).tolist(),
               ptp=ptp.round(0).tolist(), alpha_peak_hz=alpha_peak)
    advice, level = [], 0                                      # 0 good, 1 fair, 2 bad
    if abs(f0 - 50) >= 0.25:
        advice.append(f"Hum is at {f0:.2f} Hz, not 50 Hz (generator / inverter?). The filter is moved to {f0:.2f} Hz.")
    if drift > 0.3:
        advice.append(f"The hum frequency wanders ({drift:.2f} Hz): an unsteady generator. Run the laptop on battery and "
                      "keep away from the generator and its cables.")
    for k, ch in enumerate(("C3", "C4")):
        if leak[k] > LEAK_BAD or hum[k] > HUM_EXTREME:
            level = 2
            advice.append(f"{ch}: hum {hum[k]:.0f} uV and {leak[k]:.1f} uV of it still gets into the 8-30 Hz signal after "
                          f"filtering (too much). Unplug the charger; press the {ch} pad and the "
                          f"{'left' if k == 0 else 'right'} ear clip firmly onto skin; move away from cables/generator.")
        elif leak[k] > LEAK_FAIR:
            level = max(level, 1)
            advice.append(f"{ch}: {leak[k]:.1f} uV of hum still gets past the filter. Improve contact / unplug charger.")
        elif hum[k] > HUM_CONTACT:                 # removed by the filter: a tip only, does not lower the verdict
            advice.append(f"Tip ({ch}): raw hum {hum[k]:.0f} uV is removed by the filter (only {leak[k]:.2f} uV left), "
                          f"so the signal is usable. It usually means the {ch} pad or the "
                          f"{'left' if k == 0 else 'right'} ear clip could sit better.")
        if rms[k] < 2:
            level = 2
            advice.append(f"{ch}: almost no EEG ({rms[k]:.1f} uV) - pad not touching the scalp?")
        elif rms[k] > 50:
            level = 2
            advice.append(f"{ch}: very large signal ({rms[k]:.0f} uV) - loose contact or muscle tension.")
        if ptp[k] > 1500:
            level = max(level, 1)
            advice.append(f"{ch}: big jumps (peak-to-peak {ptp[k]:.0f} uV) - keep still, relax jaw.")
    res["level"] = level
    res["verdict"] = ["GOOD", "FAIR", "BAD"][level]
    if level == 0 and all(x.startswith("Tip") or "not 50 Hz" in x for x in advice):
        advice.insert(0, "Signal looks fine.")
    res["advice"] = advice or ["Signal looks fine."]
    return res


def check_stream(res, arrivals, fs=FS):
    """Add the headphones' data rate to a signal check. arrivals = [(clock s, samples so far)].
    2026-10-29: the link sometimes delivered ~105 samples/s instead of 250, or stalled and then burst; then
    the EEG and the arrows no longer line up. BAD below 90 % of 250/s or with pauses over 1 s."""
    if len(arrivals) < 2:
        return res
    (t0, n0), (t1, n1) = arrivals[0], arrivals[-1]
    rate = (n1 - n0) / (t1 - t0) if t1 > t0 else float(fs)
    pause = max(b[0] - a[0] for a, b in zip(arrivals, arrivals[1:]))
    res = dict(res, samples_per_s=round(rate, 1), longest_pause_s=round(pause, 2))
    if rate < 0.9 * fs or pause > 1.0:
        res["level"] = 2
        res["verdict"] = "BAD"
        adv = [a for a in res["advice"] if a != "Signal looks fine."]
        res["advice"] = [f"Bluetooth: the headphones send {rate:.0f} samples/s (should be {fs}), longest pause "
                         f"{pause:.1f} s. Arrows and EEG would not line up. Move the laptop closer, nothing in "
                         "between, turn off other Bluetooth devices; if it stays, Disconnect and Connect again."] + adv
    return res
