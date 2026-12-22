"""External tool capability states (detection only; nothing is launched).

States, from weakest to strongest evidence:

* ``not_installed``  - no installation or registration found;
* ``registered``     - an automation interface is registered with the operating system (for example a COM class).
                       Registration alone is NOT a verification and never enables an analysis;
* ``available_after_verified_launch`` - a user-run, recorded launch of the application succeeded on this machine;
* ``verified_for_analysis`` - a recorded session reproduced a named reference analysis within tolerance;
* ``blocked``        - present but deliberately disabled by policy or configuration;
* ``unavailable``    - cannot be used on this platform (for example a Windows-only interface on Linux).

Verification records are JSON files written by the user's own controlled sessions and passed in explicitly; this
module never infers verification from registration and never starts an application.
"""
from __future__ import annotations

import json
import platform
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path


class Capability(str, Enum):
    NOT_INSTALLED = "not_installed"
    REGISTERED = "registered"
    AVAILABLE_AFTER_VERIFIED_LAUNCH = "available_after_verified_launch"
    VERIFIED_FOR_ANALYSIS = "verified_for_analysis"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"


LABELS = {
    Capability.NOT_INSTALLED: "Not installed",
    Capability.REGISTERED: "Registered (not verified)",
    Capability.AVAILABLE_AFTER_VERIFIED_LAUNCH: "Available after verified launch",
    Capability.VERIFIED_FOR_ANALYSIS: "Verified for a specific analysis",
    Capability.BLOCKED: "Blocked",
    Capability.UNAVAILABLE: "Unavailable on this platform",
}


@dataclass
class ToolStatus:
    tool: str
    state: str
    label: str
    detail: str
    verified_analyses: list = field(default_factory=list)
    policy: str = "never launched automatically"

    def as_dict(self) -> dict:
        return asdict(self)


def com_registered(progid: str) -> bool | None:
    """True/False on Windows (read-only registry lookup); None on other platforms."""
    if platform.system() != "Windows":
        return None
    try:
        import winreg
    except ImportError:
        return None
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid))
        return True
    except OSError:
        return False


def load_records(path: Path | None) -> list[dict]:
    if path is None or not Path(path).is_file():
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data.get("records", []))


def resolve(tool: str, progids: tuple[str, ...], records: list[dict] | None = None, blocked: bool = False) -> ToolStatus:
    """Combine detection and explicit verification records into one capability state."""
    if blocked:
        s = Capability.BLOCKED
        return ToolStatus(tool, s.value, LABELS[s], "disabled by configuration")
    reg = [com_registered(p) for p in progids]
    if all(r is None for r in reg):
        s = Capability.UNAVAILABLE
        return ToolStatus(tool, s.value, LABELS[s], "automation interface needs Windows")
    if not any(reg):
        s = Capability.NOT_INSTALLED
        return ToolStatus(tool, s.value, LABELS[s], "no automation interface registered")
    mine = [r for r in (records or []) if r.get("tool") == tool]
    analyses = sorted({r["analysis"] for r in mine if r.get("kind") == "analysis" and r.get("passed") is True})
    launched = any(r.get("kind") == "launch" and r.get("passed") is True for r in mine)
    if analyses:
        s = Capability.VERIFIED_FOR_ANALYSIS
        return ToolStatus(tool, s.value, LABELS[s], "verification records supplied by the user", analyses)
    if launched:
        s = Capability.AVAILABLE_AFTER_VERIFIED_LAUNCH
        return ToolStatus(tool, s.value, LABELS[s], "recorded launch; no analysis verified yet")
    s = Capability.REGISTERED
    return ToolStatus(tool, s.value, LABELS[s], "automation interface registered; not launched, not verified")


def all_tools(tools: dict, records_path: Path | None = None) -> list[dict]:
    """States of the tools a package declares: ``tools`` maps a key to (display name, automation interface names)."""
    recs = load_records(records_path)
    return [resolve(name, progids, recs).as_dict() for name, progids in tools.values()]
