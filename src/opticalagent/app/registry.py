"""Engine registry of the application: public engines plus opt-in extensions.

The registry itself is ``opticalagent_core.registry``.  Extensions are enabled only by the environment variable
``OPTICALAGENT_EXTENSIONS`` (comma-separated module names) or by calling ``Registry.load_extensions``.
"""
from __future__ import annotations

import os

from opticalagent_core.registry import EngineSpec, Registry  # noqa: F401  (EngineSpec: import path for extensions)

from .. import __version__

ENV_VAR = "OPTICALAGENT_EXTENSIONS"


def default_registry(load_extensions: bool = True) -> Registry:
    from . import engines  # noqa: PLC0415
    reg = Registry("opticalagent", __version__)
    engines.register_public(reg)
    if load_extensions:
        reg.load_extensions([n.strip() for n in os.environ.get(ENV_VAR, "").split(",") if n.strip()])
    return reg
