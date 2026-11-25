"""linux/gpio_bot.py: the Jetson drives the motor driver from its pins (no microcontroller)."""
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("gpio_bot", Path(__file__).resolve().parents[1] / "linux" / "gpio_bot.py")
gb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gb)


class FakePins:
    def __init__(self):
        self.writes = []

    def write(self, levels):
        self.writes.append(list(levels))


def test_parse_mi_live_json_and_letters():
    msg = json.dumps(dict(cmd="LEFT", v=-0.7, d=-1.2, t=1.0)).encode()
    assert gb.parse(msg) == "LEFT"
    assert gb.parse(b"R\n") == "RIGHT" and gb.parse(b"S") == "STOP" and gb.parse(b"F") == "FORWARD"
    assert gb.parse(b"{bad json") is None and gb.parse(b"") is None and gb.parse(b'{"cmd": "JUMP"}') is None


def test_commands_to_pin_levels():
    p = FakePins()
    m = gb.Motors(p)
    m.set(gb.STATES["spin"]["LEFT"])
    assert p.writes[-1] == [0, 1, 1, 0]          # left wheel back, right wheel forward
    m.set(gb.STATES["spin"]["RIGHT"])
    assert p.writes[-1] == [1, 0, 0, 1]
    m.set(gb.STATES["spin"]["FORWARD"])
    assert p.writes[-1] == [1, 0, 1, 0]
    m.set(gb.STATES["spin"]["STOP"])
    assert p.writes[-1] == [0, 0, 0, 0]
    m.set(gb.STATES["arc"]["LEFT"])
    assert p.writes[-1] == [0, 0, 1, 0]          # arc: only the right wheel drives


def test_invert_and_no_shorted_pairs():
    p = FakePins()
    m = gb.Motors(p, invert_left=True)
    m.set((1, 1))
    assert p.writes[-1] == [0, 1, 1, 0]
    for lv in p.writes:                          # never both inputs of one motor high
        assert not (lv[0] and lv[1]) and not (lv[2] and lv[3])
