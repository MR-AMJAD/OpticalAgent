"""Coupled optical and mechanical description of a lens assembly: one configuration, one coordinate system, one set of checks."""
from .engine import adjusted, evaluate, toleranced
from .examples import example, examples
from .schema import SCHEMA, ConfigError, json_schema, resolve, validate, with_values

__all__ = ["SCHEMA", "ConfigError", "adjusted", "evaluate", "example", "examples", "json_schema", "resolve", "toleranced", "validate",
           "with_values"]
