"""Provenance status of every number that enters or leaves an analysis.

The distinction matters in engineering reports: a requirement is what the user asked for, an assumption is a value the
tool or the user chose without evidence, a catalog reference comes from a published datasheet, a calculated quantity is
produced by an engine, a measured quantity comes from an instrument, and a commercial verification is a result
reproduced by an external commercial application in a recorded session.
"""
from __future__ import annotations

from enum import Enum


class Status(str, Enum):
    REQUIREMENT = "requirement"
    ASSUMPTION = "assumption"
    CATALOG_REFERENCE = "catalog_reference"
    SYNTHETIC_REFERENCE = "synthetic_reference"
    CALCULATED = "calculated"
    MEASURED = "measured"
    COMMERCIAL_VERIFICATION = "commercial_verification"


VALID = {s.value for s in Status}

DESCRIPTIONS = {
    Status.REQUIREMENT.value: "stated by the user; never changed by the tool",
    Status.ASSUMPTION.value: "chosen without evidence; editable; listed first in reports",
    Status.CATALOG_REFERENCE.value: "taken from a public datasheet or catalogue",
    Status.SYNTHETIC_REFERENCE.value: "independently defined example value, not a real component",
    Status.CALCULATED.value: "computed by an engine of this package",
    Status.MEASURED.value: "obtained from a measurement record supplied by the user",
    Status.COMMERCIAL_VERIFICATION.value: "reproduced by an external commercial tool in a recorded, verified session",
}


def check_status(status: str) -> str:
    if status not in VALID:
        raise ValueError(f"unknown provenance status {status!r}; valid: {sorted(VALID)}")
    return status
