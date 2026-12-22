"""CODE V adapter contract (optional; requires the user's own licensed installation).

This public module only builds a typed, reviewable command plan for a sequential lens and a list of reference
quantities to compare; it never starts the application.  Execution belongs to a controlled session that the user
starts explicitly on a licensed machine, and only a recorded, passing comparison may upgrade the capability state to
``verified_for_analysis`` (see ``opticalagent.adapters.capability``).
No vendor files, libraries, glass catalogues or documentation are distributed with this package.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..optics.raytrace import Surface

TOOL = "CODE V"
ALLOWED = ("LEN NEW", "WL", "EPD", "S", "SO", "SI", "THI", "RDY", "GLA", "STO", "GO")


@dataclass(frozen=True)
class Command:
    verb: str
    args: tuple

    def text(self) -> str:
        if self.verb not in ALLOWED:
            raise ValueError(f"command {self.verb!r} not in the adapter allow-list")
        return " ".join([self.verb] + [str(a) for a in self.args])


def model_glass(n: float) -> str:
    """Fictitious model glass written as an index only (no catalogue reference)."""
    return f"{n:.6f}"


def plan_lens(surfaces: list[Surface], wavelength_nm: float, epd_mm: float) -> list[Command]:
    cmds = [Command("LEN NEW", ()), Command("WL", (f"{wavelength_nm:.3f}",)), Command("EPD", (f"{epd_mm:.6f}",)),
            Command("SO", ("0", "1e10"))]
    for i, s in enumerate(surfaces):
        rdy = "0" if math.isinf(s.radius_mm) else f"{s.radius_mm:.9g}"
        cmds.append(Command("S", (rdy, f"{s.thickness_mm:.9g}", model_glass(s.n_after) if s.n_after != 1.0 else "")))
        if i == 0:
            cmds.append(Command("STO", ()))
    cmds.append(Command("GO", ()))
    return cmds


def script(cmds: list[Command]) -> str:
    return "\n".join(c.text() for c in cmds) + "\n"
