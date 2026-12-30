"""Robust design: simulated manufacturing yield of coupled assemblies, selection by yield, and verification with separate random numbers."""
from .engine import METHODS, run_study, verify_design
from .study import SCHEMA, StudyError, studies, study, validate

__all__ = ["METHODS", "SCHEMA", "StudyError", "run_study", "studies", "study", "validate", "verify_design"]
