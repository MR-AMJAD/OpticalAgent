"""Simulated alignment bench: an assembly with hidden errors, imperfect adjusters and imperfect instruments.

``Bench`` holds the truth.  A procedure never receives it; it receives a ``Port``, which can move an adjuster, read an instrument and lock the
adjusters, and which returns only what a person at a real bench would see: the setting of the dial, whether a stop was felt, and noisy readings.
``Replay`` answers from a recorded transcript without any assembly behind it.  A procedure that gives the same commands with a replay has used
nothing but its observations.

One adjuster.  The dial can be set in steps of ``resolution``; where the steps lie relative to the wanted place is random.  The part follows the
dial with play: it rests until the dial has taken up the ``backlash``.  Every real movement ends with a new random error ``repeatability``.  The three
movements (axial, x, y) are mixed by a matrix close to the unit matrix.  A stop ends the movement: axially at the ends of the travel, sideways at
the travel or where the cell touches the bore, whichever comes first.  Locking shifts every part once more.
"""
from __future__ import annotations

import math

import numpy as np

from ..coupled import optics as op
from ..coupled.layout import place

AXES = ("axial", "x", "y")


def observables(config: dict, layout: dict | None = None) -> tuple[float, float, float]:
    """True curvature of the output wavefront in 1/m and true direction of the output beam in mrad.  ``layout``: when the axial places are known."""
    end = op.Beam(config["source"], op.surfaces(config, layout or place(config, 1))).segments[-1]
    return 1e3 * op.g.curvature(end[2]), 1e3 * end[4], 1e3 * end[6]


