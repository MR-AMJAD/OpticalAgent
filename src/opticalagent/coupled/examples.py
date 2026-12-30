"""Synthetic example configurations that are part of the package."""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def examples() -> list[str]:
    return sorted(p.stem for p in DATA.glob("*.json"))


def example(name: str) -> dict:
    if name not in examples():
        raise KeyError(f"no example {name!r}; available: {', '.join(examples())}")
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
