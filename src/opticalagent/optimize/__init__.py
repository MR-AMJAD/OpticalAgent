"""Multi-objective optimization of coupled optical and mechanical assemblies: hard requirements, visible trade-offs, deterministic search."""
from .engine import assembly, optimize
from .metrics import METRICS
from .problem import SCHEMA, ProblemError, problem, problems, validate

__all__ = ["METRICS", "SCHEMA", "ProblemError", "assembly", "optimize", "problem", "problems", "validate"]
