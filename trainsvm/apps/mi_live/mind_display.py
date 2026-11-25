"""JETSON side: shows what Sushanth thinks - LEFT or RIGHT - using his trained model. 2026-11-01.

    python3 mind_display.py --source headset   headphones connected to this computer (Jetson: needs the ARM64
                                               BrainBit driver, see check_setup.sh)
    python3 mind_display.py                    wait for EEG from the laptop (tools/eeg_bridge.py), big display
    python3 mind_display.py --console          no window: prints LEFT / RIGHT in the terminal (e.g. over ssh)
    python3 mind_display.py --demo             no laptop, no headset: simulated EEG (hold the Left/Right keys)
    python3 mind_display.py --udp 127.0.0.1:5005   also send LEFT/RIGHT/STOP to a bot program (JSON over UDP)

What happens: 15 s signal check (sit still) -> 30 s settling (the model adapts to today's signal) -> live:
the screen shows LEFT or RIGHT when at least 75 % of the last 2 s of the model's outputs agree for 0.5 s
(same rule as MI Live); otherwise a dot (= rest / not sure). NO SIGNAL if data stops for over 1 s.
Keys: Esc quit, F full screen, C signal check again, Up/Down threshold.
"""
import argparse
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from mibci.dsp import apply_montage  # noqa: E402
from milive import settings as S  # noqa: E402
from milive.dsp_extra import signal_check  # noqa: E402
from milive.models import load_model  # noqa: E402
from milive.netstream import PORT, NetSource  # noqa: E402
from milive.pipeline import LivePipeline  # noqa: E402

BEST = C.REPO / "data" / "mi_bci" / "Sushanth" / "decoders_live" / "live_2026-11-01_082414.json"
CHECK_S, SETTLE_S = 15, 30


