"""COMMAND switch: the bot acts on the EEG only while you have switched it ON. Nothing switches it off but you.

  OFF   bot stands still; the decoder keeps running, its output is ignored.
  press (Space, the on-screen COMMAND button, or the phone's COMMAND button)  ->  ON
  ON    each decoder output (every 40 ms) is a vote, LEFT or RIGHT. The share of LEFT votes over the last
        SMOOTH_S is the confidence.
        RULE: when one side stays >= THRESHOLD for HOLD_S (2 s) in a row, the bot makes one turn of MOVE_S
        that way, then the clock starts again from zero (so a side that stays steady gives a turn every
        ~2.6 s). A dip below the threshold resets that side's clock.
  press again  ->  OFF (immediately, even in the middle of a turn)

No timeouts, no noise check, nothing automatic. (If the EEG stops arriving the app still sends STOP for
safety, but the switch stays where you put it.)
"""
from collections import deque

from . import settings as S

OFF, ON, MOVE = "OFF", "ON", "MOVE"

DEFAULTS = dict(threshold=0.65, hold_s=2.0, smooth_s=1.0, move_s=0.6, min_votes_s=0.2)


class CommandGate:
    def __init__(self, dt=S.OUT_DT, **kw):
        self.dt = dt
        self.p = dict(DEFAULTS)
        self.set(**kw)
        self.history = []                   # one dict per turn, for the log
        self.state, self.cmd, self.result, self.source = OFF, "STOP", None, "?"
        self.t_move = 0.0
        self.reset_clock()

    # ------------------------------------------------------------------ settings
    def set(self, **kw):
        for k, v in kw.items():
            if k not in self.p:
                raise KeyError(k)
            self.p[k] = float(v)

    def __getattr__(self, k):               # gate.threshold, gate.hold_s, ...
        p = self.__dict__.get("p")
        if p is not None and k in p:
            return p[k]
        raise AttributeError(k)

    # ------------------------------------------------------------------ state
    def reset_clock(self):
        self.votes = deque()                # +1 = RIGHT, -1 = LEFT (last smooth_s)
        self.run = {"LEFT": 0, "RIGHT": 0}  # outputs in a row at or above the threshold
        self.left_conf = None               # share of LEFT votes, 0..1 (None = not enough votes yet)

    @property
    def on(self):
        return self.state != OFF

    def leading(self):
        """(side, seconds steady) of the side whose clock is further along."""
        side = "LEFT" if self.run["LEFT"] >= self.run["RIGHT"] else "RIGHT"
        return side, self.run[side] * self.dt

    def press(self, t, source="key"):
        """The COMMAND switch: OFF -> ON, ON -> OFF. Returns the new state."""
        if self.state == OFF:
            self.state, self.source = ON, source
            self.reset_clock()
        else:
            self.state, self.cmd = OFF, "STOP"
        return self.state

    def switch_off(self):
        self.state, self.cmd = OFF, "STOP"

    def update(self, t, outs=()):
        """Feed new decoder outputs (pipeline Out tuples: .d) and the wall clock. Returns LEFT, RIGHT or STOP."""
        p = self.p
        if self.state == MOVE and t - self.t_move >= p["move_s"] - 1e-9:
            self.state, self.cmd = ON, "STOP"
            self.reset_clock()                          # the next turn needs a fresh 2 s
        if self.state == ON:
            for o in outs:
                self.votes.append(-1 if o.d < 0 else 1)  # d < 0 = LEFT (same sign rule as the pipeline)
                while len(self.votes) * self.dt > p["smooth_s"] + 1e-9:
                    self.votes.popleft()
                if len(self.votes) * self.dt < p["min_votes_s"] - 1e-9:
                    continue
                self.left_conf = sum(1 for v in self.votes if v < 0) / len(self.votes)
                for side, conf in (("LEFT", self.left_conf), ("RIGHT", 1.0 - self.left_conf)):
                    self.run[side] = self.run[side] + 1 if conf >= p["threshold"] - 1e-9 else 0
                side, steady = self.leading()
                if steady >= p["hold_s"] - 1e-9:
                    self.state, self.cmd, self.result, self.t_move = MOVE, side, side, t
                    self.history.append(dict(t=round(t, 3), source=self.source, result=side,
                                             left_conf=round(self.left_conf, 3)))
                    break
        if self.state != MOVE:
            self.cmd = "STOP"
        return self.cmd

    def status_text(self):
        """One short line for the screen / phone page."""
        if self.state == OFF:
            return "OFF - press COMMAND to switch on"
        if self.state == MOVE:
            return f"{self.result}  (steady {self.hold_s:.1f} s)"
        if self.left_conf is None:
            return "ON - think LEFT or RIGHT"
        side, steady = self.leading()
        return (f"ON  L {100 * self.left_conf:.0f}% / R {100 * (1 - self.left_conf):.0f}%  "
                f"{side} {steady:.1f}/{self.hold_s:.1f} s")
