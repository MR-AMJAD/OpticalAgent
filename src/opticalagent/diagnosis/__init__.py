"""Physics-based diagnosis: which requirements fail, which causes recalculation supports, what could correct them."""
from .canonical import canonical_case, semantic_digest
from .engine import SCHEMA, diagnose, validate_case, violation
from .limits import analytic_limits
from .margins import margin, margin_table
from .report import render_text
from .systems import KINDS, METRICS, PARAMETERS, evaluate

__all__ = ["KINDS", "METRICS", "PARAMETERS", "SCHEMA", "analytic_limits", "canonical_case", "diagnose",
           "evaluate", "margin", "margin_table", "render_text", "semantic_digest", "validate_case", "violation"]
