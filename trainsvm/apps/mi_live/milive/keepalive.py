"""Keep the EEG headphones awake.

The Neiry / USAMS-YX05 headphones switch themselves off when no music is playing (they are made as
music headphones). While MI Live runs, this plays a short, quiet, high-frequency tone (default 17 kHz,
0.4 s) into the HEADPHONES' audio output every 20 s, so they think music is playing and stay on.

  * Only the headphones' own audio output is used (name contains USAMS / YX05 / Headphone ...),
    never the laptop speakers, so nobody in the room hears it.
  * Needs the headphones' AUDIO side connected (Windows: Bluetooth settings -> USAMS-YX05 -> Connect;
    Linux / Jetson: paired in bluetoothctl, shows up as a bluez sink). If it is not there yet, it looks
    again before every tone, so it starts by itself once the audio connects.
  * Soft 50 ms fade in / out: no click. 17 kHz is far above the 8-30 Hz EEG band used by the decoder.
  * Every tone is logged to _out/keepalive_log.csv (time, device, ok) so you can line it up with the EEG.

Windows / any OS with sounddevice: plays through PortAudio.
Linux without sounddevice (Jetson): writes one small .wav and plays it with paplay on the bluez sink
(or aplay as a last try).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

HEADSET_WORDS = ("USAMS", "YX05", "LEHeadPhones", "Neiry", "Capsule")   # not plain "Headphones": the laptop jack is called that too
FS_AUDIO = 44100


def keepalive_tone(freq=17000.0, ms=400, amp=0.08, fs=FS_AUDIO):
    t = np.arange(int(fs * ms / 1000)) / fs
    y = amp * np.sin(2 * np.pi * freq * t)
    r = min(int(0.05 * fs), len(y) // 2)
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, r))      # smooth (raised-cosine) fade
    y[:r] *= ramp
    y[-r:] *= ramp[::-1]
    return y.astype(np.float32)


def _is_headset(name):
    n = name.lower()
    return any(w.lower() in n for w in HEADSET_WORDS) and "microphone" not in n and "hands-free" not in n


class KeepAlive:
    def __init__(self, every_s=20.0, freq=17000.0, amp=0.08, ms=400, device=None, log_path=None, enabled=True):
        self.every_s, self.freq, self.amp, self.ms = float(every_s), float(freq), float(amp), int(ms)
        self.prefer = device                    # part of the output name, or None = find the headphones
        self.enabled = enabled
        self.log_path = Path(log_path) if log_path else None
        self.buf = keepalive_tone(self.freq, self.ms, self.amp)
        self.device = None                      # name of the output in use
        self.sent = 0
        self.last_ok = None                     # time.time() of the last tone that played
        self.last_error = None
        self._stop = threading.Event()
        self._thread = None
        self._wav = None

    # ---------- finding the headphones' audio output ----------
    def _find_sd(self):
        import sounddevice as sd
        api = sd.default.hostapi
        outs = [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                if d["max_output_channels"] > 0 and d["hostapi"] == api]
        for i, n in outs:
            if self.prefer and self.prefer.lower() in n.lower():
                return i, n
        for i, n in outs:
            if not self.prefer and _is_headset(n):
                return i, n
        return None, None

    def _find_pulse_sink(self):
        if not shutil.which("pactl"):
            return None
        try:
            txt = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True,
                                 timeout=5).stdout
        except Exception:
            return None
        sinks = [ln.split("\t")[1] for ln in txt.splitlines() if "\t" in ln]
        for s in sinks:
            if self.prefer and self.prefer.lower() in s.lower():
                return s
        for s in sinks:
            if not self.prefer and s.startswith("bluez_"):
                return s
        return None

    # ---------- playing one tone ----------
    def _play_sd(self):
        import sounddevice as sd
        idx, name = self._find_sd()
        if idx is None:
            raise RuntimeError("headphones' audio output not found (connect USAMS-YX05 audio)")
        sd.play(self.buf, FS_AUDIO, device=idx, blocking=True)
        return name

    def _play_linux(self):
        if self._wav is None:
            fd, path = tempfile.mkstemp(suffix="_keepalive.wav")
            os.close(fd)
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(FS_AUDIO)
                w.writeframes((self.buf * 32767).astype("<i2").tobytes())
            self._wav = path
        sink = self._find_pulse_sink()
        if sink and shutil.which("paplay"):
            subprocess.run(["paplay", "--device=" + sink, self._wav], timeout=10, check=True,
                           capture_output=True)
            return sink
        if shutil.which("aplay") and self.prefer:
            subprocess.run(["aplay", "-q", "-D", self.prefer, self._wav], timeout=10, check=True,
                           capture_output=True)
            return self.prefer
        raise RuntimeError("no Bluetooth audio sink (pair the headphones' audio: bluetoothctl connect <MAC>)")

    def beat(self):
        """Play one tone now. Returns True if it played."""
        try:
            try:
                import sounddevice  # noqa: F401
                have_sd = True
            except Exception:
                have_sd = False
            if have_sd:
                try:
                    name = self._play_sd()
                except Exception:
                    if sys.platform.startswith("linux"):
                        name = self._play_linux()
                    else:
                        raise
            else:
                name = self._play_linux()
            self.device, self.last_ok, self.last_error = name, time.time(), None
            self.sent += 1
            ok = True
        except Exception as e:
            self.last_error = str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__
            ok = False
        self._log(ok)
        return ok

    def _log(self, ok):
        if self.log_path is None:
            return
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.log_path.exists()
            with open(self.log_path, "a", encoding="utf-8") as f:
                if new:
                    f.write("wall_time,device,ok,error\n")
                err = (self.last_error or "").replace(",", ";")
                f.write(f"{time.time():.3f},{(self.device or '').replace(',', ';')},{int(ok)},{err}\n")
        except Exception:
            pass

    # ---------- the 20 s loop ----------
    def start(self):
        if not self.enabled or self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="headset-keepalive", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            self.beat()
            self._stop.wait(self.every_s)

    def stop(self):
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None:
            t.join(timeout=2)
        if self._wav:
            try:
                os.remove(self._wav)
            except Exception:
                pass
            self._wav = None

    def status_text(self):
        if not self.enabled:
            return "keep-alive OFF"
        if self.last_ok is not None and time.time() - self.last_ok < self.every_s * 2 + 5:
            return f"keep-alive OK ({int(time.time() - self.last_ok)} s ago)"
        if self.last_error:
            return "keep-alive: headphones' audio NOT connected"
        return "keep-alive starting"
