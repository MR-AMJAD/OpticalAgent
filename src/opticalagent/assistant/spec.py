"""Task templates and the structured design specification.

A task template lists every typed field a task can use: canonical unit, plausible range, whether the user must supply
it, and the editable default the assistant proposes when the user did not.  A ``DesignSpec`` holds the values with
their provenance status (``opticalagent.core.provenance``) together with the open questions, ambiguities,
unsupported parts and pre-run infeasibilities found while reading the request.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from opticalagent_core.digest import digest
from opticalagent_core.provenance import Status, check_status

from ..microscope.scanning import DEMO_MAX_WALK_PCT, DEMO_MIN_TRANSMISSION

REQ, ASM, CAT, SYN, MEAS = (Status.REQUIREMENT.value, Status.ASSUMPTION.value, Status.CATALOG_REFERENCE.value,
                            Status.SYNTHETIC_REFERENCE.value, Status.MEASURED.value)
USER_STATUSES = (REQ, MEAS, ASM)


def _finite(value) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:       # an integer too large for a float
        return False


@dataclass(frozen=True)
class Field:
    name: str
    unit: str                 # canonical unit of the stored value ("" for dimensionless)
    kind: str                 # number | fraction | choice | choices | integer
    title: str
    required: bool = False    # must come from the user (or an explicit acceptance of the offered default)
    default: object = None    # offered/assumed value; None = no constraint
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()
    question: str = ""
    default_status: str = ASM
    note: str = ""

    def check(self, value) -> str | None:
        """Return a problem string or None."""
        if self.kind in ("number", "fraction", "integer"):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value):
                return f"{self.title} must be a finite number"
            if self.lo is not None and self.lo >= 0 and (value < 0 or value == 0 < self.lo):
                need = "greater than zero" if self.lo > 0 else "zero or positive"
                return f"{self.title} = {value:g} {self.unit}".rstrip() + f" is physically invalid: it must be {need}"
            if self.kind == "integer" and int(value) != value:
                return f"{self.title} must be an integer"
            if self.lo is not None and value < self.lo or self.hi is not None and value > self.hi:
                return f"{self.title} = {value:g} {self.unit} is outside the supported range [{self.lo:g}, {self.hi:g}]"
        elif self.kind == "choice":
            if value not in self.choices:
                return f"{self.title} must be one of {list(self.choices)}"
        elif self.kind == "choices":
            if not isinstance(value, (list, tuple)) or not value or any(v not in self.choices for v in value):
                return f"{self.title} must be a non-empty subset of {list(self.choices)}"
        return None


@dataclass(frozen=True)
class Task:
    name: str
    title: str
    engines: tuple[str, ...]
    method: str
    fields: tuple[Field, ...]

    def field(self, name: str) -> Field:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(f"task {self.name} has no field {name!r}; fields: {[f.name for f in self.fields]}")


F = Field
WATER_N = 1.333
IMMERSION_N = {"water": WATER_N, "oil": 1.518, "glycerol": 1.473, "silicone": 1.406, "air": 1.0}
DENSITY = {"aluminium": 2.70, "steel": 7.90, "brass": 8.50, "titanium": 4.43}
SIZE_CONVENTIONS = ("1/e2 diameter", "1/e2 radius")

TASKS: dict[str, Task] = {t.name: t for t in (
    Task("beam_expander", "Gaussian beam expander", ("beam_expander",),
         "exhaustive two-lens search over the synthetic lens library, q-parameter propagation", (
             F("wavelength_nm", "nm", "number", "wavelength", True, None, 150, 20000,
               question="What is the laser wavelength?"),
             F("input_diameter_mm", "mm", "number", "input beam 1/e2 diameter", True, None, 0.01, 500,
               question="What is the input beam 1/e2 diameter?"),
             F("output_diameter_mm", "mm", "number", "output beam 1/e2 diameter", True, None, 0.01, 2000,
               question="What output beam 1/e2 diameter is required?"),
             F("magnification", "", "number", "beam magnification (output/input diameter)", False, None, 1e-3, 1000,
               note="a diameter ratio, always positive; image inversion follows from the expander type"),
             F("size_convention", "", "choice", "convention of beam sizes stated without 'radius'/'diameter'",
               False, "1/e2 diameter", choices=SIZE_CONVENTIONS),
             F("tolerance_rel", "", "fraction", "allowed relative error of the output diameter", False, 0.02,
               1e-4, 0.5),
             F("max_length_mm", "mm", "number", "maximum lens separation", False, None, 1, 10000),
             F("kinds", "", "choices", "expander types", False, ("keplerian", "galilean"),
               choices=("keplerian", "galilean")),
         )),
    Task("three_photon_microscope", "Three-photon laser-scanning microscope", ("vector_focus", "relay_search"),
         "vectorial focus (1P/2P/3P widths) plus exhaustive scan/tube relay search with constraints", (
             F("wavelength_nm", "nm", "number", "excitation wavelength", True, None, 400, 5000,
               question="What is the excitation wavelength?"),
             F("objective_NA", "", "number", "objective numerical aperture", True, None, 0.05, 1.7,
               question="What numerical aperture does the objective have?"),
             F("immersion", "", "choice", "immersion medium", True, None, choices=tuple(IMMERSION_N),
               question="Which immersion medium (water, oil, glycerol, silicone or air)?"),
             F("min_fov_um", "um", "number", "minimum full scan field", False, None, 1, 20000),
             F("objective_magnification", "", "number", "objective magnification", False, 25.0, 1, 200,
               note="synthetic water objective"),
             F("tube_reference_mm", "mm", "number", "objective tube-lens reference focal length", False, 210.0,
               100, 300),
             F("beam_diameter_galvo_mm", "mm", "number", "1/e2 beam diameter at the scanner", False, 5.0, 0.5, 30),
             F("scan_half_angle_deg", "deg", "number", "optical scan half-angle per axis", False, 4.0, 0.1, 20),
             F("galvo_separation_mm", "mm", "number", "separation of the two scan mirrors", False, 8.0, 0, 100),
             F("fill_min", "", "number", "minimum pupil fill (beam/back-aperture diameter)", False, 0.8, 0.1, 3),
             F("fill_max", "", "number", "maximum pupil fill", False, 1.2, 0.1, 3),
             F("min_transmission", "", "fraction", "minimum worst-corner transmission", False, None, 0, 1),
             F("polarization", "", "choice", "input polarization", False, "x",
               choices=("x", "y", "circular", "radial", "azimuthal")),
         )),
    Task("relay_optimization", "Microscope scan relay optimisation", ("relay_search",),
         "exhaustive scan/tube pair search over the synthetic relay lens list, Pareto ranking", (
             F("min_transmission", "", "fraction", "minimum worst-corner transmission", True, None, 0, 1,
               question="What minimum transmission is required?"),
             F("max_walk_pct", "%", "number", "maximum pupil walk (percent of back aperture)", True, None, 0, 100,
               question="What maximum pupil walk (percent of the back aperture) is allowed?"),
             F("min_fov_um", "um", "number", "minimum full scan field", False, None, 1, 20000),
             F("objective_NA", "", "number", "objective numerical aperture", False, 0.95, 0.05, 1.7),
             F("objective_magnification", "", "number", "objective magnification", False, 25.0, 1, 200),
             F("tube_reference_mm", "mm", "number", "objective tube-lens reference focal length", False, 210.0,
               100, 300),
             F("beam_diameter_galvo_mm", "mm", "number", "1/e2 beam diameter at the scanner", False, 5.0, 0.5, 30),
             F("scan_half_angle_deg", "deg", "number", "optical scan half-angle per axis", False, 2.5, 0.1, 20),
             F("galvo_separation_mm", "mm", "number", "separation of the two scan mirrors", False, 8.0, 0, 100),
             F("fill_min", "", "number", "minimum pupil fill (beam/back-aperture diameter)", False, 0.8, 0.1, 3),
             F("fill_max", "", "number", "maximum pupil fill", False, 1.2, 0.1, 3),
         )),
    Task("lens_cell", "Lens cell", ("lens_cell",),
         "parametric solid of revolution with analytic and independent raster volume", (
             F("lens_diameter_mm", "mm", "number", "lens diameter", True, None, 1, 500,
               question="What is the lens diameter?"),
             F("lens_edge_thickness_mm", "mm", "number", "lens edge thickness", False, 4.0, 0.2, 100),
             F("wall_mm", "mm", "number", "cell wall thickness", False, 2.5, 0.1, 50),
             F("seat_lip_mm", "mm", "number", "radial width of the lens seat", False, 1.0, 0.1, 20),
             F("radial_clearance_mm", "mm", "number", "radial clearance lens-to-bore", False, 0.05, 0, 2),
             F("material", "", "choice", "cell material", False, "aluminium", choices=tuple(DENSITY)),
             F("min_clear_aperture_mm", "mm", "number", "minimum clear aperture", False, None, 0.1, 500),
             F("max_outer_diameter_mm", "mm", "number", "maximum outer diameter", False, None, 1, 1000),
         )),
    Task("assembly_yield", "Monte Carlo assembly yield of a scanning microscope", ("scan_tolerance",),
         "Monte Carlo sampling of manufacturing tolerances on the reference scan microscope", (
             F("focal_tolerance_rel", "", "fraction", "focal-length tolerance (3 sigma, relative)", True, 0.01,
               0, 0.2, question="What focal-length tolerance applies to the scan and tube lenses (e.g. +/-1 %)?"),
             F("beam_tolerance_mm", "mm", "number", "beam-diameter tolerance (3 sigma)", True, 0.2, 0, 5,
               question="What tolerance applies to the beam diameter at the scanner (e.g. +/-0.2 mm)?"),
             F("separation_tolerance_mm", "mm", "number", "scan-mirror separation tolerance (3 sigma)", True, 0.5,
               0, 20, question="What tolerance applies to the scan-mirror separation (e.g. +/-0.5 mm)?"),
             F("min_transmission", "", "fraction", "acceptance: minimum transmission", False, DEMO_MIN_TRANSMISSION, 0, 1),
             F("max_walk_pct", "%", "number", "acceptance: maximum pupil walk", False, DEMO_MAX_WALK_PCT, 0, 100),
             F("min_fov_um", "um", "number", "acceptance: minimum full scan field", False, 200.0, 1, 20000),
             F("samples", "", "integer", "Monte Carlo samples", False, 2000, 100, 1000000),
             F("seed", "", "integer", "random seed", False, 7, 0, 2 ** 31),
             F("min_yield", "", "fraction", "required assembly yield", False, None, 0, 1),
         )),
)}


@dataclass
class SpecItem:
    name: str
    value: object
    unit: str
    status: str
    source: str = ""
    note: str = ""

    def __post_init__(self):
        check_status(self.status)
        if isinstance(self.value, tuple):
            self.value = list(self.value)


@dataclass
class DesignSpec:
    task: str | None
    text: str
    items: dict = field(default_factory=dict)          # name -> SpecItem
    missing: list = field(default_factory=list)        # {"field", "question", "offered_default", "unit"}
    ambiguities: list = field(default_factory=list)    # str
    unsupported: list = field(default_factory=list)    # str
    refused: list = field(default_factory=list)        # str
    infeasible: list = field(default_factory=list)     # str, detectable before any optimisation
    conversions: list = field(default_factory=list)    # str, unit conversions and interpretations
    convention_dependent: dict = field(default_factory=dict)  # field -> stated value in mm (size convention unknown)
    task_candidates: list = field(default_factory=list)

    @property
    def template(self) -> Task:
        return TASKS[self.task]

    def values(self) -> dict:
        return {k: v.value for k, v in self.items.items()}

    def by_status(self, *statuses: str) -> list[SpecItem]:
        return [v for v in self.items.values() if v.status in statuses]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["items"] = {k: asdict(v) for k, v in sorted(self.items.items())}
        return d

    def digest(self) -> str:
        return digest(self.to_dict())

    @staticmethod
    def from_dict(d: dict) -> "DesignSpec":
        s = DesignSpec(d["task"], d["text"])
        for k, v in d.items():
            if k == "items":
                s.items = {n: SpecItem(**i) for n, i in v.items()}
            elif k not in ("task", "text"):
                setattr(s, k, v)
        return s
