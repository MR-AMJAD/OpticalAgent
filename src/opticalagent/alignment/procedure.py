"""The alignment procedure.  It sees a ``Port`` and the data sheet of the design, never an assembly.

This module imports nothing from the simulation.  ``known`` holds nominal values only: how strongly the readings react to each adjuster in the
design on paper, the stated properties of the adjusters and instruments, and the limits of the acceptance test.
"""
from __future__ import annotations

import math


def align(port, known: dict, rule: dict) -> dict:
    """Null the curvature with the axial adjuster and the direction with the lateral one, in turns, then lock and test.

    rule: ``cycles`` largest number of rounds, ``one_sided`` approach every setting from the same side to take up the backlash, ``rework`` how
    often a failed test may be answered by a new alignment."""
    dial = {a: 0.0 for a in known["axes"]}
    out = {"accepted": False, "rounds": 0, "moves": 0, "rework": 0, "stop_felt": False}

    def go(axis: str, change: float) -> bool:
        k = known["axes"][axis]
        if abs(change) <= k["ignore_mm"]:
            return False
        goal = dial[axis] + change
        if rule["one_sided"] and change < 0 and k["backlash_mm"] > 0:
            _, stop = port.move(axis, goal - 1.5 * k["backlash_mm"])
            out["moves"] += 1
            out["stop_felt"] |= stop
        before = dial[axis]
        dial[axis], stop = port.move(axis, goal)
        out["moves"] += 1
        out["stop_felt"] |= stop
        return dial[axis] != before and not stop

    for attempt in range(rule["rework"] + 1):
        out["rework"] = attempt
        for _ in range(rule["cycles"]):
            out["rounds"] += 1
            changed = go("axial", -port.curvature() / known["axes"]["axial"]["per_mm"])
            if "x" in known["axes"]:
                px, py = port.pointing()
                changed |= go("x", -px / known["axes"]["x"]["per_mm"])
                changed |= go("y", -py / known["axes"]["y"]["per_mm"])
            if not changed:
                break
        port.lock()
        out["curvature_per_m"], out["pointing_mrad"] = port.curvature(), list(port.pointing())
        out["accepted"] = abs(out["curvature_per_m"]) <= known["curvature_limit_per_m"] and math.hypot(*out["pointing_mrad"]) <= known["pointing_limit_mrad"]
        if out["accepted"]:
            break
    return out
