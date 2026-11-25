#!/usr/bin/env python3
"""MI Live -> 2-wheel bot driven straight from the Jetson's 40-pin header. No Arduino / microcontroller.

MI Live sends the command (LEFT / RIGHT / STOP / FORWARD) by UDP to 127.0.0.1:5005 every 0.25 s and on every
change (milive/commands.py). This program receives it and switches 4 GPIO pins that go to a motor-driver board
(L298N or TB6612FNG). The Jetson's pins only SIGNAL the driver; the motors run from their own battery.

Wiring (BOARD pin numbers on the 40-pin header; change with --pins):
    pin 29 -> IN1   pin 31 -> IN2      left motor  (driver outputs OUT1 / OUT2)
    pin 32 -> IN3   pin 33 -> IN4      right motor (driver outputs OUT3 / OUT4)
    pin 6 (GND) -> driver GND          a SHARED ground is required (battery minus goes there too)
    L298N: keep the ENA / ENB jumpers on.   TB6612FNG: PWMA / PWMB / STBY to 3.3 V (pin 1).
Commands:  LEFT = spin left (left wheel back, right wheel forward),  RIGHT = spin right,
           FORWARD = both forward,  STOP = all pins low.   --turn arc: turn with one wheel only (gentler).
Safety: STOP when no message arrives for 1 s (MI Live closed, crashed, or the network went quiet), on Ctrl+C,
and when the program ends. --speed below 1 slows the wheels by switching the pins on and off (software PWM,
no hardware PWM needed - Orin Nano hardware PWM on the header is unreliable on JetPack 6).

    python3 gpio_bot.py                    run (started by "START MI Live + BOT")
    python3 gpio_bot.py --test             wheel test: each wheel forward / back, then spin left / right
    python3 gpio_bot.py --dry-run          no pins, just print what it would do (any computer)
    python3 gpio_bot.py --invert-left      left wheel turns the wrong way? (or swap its two motor wires)
"""
import argparse
import json
import signal
import socket
import sys
import threading
import time

STATES = {  # (left, right): +1 forward, -1 backward, 0 off
    "spin": {"LEFT": (-1, 1), "RIGHT": (1, -1), "FORWARD": (1, 1), "STOP": (0, 0)},
    "arc": {"LEFT": (0, 1), "RIGHT": (1, 0), "FORWARD": (1, 1), "STOP": (0, 0)},
}
LETTERS = {"L": "LEFT", "R": "RIGHT", "F": "FORWARD", "S": "STOP"}


def now():
    return time.strftime("%H:%M:%S")


class Pins:
    """The 4 direction pins. dry=True prints instead of switching real pins."""

    def __init__(self, pins, dry=False):
        self.pins, self.dry, self.G = list(pins), dry, None
        if dry:
            return
        try:
            import Jetson.GPIO as G
        except Exception as e:                      # not a Jetson, or the library is missing
            sys.exit(f"[bot] cannot use the GPIO pins: {e}\n"
                     "      Run 'B1 - Bot setup (once)' (bash setup_gpio.sh), reboot, and try again.")
        self.G = G
        G.setwarnings(False)
        G.setmode(G.BOARD)
        try:
            G.setup(self.pins, G.OUT, initial=G.LOW)
        except Exception as e:
            sys.exit(f"[bot] cannot set pins {self.pins} as outputs: {e}\n"
                     "      Permission: run setup_gpio.sh and reboot.  Pin in use / wrong mode: try other pins "
                     "with --pins, or enable them as GPIO in 'sudo /opt/nvidia/jetson-io/jetson-io.py'.")

    def write(self, levels):
        if self.G is None:
            return
        pairs = list(zip(self.pins, levels))
        for p, v in pairs:                          # LOW first, then HIGH: never both inputs of a motor high
            if not v:
                self.G.output(p, self.G.LOW)
        for p, v in pairs:
            if v:
                self.G.output(p, self.G.HIGH)

    def close(self):
        if self.G is not None:
            self.write([0, 0, 0, 0])
            self.G.cleanup(self.pins)


class Motors:
    """Turns (left, right) in -1/0/+1 into pin levels; optional software PWM for --speed < 1."""

    def __init__(self, pins, speed=1.0, invert_left=False, invert_right=False, hz=50):
        self.pins, self.speed = pins, max(0.2, min(1.0, speed))
        self.inv = (-1 if invert_left else 1, -1 if invert_right else 1)
        self.state, self.period = (0, 0), 1.0 / hz
        self.lock, self.stop_evt = threading.Lock(), threading.Event()
        self._levels = None
        if self.speed < 1.0:
            threading.Thread(target=self._pwm, daemon=True).start()

    def _levels_for(self, state):
        out = []
        for m, inv in zip(state, self.inv):
            m *= inv
            out += [1, 0] if m > 0 else [0, 1] if m < 0 else [0, 0]
        return out

    def set(self, state):
        with self.lock:
            self.state = state
        if self.speed >= 1.0:
            lv = self._levels_for(state)
            if lv != self._levels:
                self.pins.write(lv)
                self._levels = lv

    def _pwm(self):
        on = self.period * self.speed
        while not self.stop_evt.is_set():
            with self.lock:
                lv = self._levels_for(self.state)
            if any(lv):
                self.pins.write(lv)
                time.sleep(on)
                self.pins.write([0, 0, 0, 0])
                time.sleep(self.period - on)
            else:
                self.pins.write(lv)
                time.sleep(self.period)

    def close(self):
        self.stop_evt.set()
        time.sleep(2 * self.period)
        self.pins.write([0, 0, 0, 0])