class Mind:
    """Everything except drawing: source -> signal check -> pipeline -> command. Usable without a window."""

    def __init__(self, model_path, source, udp=None, threshold=S.THRESHOLD, hold=S.HOLD_S, log=None):
        self.model = load_model(model_path)
        self.src = source
        self.pipe = LivePipeline(self.model)
        self.pipe.logic.threshold, self.pipe.logic.hold_s = threshold, hold
        self.sender = None
        if udp:
            from milive.commands import CommandSender
            self.sender = CommandSender()
            self.sender.set_udp(udp)
        self.log = open(log, "a") if log else None
        if self.log and self.log.tell() == 0:
            self.log.write("time,sample,v,command,artifact\n")
        self.restart_check()
        self.cmd, self.v, self.last_data = "STOP", 0.0, None
        self.rate = deque(maxlen=100)

    def restart_check(self):
        self.stage, self.buf, self.nbuf, self.check, self.live_from = "check", [], 0, None, None

    def step(self, now=None):
        now = time.time() if now is None else now
        x = self.src.read()
        if len(x):
            self.last_data = now
            self.rate.append((now, len(x)))
            outs = self.pipe.feed(x)
            if self.stage == "check":
                self.buf.append(apply_montage(x)[:, [1, 2]])
                self.nbuf += len(x)
                if self.nbuf >= CHECK_S * S.FS:
                    self.check = signal_check(np.vstack(self.buf))
                    self.pipe.set_mains(self.check["mains_hz"])
                    self.pipe.reset_alignment()          # adapt from now on (drops the settling seconds)
                    self.stage, self.live_from, self.buf = "settle", self.pipe.n, []
            elif self.stage == "settle" and self.pipe.n - self.live_from >= SETTLE_S * S.FS:
                self.stage = "live"
            if outs:
                o = outs[-1]
                self.v = float(o.v)
                self.cmd = o.cmd if self.stage == "live" else "STOP"
                if self.log:
                    for q in outs[::5]:
                        self.log.write(f"{time.time():.2f},{q.i},{q.v:.3f},{self.cmd},{int(q.bad)}\n")
        if self.last_data is None or now - self.last_data > 1.0:
            self.cmd = "NO SIGNAL"
        if self.sender is not None:
            self.sender.send(self.cmd if self.cmd in ("LEFT", "RIGHT") else "STOP", self.v, 0.0)
        return self.cmd

    def samples_per_s(self):
        r = [p for p in self.rate if p[0] >= (self.rate[-1][0] - 3 if self.rate else 0)]
        if len(r) < 2:
            return 0.0
        return sum(n for _, n in r[1:]) / max(1e-6, r[-1][0] - r[0][0])

    def status(self):
        s = {"check": f"Signal check: sit still, relax ({min(CHECK_S, self.nbuf // S.FS)}/{CHECK_S} s)",
             "settle": f"Settling to today's signal ({(self.pipe.n - (self.live_from or 0)) // S.FS}/{SETTLE_S} s)"
                       " - relax",
             "live": "LIVE - imagine squeezing your LEFT or RIGHT hand"}[self.stage]
        if self.check:
            s += f"   |   signal {self.check['verdict']}"
        return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(BEST))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--source", choices=["net", "headset", "demo"], default="net")
    ap.add_argument("--demo", action="store_true", help="same as --source demo: simulated EEG, Left/Right keys")
    ap.add_argument("--console", action="store_true", help="no window, print to the terminal")
    ap.add_argument("--udp", default=None, help="send commands to host:port (JSON, like MI Live)")
    ap.add_argument("--threshold", type=float, default=S.THRESHOLD)
    ap.add_argument("--hold", type=float, default=S.HOLD_S)
    ap.add_argument("--seconds", type=float, default=0, help="stop after this many seconds (tests)")
    a = ap.parse_args()
    S.OUT_DIR.mkdir(exist_ok=True)
    a.demo = a.demo or a.source == "demo"
    if a.source == "headset":
        from mibci.sources import HeadphonesSource
        if sys.platform != "win32":
            from milive.driver import explain, status
            st = status()
            if not st["ok"]:
                sys.exit(explain(st))
        src = HeadphonesSource()
        print("Searching for the headphones (8 s) ...")
        devs = src.scan(8)
        if not devs:
            sys.exit("No headphones found: switch them on, keep them close, and try again.")
        print(f"Connecting to {devs[0]['name']} {devs[0]['serial']} ...")
        src.connect(devs[0]["info"])
        src.start()
    elif a.demo:
        from mibci.sources import SimulatedSource
        src = SimulatedSource(skill=0.8, seed=2)
        src.start()
    else:
        src = NetSource(port=a.port)
    mind = Mind(a.model, src, udp=a.udp, threshold=a.threshold, hold=a.hold,
                log=S.OUT_DIR / f"mind_display_{time.strftime('%Y-%m-%d')}.csv")
    print(f"Model: {mind.model.name}\n  {a.model}")
    print("Waiting for EEG" + ("" if a.source != "net" or a.demo else
                               f" on port {a.port} (start tools/eeg_bridge.py on the laptop)"))
    t0 = time.time()
    if a.console:
        last, shown = 0, None
        try:
            while not (a.seconds and time.time() - t0 > a.seconds):
                cmd = mind.step()
                if cmd != shown or time.time() - last > 2:
                    print(f"{time.strftime('%H:%M:%S')}  {cmd:9s}  v={mind.v:+.2f}  {mind.samples_per_s():3.0f}/s  "
                          f"{mind.status()}", flush=True)
                    shown, last = cmd, time.time()
                time.sleep(0.04)
        except KeyboardInterrupt:
            pass
        return
    import tkinter as tk
    root = tk.Tk()
    root.title("Mind display - " + mind.model.name)
    root.configure(bg="black")
    root.geometry("1000x620")
    cv = tk.Canvas(root, bg="black", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    state = dict(full=False)
    if a.demo:
        root.bind("<KeyPress-Left>", lambda e: src.set_task(C.LEFT))
        root.bind("<KeyPress-Right>", lambda e: src.set_task(C.RIGHT))
        root.bind("<KeyRelease-Left>", lambda e: src.set_task(None))
        root.bind("<KeyRelease-Right>", lambda e: src.set_task(None))
    root.bind("<Escape>", lambda e: root.destroy())
    root.bind("<f>", lambda e: (state.update(full=not state["full"]), root.attributes("-fullscreen", state["full"])))
    root.bind("<c>", lambda e: mind.restart_check())
    root.bind("<Up>", lambda e: setattr(mind.pipe.logic, "threshold", min(0.95, mind.pipe.logic.threshold + 0.05)))
    root.bind("<Down>", lambda e: setattr(mind.pipe.logic, "threshold", max(0.1, mind.pipe.logic.threshold - 0.05)))
    col = dict(LEFT="#4aa3ff", RIGHT="#ffb347", STOP="#5b6570")

    def draw():
        cmd = mind.step()
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 300)
        cv.delete("all")
        if cmd == "LEFT":
            cv.create_text(W / 2, H * 0.42, text="◀  LEFT", fill=col["LEFT"], font=("", int(H / 5), "bold"))
        elif cmd == "RIGHT":
            cv.create_text(W / 2, H * 0.42, text="RIGHT  ▶", fill=col["RIGHT"], font=("", int(H / 5), "bold"))
        elif cmd == "NO SIGNAL":
            cv.create_text(W / 2, H * 0.42, text="NO SIGNAL", fill="#ff5c5c", font=("", int(H / 9), "bold"))
            cv.create_text(W / 2, H * 0.58, text="start tools/eeg_bridge.py on the laptop" if a.source == "net"
                           and not a.demo else "headphones on and connected?",
                           fill="#7b8794", font=("", 14))
        else:
            cv.create_oval(W / 2 - 18, H * 0.42 - 18, W / 2 + 18, H * 0.42 + 18, fill=col["STOP"], outline="")
        # confidence bar: -1 (left) .. +1 (right), thresholds marked
        bx0, bx1, by = W * 0.15, W * 0.85, H * 0.72
        cv.create_rectangle(bx0, by - 10, bx1, by + 10, outline="#2c3540")
        thr = mind.pipe.logic.threshold
        for s in (-thr, thr):
            xx = (bx0 + bx1) / 2 + s * (bx1 - bx0) / 2
            cv.create_line(xx, by - 16, xx, by + 16, fill="#46525f", width=2)
        xv = (bx0 + bx1) / 2 + max(-1, min(1, mind.v)) * (bx1 - bx0) / 2
        if mind.stage == "live" and cmd != "NO SIGNAL":
            cv.create_rectangle(min(xv, (bx0 + bx1) / 2), by - 8, max(xv, (bx0 + bx1) / 2), by + 8,
                                fill=col["LEFT"] if mind.v < 0 else col["RIGHT"], outline="")
        cv.create_text(bx0, by + 28, text="left", fill="#7b8794", font=("", 11), anchor="w")
        cv.create_text(bx1, by + 28, text="right", fill="#7b8794", font=("", 11), anchor="e")
        cv.create_text(W / 2, H * 0.86, text=mind.status(), fill="#e8edf2", font=("", 14))
        cv.create_text(W / 2, H * 0.93, text=f"{mind.samples_per_s():.0f} samples/s   threshold {thr:.2f} (Up/Down)"
                       f"   F full screen   C signal check   Esc quit   |   {mind.model.name}",
                       fill="#7b8794", font=("", 10))
        if a.seconds and time.time() - t0 > a.seconds:
            root.destroy()
            return
        root.after(40, draw)
    root.after(100, draw)
    root.mainloop()


if __name__ == "__main__":
    main()
