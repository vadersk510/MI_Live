"""LAPTOP side: connect the headphones and send their raw EEG to the Jetson (which decodes and shows LEFT / RIGHT).
    python tools\\eeg_bridge.py                       headphones -> Jetson at 192.168.55.1 (USB-C)
    python tools\\eeg_bridge.py --to 10.0.0.5          another Jetson address
    python tools\\eeg_bridge.py --sim                  no headset: simulated EEG (to test the link)
Close MI Live first (the headphones can be connected to only one program)."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from mibci import config as C  # noqa: E402
from milive.netstream import PORT, NetSender  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--to", default="192.168.55.1")
ap.add_argument("--port", type=int, default=PORT)
ap.add_argument("--sim", action="store_true")
ap.add_argument("--seconds", type=float, default=0, help="stop after this many seconds (0 = until Ctrl+C)")
a = ap.parse_args()

if a.sim:
    from mibci.sources import SimulatedSource
    src = SimulatedSource(skill=0.8, seed=1)
    src.start()
    print("SIMULATED EEG (left 10 s, rest 5 s, right 10 s, rest 5 s, ...)")
else:
    from mibci.sources import HeadphonesSource
    src = HeadphonesSource()
    print("Searching for the headphones (8 s) ... put them on and switch them on.")
    devs = src.scan()
    if not devs:
        sys.exit("No headphones found. Switch them on, keep them close, and run this again.")
    print(f"Connecting to {devs[0]['name']} ({devs[0]['serial']}) ...")
    src.connect(devs[0]["info"])
    src.start()
snd = NetSender(a.to, a.port)
print(f"Sending EEG to the Jetson at {a.to}:{a.port}. Ctrl+C to stop.")
t0 = last = time.time()
n_last = 0
try:
    while True:
        if a.sim:
            el = (time.time() - t0) % 30
            src.set_task(C.LEFT if el < 10 else (C.RIGHT if 15 <= el < 25 else None))
        x = src.read()
        snd.send(x)
        now = time.time()
        if now - last >= 5:
            rate = (snd.sent - n_last) / (now - last)
            st = "connected" if snd.connected else "NOT connected - is mind_display running on the Jetson?"
            extra = "" if a.sim else f", battery {src.battery()} %, dropped {src.dropped_packets}"
            print(f"  {time.strftime('%H:%M:%S')}  Jetson {st}, {rate:.0f} samples/s sent{extra}", flush=True)
            last, n_last = now, snd.sent
        if a.seconds and now - t0 > a.seconds:
            break
        time.sleep(0.02)
except KeyboardInterrupt:
    pass
finally:
    snd.close()
    try:
        src.disconnect() if not a.sim else None
    except Exception:
        pass
    print("Stopped.")