def parse(msg):
    """MI Live's JSON line ({"cmd": "LEFT", ...}) or a single letter L / R / F / S."""
    t = msg.decode(errors="ignore").strip()
    if not t:
        return None
    if t.startswith("{"):
        try:
            c = str(json.loads(t).get("cmd", "")).upper()
        except ValueError:
            return None
    else:
        c = LETTERS.get(t[0].upper(), t.upper())
    return c if c in STATES["spin"] else None


def wheel_test(motors, step=1.0):
    seq = [("left wheel FORWARD", (1, 0)), ("left wheel BACKWARD", (-1, 0)),
           ("right wheel FORWARD", (0, 1)), ("right wheel BACKWARD", (0, -1)),
           ("SPIN LEFT", (-1, 1)), ("SPIN RIGHT", (1, -1))]
    print("[bot] wheel test - lift the wheels off the table first", flush=True)
    for name, st in seq:
        print(f"[bot]   {name} ...", flush=True)
        motors.set(st)
        time.sleep(step)
        motors.set((0, 0))
        time.sleep(0.5)
    print("[bot] done. A wheel went the wrong way? Swap that motor's two wires (or use --invert-left / "
          "--invert-right).", flush=True)


def main():
    ap = argparse.ArgumentParser(description="MI Live -> bot motors on the Jetson GPIO pins (no microcontroller)")
    ap.add_argument("--pins", default="29,31,32,33", help="BOARD pins IN1,IN2,IN3,IN4 (default 29,31,32,33)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--turn", choices=["spin", "arc"], default="spin", help="spin on the spot, or arc (one wheel)")
    ap.add_argument("--speed", type=float, default=1.0, help="0.2-1.0; below 1 = software PWM on the pins")
    ap.add_argument("--timeout", type=float, default=1.0, help="STOP after this many seconds without a message")
    ap.add_argument("--invert-left", action="store_true")
    ap.add_argument("--invert-right", action="store_true")
    ap.add_argument("--test", action="store_true", help="wheel test, then exit")
    ap.add_argument("--dry-run", action="store_true", help="no GPIO: print only")
    ap.add_argument("--seconds", type=float, default=0, help="run this long, then stop (tests)")
    a = ap.parse_args()
    pins = [int(p) for p in a.pins.split(",")]
    if len(pins) != 4:
        sys.exit("[bot] --pins needs 4 numbers: IN1,IN2,IN3,IN4")

    io = Pins(pins, dry=a.dry_run)
    motors = Motors(io, a.speed, a.invert_left, a.invert_right)
    stopping = threading.Event()

    def finish(*_):
        stopping.set()
    signal.signal(signal.SIGINT, finish)
    signal.signal(signal.SIGTERM, finish)

    try:
        if a.test:
            wheel_test(motors)
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((a.host, a.port))
        except OSError as e:
            sys.exit(f"[bot] cannot listen on {a.host}:{a.port}: {e} (is another bot program running?)")
        sock.settimeout(0.1)
        print(f"[bot] {now()} ready: pins {pins} ({'dry run' if a.dry_run else 'GPIO'}), turn={a.turn}, "
              f"speed={a.speed:.2f}, listening on UDP {a.host}:{a.port}. Waiting for MI Live ...", flush=True)
        cmd, t_last, t0, quiet = "STOP", 0.0, time.time(), True
        while not stopping.is_set():
            if a.seconds and time.time() - t0 > a.seconds:
                break
            try:
                data, _ = sock.recvfrom(2048)
                c = parse(data)
                if c is not None:
                    t_last = time.time()
                    if quiet:
                        print(f"[bot] {now()} receiving commands from MI Live", flush=True)
                        quiet = False
                    if c != cmd:
                        cmd = c
                        motors.set(STATES[a.turn][cmd])
                        print(f"[bot] {now()} {cmd}", flush=True)
            except socket.timeout:
                pass
            if not quiet and time.time() - t_last > a.timeout:
                quiet = True
                if cmd != "STOP":
                    cmd = "STOP"
                    motors.set(STATES[a.turn]["STOP"])
                print(f"[bot] {now()} no command for {a.timeout:.0f} s - STOP (safety)", flush=True)
    finally:
        motors.set((0, 0))
        motors.close()
        io.close()
        print(f"[bot] {now()} stopped, all pins low", flush=True)


if __name__ == "__main__":
    main()
