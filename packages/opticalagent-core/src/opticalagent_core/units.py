"""Units and quantities.

Internal conventions: lengths in millimetres, wavelengths in nanometres when named ``*_nm``, angles in radians unless a
name ends in ``_deg``.  Every conversion goes through explicit factor tables so that an unknown unit raises instead of
being guessed.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass

from .provenance import Status, check_status

LENGTH_TO_MM = {
    "nm": 1e-6, "um": 1e-3, "µm": 1e-3, "μm": 1e-3, "micron": 1e-3, "microns": 1e-3,
    "mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4, "inches": 25.4,
}
ANGLE_TO_RAD = {"rad": 1.0, "mrad": 1e-3, "urad": 1e-6, "deg": math.pi / 180.0, "°": math.pi / 180.0,
                "degree": math.pi / 180.0, "degrees": math.pi / 180.0}
FRACTION = {"": 1.0, "1": 1.0, "%": 0.01, "percent": 0.01}


class UnitError(ValueError):
    """Unknown or incompatible unit."""


def kind_of(unit: str) -> str:
    u = unit.strip()
    if u in LENGTH_TO_MM:
        return "length"
    if u in ANGLE_TO_RAD:
        return "angle"
    if u in FRACTION:
        return "fraction"
    raise UnitError(f"unknown unit {unit!r}")


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert ``value`` between two units of the same kind."""
    k1, k2 = kind_of(from_unit), kind_of(to_unit)
    if k1 != k2:
        raise UnitError(f"cannot convert {k1} ({from_unit}) to {k2} ({to_unit})")
    table = {"length": LENGTH_TO_MM, "angle": ANGLE_TO_RAD, "fraction": FRACTION}[k1]
    return float(value) * table[from_unit.strip()] / table[to_unit.strip()]


def to_mm(value: float, unit: str) -> float:
    return convert(value, unit, "mm")


def to_nm(value: float, unit: str) -> float:
    return convert(value, unit, "nm")


_QTY = re.compile(r"\s*([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)\s*([A-Za-zµμ°%]*)\s*")


def parse_quantity(text: str) -> tuple[float, str]:
    """Parse '3 mm', '-20 mm', '3e-3 m', '12.5 µm', '1.5 deg', '85 %' into (value, unit).

    The sign is kept (focal lengths may be negative).  The whole text must be one quantity; anything else, and any
    value that overflows or underflows, raises.
    """
    m = _QTY.fullmatch(text.replace("\u2212", "-"))
    if not m:
        raise UnitError(f"cannot parse quantity {text!r}")
    value, unit = float(m.group(1)), m.group(2)
    if not math.isfinite(value) or (value == 0 and re.search(r"[1-9]", re.split("[eE]", m.group(1))[0])):
        raise UnitError(f"quantity {text!r} is outside the representable range")
    if unit:
        kind_of(unit)
    return value, unit


@dataclass(frozen=True)
class Quantity:
    """A value with unit and provenance status (see ``opticalagent.core.provenance``)."""

    value: float
    unit: str
    status: str = Status.ASSUMPTION.value
    source: str = ""
    note: str = ""

    def __post_init__(self):
        if not math.isfinite(float(self.value)):
            raise ValueError("quantity value must be finite")
        if self.unit:
            kind_of(self.unit)
        check_status(self.status)

    def to(self, unit: str) -> float:
        return convert(self.value, self.unit, unit)

    def as_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Quantity":
        return Quantity(float(d["value"]), d.get("unit", ""), d.get("status", Status.ASSUMPTION.value),
                        d.get("source", ""), d.get("note", ""))
