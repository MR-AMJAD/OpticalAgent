"""Command line: ``python -m opticalagent <command>`` (engines, tools, run, examples, verify).

The commands are those of ``opticalagent_core.cli``; this module supplies the application's registry, tools and
reference inputs.
"""
from __future__ import annotations

from pathlib import Path

from opticalagent_core import runs
from opticalagent_core.cli import run_cli

from ..adapters.capability import all_tools
from .registry import default_registry

REFERENCE_DIR = Path(__file__).resolve().parents[1] / "reference"


def regenerate_examples(out_dir: Path, reg=None) -> list[Path]:
    """Public engines only, whatever extensions are enabled."""
    return runs.regenerate_examples(reg or default_registry(load_extensions=False), REFERENCE_DIR, out_dir,
                                    "OpticalAgent public examples", "python -m opticalagent examples")


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv, "opticalagent", default_registry, regenerate_examples, tools=all_tools)
