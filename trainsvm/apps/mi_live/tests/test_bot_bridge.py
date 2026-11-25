"""linux/bot_bridge.py: EEG steering + phone drive -> one line for the Arduino, with the safety timeouts."""
import importlib.util
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("bot_bridge", Path(__file__).resolve().parents[1] / "linux" / "bot_bridge.py")
bb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bb)


def test_line_merges_drive_and_steer():
    st = bb.State(180)
    assert st.line() == "SC180"
    st.set_steer("L", "LEFT")
    assert st.line() == "SL180"
    st.set_drive("F", 200)
    assert st.line() == "FL200"
    st.set_steer("C", "STOP")
    st.set_drive("B")
    assert st.line() == "BC200"
    st.set_drive("F", 999)
    assert st.line() == "FC255"                      # speed clamped to 255


def test_timeouts_stop_and_centre():
    st = bb.State(150, drive_timeout=0.05, steer_timeout=0.1)
    st.set_drive("F")
    st.set_steer("R", "RIGHT")
    assert st.line() == "FR150"
    time.sleep(0.07)
    assert st.line() == "SR150"                      # phone quiet -> stop driving, EEG still steers
    time.sleep(0.05)
    assert st.line() == "SC150"                      # EEG quiet too -> centre


def test_eeg_mapping():
    assert bb.EEG_TO_STEER["LEFT"] == "L" and bb.EEG_TO_STEER["RIGHT"] == "R"
    assert bb.EEG_TO_STEER["STOP"] == "C" and bb.EEG_TO_STEER["FORWARD"] == "C"


def _free_port(kind):
    import socket
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_phone_command_button_reaches_mi_live_and_its_state_reaches_the_phone():
    import json
    import socket
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    press_port = _free_port(socket.SOCK_DGRAM)
    mi_live = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)      # stands in for MI Live's press port
    mi_live.bind(("127.0.0.1", press_port))
    mi_live.settimeout(2)
    st = bb.State(180)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), bb.make_handler(st, press_port))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read().decode()
        assert 'id="cmd"' in page and "COMMAND" in page and "/events" in page
        assert "COMMAND pressed" in urllib.request.urlopen(base + "/press").read().decode()
        assert mi_live.recvfrom(64)[0] == b"PRESS"
        urllib.request.urlopen(base + "/cancel").read()
        assert mi_live.recvfrom(64)[0] == b"CANCEL"

        # MI Live's UDP message carries the gate text -> the phone's /status shows it
        udp_port = _free_port(socket.SOCK_DGRAM)
        stop = threading.Event()
        threading.Thread(target=bb.udp_loop, args=(st, "127.0.0.1", udp_port, stop), daemon=True).start()
        time.sleep(0.3)
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(json.dumps(dict(cmd="LEFT", v=-0.8, d=-1.0, gate="LEFT  (steady for 1.0 s)")).encode(),
                  ("127.0.0.1", udp_port))
        for _ in range(20):
            j = json.loads(urllib.request.urlopen(base + "/status").read())
            if j["gate"]:
                break
            time.sleep(0.05)
        assert j["gate"].startswith("LEFT") and j["eeg"] == "LEFT" and j["line"] == "SL180"
        stop.set()
    finally:
        httpd.shutdown()
        mi_live.close()


# ------------------------------------------------------------------ the phone page: live stream, files, settings
def _serve(st, press_port):
    import threading
    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), bb.make_handler(st, press_port))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _read_events(url, n, timeout=3.0):
    """The first n Server-Sent Events from url, as dicts, plus how long they took."""
    import json
    import urllib.request
    out, t0 = [], time.time()
    with urllib.request.urlopen(url, timeout=timeout) as r:
        assert r.headers["Content-Type"].startswith("text/event-stream")
        for raw in r:
            line = raw.decode().strip()
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
                if len(out) >= n:
                    break
    return out, time.time() - t0


