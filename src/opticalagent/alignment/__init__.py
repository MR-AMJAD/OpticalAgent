"""Practical alignment of a robust design: simulated observations, imperfect adjusters, and the yield that a realizable procedure reaches."""
from .engine import run_alignment
from .study import SCHEMA, AlignmentError, studies, study, validate

__all__ = ["SCHEMA", "AlignmentError", "run_alignment", "studies", "study", "validate"]
