"""External tools known to the application (detection only; the states are defined in opticalagent_core.capability)."""
from __future__ import annotations

from pathlib import Path

from opticalagent_core import capability
from opticalagent_core.capability import LABELS  # noqa: F401  (used by the application)
from optomechanicaldesigner.solidworks import PROGIDS, TOOL

TOOLS = {
    "codev": ("CODE V", ("CodeV.Application", "CODEV.Command")),
    "solidworks": (TOOL, PROGIDS),
}


def all_tools(records_path: Path | None = None) -> list[dict]:
    return capability.all_tools(TOOLS, records_path)
