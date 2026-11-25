#!/usr/bin/env python3
"""MI Live + phone -> Arduino bot (bot_examples/eeg_bot/eeg_bot.ino). Runs on the Jetson.

  STEERING  LEFT / RIGHT from the EEG: MI Live sends its command by UDP to 127.0.0.1:5005 (milive/commands.py)
  PHONE     the MI Live control page (linux/phone/index.html): open http://<jetson-ip>:8080 on the phone
            (same Wi-Fi as the Jetson). It shows MI Live live (COMMAND state, LEFT/RIGHT bar, steady clock,
            last turn, EEG and robot status) and has COMMAND, FORWARD / BACK (only WHILE held), STOP, speed
            and the COMMAND-rule settings. Portrait and landscape.
  LIVE      MI Live sends its live state 20 times a second (UDP, {"state": {...}}); the page receives it as a
            Server-Sent Events stream (GET /events, 20 messages a second).
  COMMAND   the phone's COMMAND button = Space in MI Live: the COMMAND switch, ON / OFF. It is sent to MI Live
            as "PRESS" by UDP to 127.0.0.1:5007 (settings as {"set": {...}}). While ON, a side that stays steady
            for 2 s gives one turn. Only a press (or STOP) switches it OFF.
  OUT       one line to the Arduino over USB serial, 20 times a second:  <F|B|S><L|R|C><000-255>\\n

Safety (on top of the Arduino's own 0.5 s link timeout):
  - phone: no "hold" message for 0.4 s (button released, page closed, Wi-Fi lost)   -> drive STOP
  - EEG:   no MI Live command for 1 s (MI Live closed, STOP during artifacts)       -> steering centre
  - the big red STOP on the page and Ctrl+C here -> STOP

    python3 bot_bridge.py                     auto-finds the Arduino (/dev/ttyACM*, /dev/ttyUSB*)
    python3 bot_bridge.py --serial /dev/ttyUSB0 --http-port 8080 --speed 180
    python3 bot_bridge.py --test              wheel test through the Arduino, then exit
    python3 bot_bridge.py --no-serial         no Arduino: print what would be sent (any computer)
"""
import argparse
import glob
import json
import mimetypes
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PHONE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone")
PHONE_FILES = {"/": "index.html", "/index.html": "index.html", "/manifest.webmanifest": "manifest.webmanifest",
               "/icon.svg": "icon.svg"}
STREAM_HZ = 20
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("image/svg+xml", ".svg")
EEG_TO_STEER = {"LEFT": "L", "RIGHT": "R", "STOP": "C", "FORWARD": "C"}
LETTER_TO_STEER = {"L": "L", "R": "R", "S": "C", "F": "C"}


def now():
    return time.strftime("%H:%M:%S")


def log(msg):
    print(f"[bot] {now()} {msg}", flush=True)


class State:
    def __init__(self, speed, drive_timeout=0.4, steer_timeout=1.0):
        self.lock = threading.Lock()
        self.drive, self.t_drive = "S", 0.0
        self.steer, self.t_steer, self.eeg_cmd = "C", 0.0, "-"
        self.speed = int(speed)
        self.drive_timeout, self.steer_timeout = drive_timeout, steer_timeout
        self.arduino = ""                           # last status line from the Arduino
        self.gate, self.t_gate = "", 0.0            # MI Live's press-to-command state (its UDP "gate" field)
        self.serial_ok = False
        self.n_phone = 0
        self.live, self.t_live = None, 0.0          # MI Live's live state (its UDP "state" messages)

    def set_drive(self, d, speed=None):
        with self.lock:
            self.drive, self.t_drive = d, time.time()
            if speed is not None:
                self.speed = max(0, min(255, int(speed)))
            self.n_phone += 1

    def set_steer(self, s, eeg_cmd):
        with self.lock:
            self.steer, self.t_steer, self.eeg_cmd = s, time.time(), eeg_cmd

    def line(self):
        """The line for the Arduino now, with the timeouts applied."""
        with self.lock:
            return self.line_unlocked(time.time())

    def set_gate(self, text):
        with self.lock:
            self.gate, self.t_gate = text, time.time()

    def set_live(self, state):
        with self.lock:
            self.live, self.t_live = state, time.time()

    def status(self):
        t = time.time()
        with self.lock:
            fresh = self.live is not None and t - self.t_live <= 1.5
            return dict(line=self.line_unlocked(t), eeg=self.eeg_cmd if t - self.t_steer <= self.steer_timeout else "none",
                        gate=self.gate if t - self.t_gate <= 1.5 else "",
                        eeg_age=round(t - self.t_steer, 1) if self.t_steer else None, speed=self.speed,
                        drive=self.drive if t - self.t_drive <= self.drive_timeout else "S",
                        arduino=self.arduino, serial=self.serial_ok,
                        mi_live=fresh, live=self.live if fresh else None, t=round(t, 3))

    def line_unlocked(self, t):
        d = self.drive if t - self.t_drive <= self.drive_timeout else "S"
        s = self.steer if t - self.t_steer <= self.steer_timeout else "C"
        return f"{d}{s}{self.speed:03d}"


