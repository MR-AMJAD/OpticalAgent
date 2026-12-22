"""Reproducible runs: validated inputs -> engine -> run folder with inputs, outputs and a hash manifest."""
from __future__ import annotations

import json
import math
import platform
import sys
import time
from pathlib import Path

from . import __version__
from .digest import digest, file_sha256, pretty_json
from .registry import Registry, validate_inputs
from .report import render

RUN_SCHEMA = "opticalagent.run/1"


class InputError(ValueError):
    pass


# physical input quantities that cannot be negative; signed quantities (focal lengths, coefficients) are not listed
POSITIVE = {"wavelength_nm", "input_diameter_mm", "output_diameter_mm", "lens_diameter_mm", "max_length_mm",
            "tolerance_rel", "min_fov_um", "pupil_fill", "NA", "n_medium", "gamma", "order", "budget", "samples"}
NOT_NEGATIVE = {"min_transmission", "max_walk_pct", "noise", "aberration_rms_rad"}


def check_physical(inputs: dict) -> list[str]:
    """Problems of numeric inputs that no engine may accept: non-finite numbers and impossible signs."""
    probs = []
    for k, v in inputs.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if isinstance(v, float) and not math.isfinite(v):
            probs.append(f"{k} must be finite")
        elif k in POSITIVE and v <= 0:
            probs.append(f"{k} = {v:g} must be greater than zero")
        elif k in NOT_NEGATIVE and v < 0:
            probs.append(f"{k} = {v:g} must not be negative")
    return probs


def execute(reg: Registry, engine: str, inputs: dict) -> dict:
    spec = reg.get(engine)
    resolved, missing, unknown = validate_inputs(spec, inputs)
    if missing or unknown:
        raise InputError(f"engine {engine}: missing {missing}, unknown {unknown}")
    probs = check_physical(resolved)
    if probs:
        raise InputError(f"engine {engine}: " + "; ".join(probs))
    t0 = time.perf_counter()
    out = spec.run(resolved)
    return {"engine": engine, "origin": spec.origin, "inputs": resolved, "outputs": out,
            "elapsed_s": time.perf_counter() - t0}


def run_to_folder(reg: Registry, engine: str, inputs: dict, root: Path, label: str | None = None) -> Path:
    res = execute(reg, engine, inputs)
    key = digest({"engine": engine, "inputs": res["inputs"]})[:12]
    folder = Path(root) / f"{label or engine}_{key}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "inputs.json").write_text(pretty_json({"engine": engine, "inputs": res["inputs"]}), encoding="utf-8",
                                        newline="\n")
    (folder / "outputs.json").write_text(pretty_json(res["outputs"]), encoding="utf-8", newline="\n")
    status = reg.status(engine)
    manifest = {"schema": RUN_SCHEMA, "engine": engine, "origin": res["origin"], "package": reg.package,
                "package_version": reg.version, "core_version": __version__,
                "engine_source_sha256": status["source_sha256"], "python": sys.version.split()[0],
                "platform": platform.system(), "inputs_digest": digest(res["inputs"]),
                "outputs_digest": digest(res["outputs"]),
                "files": {p.name: file_sha256(p) for p in sorted(folder.glob("*.json")) if p.name != "manifest.json"}}
    (folder / "manifest.json").write_text(pretty_json(manifest), encoding="utf-8", newline="\n")
    return folder


def verify_folder(reg: Registry, folder: Path, rerun: bool = True) -> dict:
    folder = Path(folder)
    man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    files_ok = all(file_sha256(folder / n) == h for n, h in man["files"].items())
    out = {"files_ok": files_ok}
    if rerun:
        inp = json.loads((folder / "inputs.json").read_text(encoding="utf-8"))
        res = execute(reg, inp["engine"], inp["inputs"])
        out["rerun_outputs_identical"] = digest(res["outputs"]) == man["outputs_digest"]
    out["ok"] = all(out.values())
    return out


def regenerate_examples(reg: Registry, reference: Path, out_dir: Path, title: str, command: str) -> list[Path]:
    """Run every reference input file (engine, description, inputs) into its own run folder and write REPORT.html."""
    out_dir = Path(out_dir)
    written, sections, index = [], [], []
    for f in sorted(Path(reference).glob("*.json")):
        cfg = json.loads(f.read_text(encoding="utf-8"))
        folder = run_to_folder(reg, cfg["engine"], cfg["inputs"], out_dir, label=f.stem)
        written.append(folder)
        out = json.loads((folder / "outputs.json").read_text(encoding="utf-8"))
        brief = {k: v for k, v in out.items() if not isinstance(v, list)}
        sections.append((f"{f.stem}: {cfg.get('description', '')}", brief))
        index.append({"example": f.stem, "engine": cfg["engine"], "run_folder": folder.name})
    validity = sorted({v for i in index for v in reg.get(i["engine"]).validity})
    html_text = render(title, sections,
                       assumptions=["All component values are synthetic reference parameters defined for these "
                                    "examples; none describes a real instrument."],
                       validity=validity, reproducibility={"runs": index, "command": command,
                                                           "package_version": reg.version})
    (out_dir / "REPORT.html").write_text(html_text, encoding="utf-8", newline="\n")
    return written
