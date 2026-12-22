"""Engine registry with opt-in extensions.

Every engine is a typed function ``run(inputs: dict) -> dict`` with a declared input specification.  This module knows
no engine: each package builds its own ``Registry`` and registers what it provides.

Extensions are separate modules named explicitly in ``Registry.load_extensions``.  An extension exposes
``register(registry)`` and may add engines.  Its engines are labelled with their origin in every listing and run record.
Installed entry points are NOT loaded automatically, so a fresh install behaves identically on every machine.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
from dataclasses import asdict, dataclass, field
from typing import Callable


@dataclass
class EngineSpec:
    name: str
    title: str
    run: Callable[[dict], dict]
    inputs: dict                        # name -> {"unit": str, "required": bool, "default": ...}
    outputs: tuple[str, ...] = ()
    validity: tuple[str, ...] = ()
    python_deps: tuple[str, ...] = ()
    cost: str = "ms"
    origin: str = "public-core"
    references: tuple[str, ...] = ()

    def describe(self) -> dict:
        d = asdict(self)
        d.pop("run")
        return d


@dataclass
class Registry:
    package: str = ""                   # distribution that owns this registry, written to run manifests
    version: str = ""
    engines: dict = field(default_factory=dict)
    extensions_loaded: list = field(default_factory=list)
    extension_errors: list = field(default_factory=list)

    def register(self, spec: EngineSpec, replace: bool = False) -> None:
        if spec.name in self.engines and not replace:
            raise ValueError(f"engine {spec.name!r} already registered")
        self.engines[spec.name] = spec

    def get(self, name: str) -> EngineSpec:
        if name not in self.engines:
            raise KeyError(f"unknown engine {name!r}; available: {sorted(self.engines)}")
        return self.engines[name]

    def status(self, name: str) -> dict:
        s = self.get(name)
        missing = [m for m in s.python_deps if importlib.util.find_spec(m) is None]
        return {"name": name, "title": s.title, "origin": s.origin, "cost": s.cost,
                "status": "available" if not missing else "unavailable", "missing_python": missing,
                "source_sha256": source_digest(s.run)}

    def list(self) -> list[dict]:
        return [self.status(n) for n in sorted(self.engines)]

    def load_extensions(self, extensions: list[str]) -> list[str]:
        for n in extensions:
            if n in self.extensions_loaded:
                continue
            try:
                mod = importlib.import_module(n)
                before = set(self.engines)
                mod.register(self)
                for e in set(self.engines) - before:
                    self.engines[e].origin = f"extension:{n}"
                self.extensions_loaded.append(n)
            except Exception as exc:          # reported, never fatal for the public core
                self.extension_errors.append({"extension": n, "error": f"{type(exc).__name__}: {exc}"})
        return self.extensions_loaded


def source_digest(fn: Callable) -> str:
    try:
        src = inspect.getsource(inspect.getmodule(fn))
    except (OSError, TypeError):
        src = getattr(fn, "__qualname__", repr(fn))
    return hashlib.sha256(src.replace("\r\n", "\n").encode()).hexdigest()


def validate_inputs(spec: EngineSpec, inputs: dict) -> tuple[dict, list[str], list[str]]:
    """Fill defaults, report missing required inputs and unknown keys.  Returns (resolved, missing, unknown)."""
    resolved, missing = {}, []
    for k, meta in spec.inputs.items():
        if k in inputs:
            resolved[k] = inputs[k]
        elif meta.get("required"):
            missing.append(k)
        elif "default" in meta:
            resolved[k] = meta["default"]
    unknown = sorted(set(inputs) - set(spec.inputs))
    return resolved, missing, unknown


def required(unit: str) -> dict:
    return {"unit": unit, "required": True}


def optional(unit: str, default) -> dict:
    return {"unit": unit, "required": False, "default": default}