# ------------------------------------------------------------------ EEG steering from MI Live (UDP)
def udp_loop(st, host, port, stop):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError as e:
        sys.exit(f"[bot] cannot listen for MI Live on UDP {host}:{port}: {e} (another bot program running?)")
    sock.settimeout(0.2)
    last = None
    while not stop.is_set():
        try:
            data, _ = sock.recvfrom(2048)
        except socket.timeout:
            continue
        txt = data.decode(errors="ignore").strip()
        cmd = None
        if txt.startswith("{"):
            try:
                j = json.loads(txt)
                if "state" in j:                        # MI Live's live state for the phone page
                    st.set_live(j["state"])
                    continue
                cmd = str(j.get("cmd", "")).upper()
                if "gate" in j:
                    st.set_gate(str(j["gate"]))
            except ValueError:
                pass
            steer = EEG_TO_STEER.get(cmd)
        else:
            steer = LETTER_TO_STEER.get(txt[:1].upper())
            cmd = {"L": "LEFT", "R": "RIGHT"}.get(steer, "STOP")
        if steer is None:
            continue
        st.set_steer(steer, cmd)
        if cmd != last:
            log(f"EEG: {cmd}")
            last = cmd


# ------------------------------------------------------------------ phone page (Wi-Fi)
def phone_file(name):
    """A file of the phone page (linux/phone/). Read on every request, so editing it needs no restart."""
    path = os.path.join(PHONE_DIR, name)
    with open(path, "rb") as f:
        return f.read(), (mimetypes.guess_type(path)[0] or "application/octet-stream")


SETTINGS = {"threshold": (55, 95), "hold_s": (0.5, 5.0), "move_s": (0.2, 2.0)}


def send_press(port, what="PRESS"):
    """The phone's COMMAND / STOP button or settings -> MI Live, which owns the COMMAND switch logic."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(what.encode(), ("127.0.0.1", int(port)))
        s.close()
        return True
    except OSError:
        return False


def make_handler(st, press_port=5007, stream_hz=STREAM_HZ):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            b = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _events(self):
            """Server-Sent Events: the live state, `stream_hz` times a second, until the phone disconnects."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            period, seq = 1.0 / stream_hz, 0
            try:
                self.wfile.write(b"retry: 1000\n\n")             # the browser reconnects 1 s after a drop
                while True:
                    seq += 1
                    d = st.status()
                    d["seq"] = seq
                    self.wfile.write(("data: " + json.dumps(d, separators=(",", ":")) + "\n\n").encode())
                    self.wfile.flush()
                    time.sleep(period)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return                                         # phone closed the page / lost Wi-Fi

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in PHONE_FILES:
                try:
                    body, ctype = phone_file(PHONE_FILES[u.path])
                except OSError:
                    self._send(500, "phone page files missing (linux/phone/)", "text/plain")
                    return
                if PHONE_FILES[u.path] == "index.html":
                    body = body.replace(b"__SPEED__", str(st.speed).encode())
                self._send(200, body, ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
            elif u.path == "/events":
                self._events()
            elif u.path == "/cmd":
                d = q.get("d", ["S"])[0].upper()[:1]
                if d not in "FBS":
                    d = "S"
                sp = q.get("speed", [None])[0]
                st.set_drive(d, int(sp) if sp and sp.isdigit() else None)
                self._send(200, "ok", "text/plain")
            elif u.path == "/press":
                ok = send_press(press_port, "PRESS")
                log("phone: COMMAND")
                self._send(200, "COMMAND pressed" if ok else "MI Live not reachable", "text/plain")
            elif u.path in ("/cancel", "/stop"):
                st.set_drive("S")
                send_press(press_port, "CANCEL")
                log("phone: STOP")
                self._send(200, "ok", "text/plain")
            elif u.path == "/set":
                new = {}
                for k, (lo, hi) in SETTINGS.items():
                    try:
                        if k in q:
                            new[k] = min(hi, max(lo, float(q[k][0])))
                    except ValueError:
                        pass
                if new:
                    send_press(press_port, json.dumps({"set": new}))
                    log(f"phone: settings {new}")
                self._send(200, json.dumps(new), "application/json")
            elif u.path == "/status":
                self._send(200, json.dumps(st.status()), "application/json")
            else:
                self._send(404, "not found", "text/plain")
    return H


# ------------------------------------------------------------------ serial to the Arduino
def find_port():
    ports = sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*"))
    return ports[0] if ports else None


class Arduino:
    def __init__(self, port, st, dry=False):
        self.port, self.st, self.dry, self.ser = port, st, dry, None

    def open(self):
        if self.dry:
            self.st.serial_ok = True
            return True
        import serial
        port = self.port or find_port()
        if not port:
            return False
        try:
            self.ser = serial.Serial(port, 115200, timeout=0, write_timeout=0.2)
        except Exception as e:
            log(f"cannot open {port}: {e}")
            return False
        time.sleep(2.0)                              # an Uno resets when the port opens
        self.ser.reset_input_buffer()
        self.st.serial_ok = True
        log(f"Arduino on {port}")
        return True

    def write(self, line):
        if self.dry:
            return True
        try:
            self.ser.write((line + "\n").encode())
            return True
        except Exception as e:
            log(f"Arduino lost ({e}) - reconnecting")
            self.close()
            return False

    def read(self):
        if self.dry or self.ser is None:
            return
        try:
            data = self.ser.read(256)
        except Exception:
            return
        if data:
            txt = data.decode(errors="ignore").strip().splitlines()
            if txt:
                self.st.arduino = txt[-1]

    def close(self):
        self.st.serial_ok = False
        if self.ser is not None:
            try:
                self.ser.write(b"SC000\n")
                self.ser.close()
            except Exception:
                pass
        self.ser = None


def wheel_test(ard, speed):
    seq = [("spin LEFT", f"SL{speed:03d}"), ("spin RIGHT", f"SR{speed:03d}"), ("FORWARD", f"FC{speed:03d}"),
           ("curve LEFT", f"FL{speed:03d}"), ("curve RIGHT", f"FR{speed:03d}"), ("BACK", f"BC{speed:03d}")]
    log("wheel test - lift the wheels off the table first")
    for name, line in seq:
        log(f"  {name}")
        t = time.time()
        while time.time() - t < 1.5:
            ard.write(line)
            time.sleep(0.05)
        t = time.time()
        while time.time() - t < 0.5:
            ard.write(f"SC{speed:03d}")
            time.sleep(0.05)
    log("done. Wrong direction? swap that motor's wires, or INVERT_LEFT / INVERT_RIGHT in eeg_bot.ino")


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))            # no packet is sent; just picks the outgoing interface
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