def test_phone_files_are_served():
    import urllib.request
    st = bb.State(170)
    httpd, base = _serve(st, _free_port_udp())
    try:
        page = urllib.request.urlopen(base + "/").read().decode()
        assert "__SPEED__" not in page and 'value="170"' in page          # current speed filled in
        for el in ('id="fwd"', 'id="back"', 'id="stop"', 'id="sp"', 'id="sheet"', "orientation:landscape"):
            assert el in page, el
        r = urllib.request.urlopen(base + "/manifest.webmanifest")
        assert r.headers["Content-Type"].startswith("application/manifest+json")
        assert b'"display": "standalone"' in r.read()
        assert urllib.request.urlopen(base + "/icon.svg").headers["Content-Type"].startswith("image/svg+xml")
    finally:
        httpd.shutdown()


def _free_port_udp():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_live_stream_20_per_second_with_mi_live_state():
    import json
    import socket
    import threading
    st = bb.State(180)
    httpd, base = _serve(st, _free_port_udp())
    udp_port, stop = _free_port_udp(), threading.Event()
    threading.Thread(target=bb.udp_loop, args=(st, "127.0.0.1", udp_port, stop), daemon=True).start()
    time.sleep(0.2)
    try:
        ev, _ = _read_events(base + "/events", 2)
        assert ev[0]["mi_live"] is False and ev[0]["live"] is None           # MI Live not running yet
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        state = dict(mode="switch", gate="ON", text="ON", cmd="STOP", v=-0.4, left=0.8, lead="LEFT", steady=1.2,
                     threshold=0.65, hold_s=2.0, move_s=0.6, last=None, turns=0,
                     eeg=dict(on=True, stalled=False, rate=250, fs=250, source="sim"), busy=None,
                     subject="Sushanth", model="m")
        tx.sendto(json.dumps(dict(state=state, t=time.time())).encode(), ("127.0.0.1", udp_port))
        time.sleep(0.15)
        assert st.line() == "SC180"                                         # a state message does not steer
        ev, took = _read_events(base + "/events", 21)
        assert ev[-1]["mi_live"] is True and ev[-1]["live"]["left"] == 0.8 and ev[-1]["live"]["subject"] == "Sushanth"
        assert [e["seq"] for e in ev] == list(range(1, 22))
        assert 0.8 <= took <= 1.6, took                                     # about 20 messages a second
        time.sleep(1.7)
        assert st.status()["live"] is None                                  # stale state is dropped after 1.5 s
    finally:
        stop.set()
        httpd.shutdown()


def test_settings_stop_and_hold_to_drive():
    import json
    import socket
    import urllib.request
    port = _free_port_udp()
    mi_live = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    mi_live.bind(("127.0.0.1", port))
    mi_live.settimeout(2)
    st = bb.State(180)
    httpd, base = _serve(st, port)
    try:
        # settings go to MI Live as {"set": ...}, clamped to safe ranges; junk is ignored
        got = json.loads(urllib.request.urlopen(base + "/set?threshold=99&hold_s=1.5&move_s=abc").read())
        assert got == {"threshold": 95.0, "hold_s": 1.5}
        assert json.loads(mi_live.recvfrom(256)[0]) == {"set": {"threshold": 95.0, "hold_s": 1.5}}
        # hold to drive: repeated /cmd keeps it moving; silence stops it within the 0.4 s timeout
        for _ in range(5):
            urllib.request.urlopen(base + "/cmd?d=F&speed=200").read()
            time.sleep(0.1)
        assert st.line() == "FC200"
        time.sleep(0.45)
        assert st.line() == "SC200"
        # STOP: drive stops at once and MI Live is told to switch COMMAND off
        urllib.request.urlopen(base + "/cmd?d=B").read()
        assert st.line() == "BC200"
        urllib.request.urlopen(base + "/stop").read()
        assert st.line() == "SC200" and mi_live.recvfrom(64)[0] == b"CANCEL"
    finally:
        httpd.shutdown()
        mi_live.close()
