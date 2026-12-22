"""Canonical JSON and content digests used for reproducible runs."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


def _clean(obj):
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return str(obj)
        return obj
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "tolist"):
        return _clean(obj.tolist())
    if hasattr(obj, "item"):
        return obj.item()
    return obj


def canonical_json(obj) -> str:
    """Deterministic JSON: sorted keys, no whitespace variation, non-finite floats as strings."""
    return json.dumps(_clean(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def pretty_json(obj) -> str:
    return json.dumps(_clean(obj), sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def digest(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode()).hexdigest()


def file_sha256(path: Path) -> str:
    """SHA-256 of a file with CRLF normalised to LF for text files, so digests agree across platforms."""
    data = Path(path).read_bytes()
    if b"\0" not in data[:4096]:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()