def main():
    ap = argparse.ArgumentParser(description="MI Live (steering) + phone (drive) -> Arduino bot")
    ap.add_argument("--serial", default=None, help="Arduino port; default: first /dev/ttyACM* or /dev/ttyUSB*")
    ap.add_argument("--udp-port", type=int, default=5005, help="where MI Live sends its commands")
    ap.add_argument("--http-port", type=int, default=8080, help="phone page port")
    ap.add_argument("--press-port", type=int, default=5007, help="where MI Live listens for the COMMAND button")
    ap.add_argument("--speed", type=int, default=180, help="start speed 0-255 (the phone slider changes it)")
    ap.add_argument("--test", action="store_true", help="wheel test through the Arduino, then exit")
    ap.add_argument("--no-serial", action="store_true", help="no Arduino: print the lines instead")
    ap.add_argument("--seconds", type=float, default=0, help="run this long (tests)")
    a = ap.parse_args()

    st = State(a.speed)
    ard = Arduino(a.serial, st, dry=a.no_serial)
    stop = threading.Event()
    if a.test:
        if not ard.open():
            sys.exit("[bot] no Arduino found on /dev/ttyACM* or /dev/ttyUSB* (USB cable? 'dialout' group?)")
        try:
            wheel_test(ard, a.speed)
        finally:
            ard.close()
        return

    threading.Thread(target=udp_loop, args=(st, "127.0.0.1", a.udp_port, stop), daemon=True).start()
    httpd = ThreadingHTTPServer(("0.0.0.0", a.http_port), make_handler(st, a.press_port))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    urls = ", ".join(f"http://{ip}:{a.http_port}" for ip in lan_ips()) or f"http://<jetson-ip>:{a.http_port}"
    log(f"phone page: {urls}   (phone on the same Wi-Fi)")
    log(f"EEG steering from MI Live on UDP 127.0.0.1:{a.udp_port}")

    t0, last_line, t_try, warned = time.time(), None, 0.0, False
    try:
        while not (a.seconds and time.time() - t0 > a.seconds):
            if not st.serial_ok and time.time() - t_try > 2:
                t_try = time.time()
                if not ard.open() and not warned:
                    log("waiting for the Arduino (USB cable plugged in? see /dev/ttyACM* or /dev/ttyUSB*)")
                    warned = True
            line = st.line()
            if st.serial_ok:
                ard.write(line)
                ard.read()
            if line != last_line:
                log(f"-> Arduino {line}" + ("" if st.serial_ok else "  (not connected)"))
                last_line = line
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.shutdown()
        ard.close()
        log("stopped (STOP sent to the Arduino)")


if __name__ == "__main__":
    main()
