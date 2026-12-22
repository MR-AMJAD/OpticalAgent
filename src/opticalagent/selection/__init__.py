"""Physics-constrained selection of two catalogue lenses for a beam expander, with explanations and an independent check."""
from .engine import bill_of_materials, select
from .evaluate import evaluate_pair
from .report import bom_csv, to_text
from .request import CRITERIA, EQUAL_WEIGHTS, OBJECTIVES, RequestError, make_request, read_request
from .verify import verify_pair

__all__ = ["CRITERIA", "EQUAL_WEIGHTS", "OBJECTIVES", "RequestError", "bill_of_materials", "bom_csv", "evaluate_pair", "make_request", "read_request", "select", "to_text",
           "verify_pair"]
