"""milive/gate.py: the COMMAND switch. Only a press switches it ON or OFF; while ON, a side that stays
steady for 2 s gives one turn."""
import sys
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from milive.gate import CommandGate, MOVE, OFF, ON  # noqa: E402

O = namedtuple("O", "d bad")
DT = 0.04                       # one decoder output every 40 ms


def outs(side, seconds, bad=False):
    d = -1.0 if side == "L" else 1.0
    return [O(d, bad) for _ in range(int(seconds / DT + 0.5))]


def feed(g, items, t0=0.0):
    cmds, t = [], t0
    for o in items:
        t += DT
        cmds.append(g.update(t, [o]))
    return cmds, t


def turns(cmds):
    """The turns in a command sequence, e.g. ['RIGHT', 'RIGHT']."""
    out, prev = [], "STOP"
    for c in cmds:
        if c != prev and c != "STOP":
            out.append(c)
        prev = c
    return out


def test_off_never_moves_whatever_the_signal():
    g = CommandGate(dt=DT)
    cmds, _ = feed(g, outs("L", 10) + outs("R", 10))
    assert set(cmds) == {"STOP"} and g.state == OFF and g.history == []


def test_steady_right_for_2_s_turns_right():
    g = CommandGate(dt=DT)
    assert g.press(0.0) == ON
    cmds, _ = feed(g, outs("R", 3.0))
    first = cmds.index("RIGHT") * DT
    assert 2.0 <= first <= 2.4, first             # ~2 s after the signal turns RIGHT
    assert 0.5 <= cmds.count("RIGHT") * DT <= 0.7  # one 0.6 s turn
    assert "LEFT" not in cmds


def test_steady_left_for_2_s_turns_left():
    g = CommandGate(dt=DT)
    g.press(0.0)
    cmds, _ = feed(g, outs("L", 3.0))
    assert turns(cmds) == ["LEFT"]


def test_less_than_2_s_does_nothing():
    g = CommandGate(dt=DT)
    g.press(0.0)
    cmds, _ = feed(g, (outs("L", 1.5) + outs("R", 1.5)) * 4)
    assert set(cmds) == {"STOP"} and g.state == ON


def test_stays_on_by_itself_for_ever_and_keeps_turning_while_steady():
    g = CommandGate(dt=DT)
    g.press(0.0)
    cmds, t = feed(g, outs("R", 6.0) + outs("L", 30.0))
    assert g.state in (ON, MOVE)                   # nothing switched it off
    tr = turns(cmds)
    assert tr[:2] == ["RIGHT", "RIGHT"] and "LEFT" in tr
    # a fresh 2 s is needed for each turn: about one turn per 2.6 s, never back to back
    assert 10 <= tr.count("LEFT") <= 13, tr.count("LEFT")


def test_second_press_switches_off_immediately_even_mid_turn():
    g = CommandGate(dt=DT)
    g.press(0.0)
    cmds, t = feed(g, outs("R", 2.3))
    assert g.state == MOVE and cmds[-1] == "RIGHT"
    assert g.press(t) == OFF
    cmds, _ = feed(g, outs("R", 5.0), t0=t)
    assert set(cmds) == {"STOP"} and g.state == OFF


def test_no_noise_check_artifact_flags_are_ignored():
    g = CommandGate(dt=DT)
    g.press(0.0)
    cmds, _ = feed(g, outs("L", 3.0, bad=True))
    assert turns(cmds) == ["LEFT"]


def test_switching_on_again_starts_a_fresh_clock():
    g = CommandGate(dt=DT)
    g.press(0.0)
    _, t = feed(g, outs("L", 1.8))                 # almost a turn ...
    g.press(t); g.press(t)                          # off and on again
    cmds, _ = feed(g, outs("L", 1.0), t0=t)
    assert set(cmds) == {"STOP"}                   # ... the 1.8 s before doesn't count


def test_settings():
    g = CommandGate(dt=DT, hold_s=1.0, move_s=1.0)
    g.press(0.0)
    cmds, _ = feed(g, outs("R", 2.5))
    assert 1.0 <= cmds.index("RIGHT") * DT <= 1.4
    assert 0.9 <= cmds.count("RIGHT") * DT <= 1.1
