# Packages

Five distributions in four repositories. Arrows point from a package to what it needs.

```mermaid
graph TD
  OA[opticalagent 0.9] --> TPS[threephotonsim 0.9.1]
  OA --> WFL[wavefrontlab 0.9]
  OA --> OMD[optomechanicaldesigner 0.9]
  OA --> CORE[opticalagent-core 0.9]
  TPS --> CORE
  WFL --> CORE
  OMD --> CORE
  CORE --> NP[numpy]
  OMD -. extra cad .-> CQ[cadquery]
```

| distribution | import name | repository | contents |
|---|---|---|---|
| `opticalagent-core` | `opticalagent_core` | OpticalAgent, `packages/opticalagent-core` | units, provenance, digests, engine registry, run folders, reports, figures, Zernike polynomials, paraxial matrices, Gaussian beams |
| `threephotonsim` | `threephotonsim` | ThreePhotonSim | vectorial focusing, n-photon widths |
| `wavefrontlab` | `wavefrontlab` | WavefrontLab | synthetic aberrations, sensorless adaptive optics, modulator calibration |
| `optomechanicaldesigner` | `optomechanicaldesigner` | OptoMechanicalDesigner | lens cells and tubes, clearances, STEP export, tolerance analysis |
| `opticalagent` | `opticalagent` | OpticalAgent | design assistant, graphical application, beam expander, ray tracing, scanning microscope, component catalogue |

Rules, enforced by a test in every package:

* the core imports numpy and the standard library only;
* the three libraries import the core and never each other or the application;
* every algorithm exists once; the application imports it from the library that owns it.

## Build and install

See [INSTALL.md](INSTALL.md). In short, from a folder that holds the four repositories:

```
python -m pip install ./OpticalAgent/packages/opticalagent-core ./ThreePhotonSim ./WavefrontLab ./OptoMechanicalDesigner ./OpticalAgent
```

## Versions

* Semantic versioning, one version per distribution, stored in the package's `__init__.py` and `pyproject.toml`; a test
  compares the two.
* Before 1.0 a change that breaks callers raises the minor version. Dependents therefore accept one minor series of the
  core and of each library (`>=0.9,<0.10`). The minimum is higher when a correction is needed: `threephotonsim>=0.9.1,<0.10`.
* The five distributions of version 0.9.0 share one version number. After it, a package gets a new version only when it changes.
* Release order: core, then the three libraries in any order, then the application.
* A change of the core is tested against all four dependents before it is released.
* A run manifest records the package version and the core version.

## Compatibility

| | tested | declared, not tested |
|---|---|---|
| Python | 3.12, 3.13 | 3.10, 3.11 |
| numpy | 1.26 (Python 3.12), 2.5 | 1.24, 1.25 |
| operating system | Windows 11 | Linux, macOS |
| CadQuery (optional) | 2.8 with Python 3.12 | 2.4 to 2.7 |

| opticalagent | opticalagent-core | threephotonsim | wavefrontlab | optomechanicaldesigner |
|---|---|---|---|---|
| 0.9.0 | 0.9.x | 0.9.x | 0.9.x | 0.9.x |
| 0.9.1 | 0.9.x | 0.9.1 or newer 0.9.x | 0.9.x | 0.9.x |