class Bench:
    def __init__(self, config: dict, moved: tuple, lens: str | None, cell: str | None, adjuster: str, hw: dict, z: dict, rng):
        """``moved``: place of the lateral cell in the housing before the adjustment.  ``z``: standard normal numbers of this assembly."""
        self.c, self.hw, self.rng = config, hw, rng
        self.part = next(p for p in config["stack"] if p.get("id") == adjuster)
        self.lens = next((e for e in config["lenses"] if e["id"] == lens), None)
        self.holder = next((p for p in config["stack"] if p.get("id") == cell), None)
        self.axes = AXES if self.lens else AXES[:1]
        self.room = max(0.0, (config["housing"]["bore_diameter_mm"] - self.holder["outer_diameter_mm"]) / 2) if self.lens else 0.0
        self.limit = min(self.room, self.holder["lateral_travel_mm"]) if self.lens else 0.0
        self.base = (self.lens["decenter_mm"] - moved[0], self.lens["decenter_y_mm"] - moved[1]) if self.lens else (0.0, 0.0)
        size = math.hypot(*moved)
        k = min(1.0, self.limit / size) if size else 1.0                      # the screws take hold of the cell inside their travel
        self.start = np.array([self.part["length_mm"], moved[0] * k, moved[1] * k])
        self.pos = self.start.copy()
        kind = [hw["axial"], hw["lateral"], hw["lateral"]]
        self.kind = kind
        self.phase = np.array([h["resolution_mm"] * (u - 0.5) for h, u in zip(kind, z["phase"])])
        self.dial = np.zeros(3)
        self.play = np.array([h["backlash_mm"] * (u - 0.5) for h, u in zip(kind, z["play"])])
        self.play0, self.error = self.play.copy(), np.zeros(3)
        mix = hw["coupling"]
        self.mix = np.eye(3) + np.array([[0, mix["lateral_to_axial"], mix["lateral_to_axial"]], [mix["axial_to_lateral"], 0, mix["lateral_cross"]],
                                         [mix["axial_to_lateral"], mix["lateral_cross"], 0]]) * z["mix"]
        o = hw["observation"]
        self.bias = np.array([o["curvature_bias_per_m"], o["pointing_reference_mrad"], o["pointing_reference_mrad"]]) * z["bias"]
        self.gain = 1 + np.array([o["curvature_scale"], o["pointing_scale"], o["pointing_scale"]]) * z["gain"]
        self.log, self.stops = [], 0
        self.gap = self.room - math.hypot(*self.pos[1:])
        self.reach = [self.pos[0], self.pos[0]]
        self.layout: tuple = (None, None)
        self._place(self.pos)

    # truth ----------------------------------------------------------------------------------------------------------------------------------
    def _place(self, want) -> bool:
        lo, hi = self.part["travel_mm"]
        z = min(max(want[0], lo), hi)
        side, stop = np.array(want[1:]), bool(z != want[0])
        size = math.hypot(*side)
        if self.lens and size > self.limit:
            side, stop = side * (self.limit / size), True
        self.pos = np.array([z, *side])
        self.part["length_mm"] = float(z)
        self.reach = [min(self.reach[0], float(z)), max(self.reach[1], float(z))]
        if self.lens:
            self.lens["decenter_mm"], self.lens["decenter_y_mm"] = float(self.base[0] + side[0]), float(self.base[1] + side[1])
            self.gap = min(self.gap, self.room - math.hypot(*side))
        self.stops += stop
        return stop

    def _move(self, axis: str, setting: float) -> tuple[float, bool]:
        i = AXES.index(axis)
        if axis not in self.axes:
            raise ValueError(f"no adjuster {axis}")
        h, f = self.kind[i], self.phase[i]
        step, half = h["resolution_mm"], h["backlash_mm"] / 2
        self.dial[i] = f + step * round((setting - f) / step) if step else setting
        new = min(max(self.play[i], self.dial[i] - half), self.dial[i] + half)
        if new == self.play[i]:
            return float(self.dial[i]), False                              # the play was not taken up, or the dial did not turn
        self.play[i], self.error[i] = new, self.rng.normal() * h["repeatability_mm"]
        return float(self.dial[i]), self._place(self.start + self.mix @ (self.play - self.play0 + self.error))

    def truth(self) -> tuple[float, float, float]:
        if self.layout[0] != self.part["length_mm"]:                           # a sideways movement changes no axial place
            self.layout = self.part["length_mm"], place(self.c, 1)
        return observables(self.c, self.layout[1])

    def _read(self, first: int, last: int) -> tuple[float, ...]:
        o, true = self.hw["observation"], np.array(self.truth())
        s = np.array([o["curvature_noise_per_m"], o["pointing_noise_mrad"], o["pointing_noise_mrad"]]) / math.sqrt(o["readings_averaged"])
        return tuple(float(v) for v in (self.gain * true + self.bias)[first:last] + s[first:last] * self.rng.normal(size=last - first))

    def _lock(self) -> None:
        shift = np.array([h["lock_shift_mm"] for h in self.kind]) * self.rng.normal(size=3)
        self.error = self.error + (shift if self.lens else shift * [1, 0, 0])
        self._place(self.start + self.mix @ (self.play - self.play0 + self.error))

    def port(self) -> "Port":
        return Port(self._answer)

    def _answer(self, call: tuple):
        name, *a = call
        r = self._move(*a) if name == "move" else self._read(0, 1)[0] if name == "curvature" else self._read(1, 3) if name == "pointing" else self._lock()
        self.log.append({"call": list(call), "answer": list(r) if isinstance(r, tuple) else r, "hidden_position_mm": [float(v) for v in self.pos]})
        return r


class Port:
    """Everything a procedure may do.  Every call and every answer goes through one function, so a transcript of it is complete."""
    __slots__ = ("_ask",)

    def __init__(self, ask):
        self._ask = ask

    def move(self, axis: str, setting: float) -> tuple[float, bool]:
        """Turns one dial.  Returns the setting that the dial has now and whether a stop was felt."""
        return self._ask(("move", axis, float(setting)))

    def curvature(self) -> float:
        """Mean of the readings of the wavefront curvature of the output beam, 1/m."""
        return self._ask(("curvature",))

    def pointing(self) -> tuple[float, float]:
        """Mean of the readings of the output direction relative to the reference axis, mrad."""
        return self._ask(("pointing",))

    def lock(self) -> None:
        self._ask(("lock",))


class Replay:
    """Answers from a transcript.  Any call that differs from the recorded one is an error."""

    def __init__(self, log: list[dict]):
        self.log, self.at = [(tuple(r["call"]), r["answer"]) for r in log], 0

    def port(self) -> Port:
        return Port(self._answer)

    def _answer(self, call: tuple):
        want, answer = self.log[self.at]
        if call != want:
            raise AssertionError(f"call {self.at}: {call} instead of {want}")
        self.at += 1
        return tuple(answer) if isinstance(answer, list) else answer
