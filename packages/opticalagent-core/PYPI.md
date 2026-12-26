# opticalagent-core

Shared foundation of OpticalAgent, WavefrontLab, ThreePhotonSim and OptoMechanicalDesigner: units,
provenance status, canonical digests, engine registry, reproducible run folders, HTML reports, vector figures, Zernike
polynomials, paraxial matrices and Gaussian beams. It needs numpy only and imports none of the other packages.

Status: **0.9.0, public preview**. All examples use synthetic values; nothing here describes a real instrument or a measurement.

## Install

Python 3.10 or newer.

Install the release from PyPI in a virtual environment.

```bash
python -m pip install opticalagent-core
```

To install from source, run from the folder that holds the OpticalAgent repository:

```
python -m pip install ./OpticalAgent/packages/opticalagent-core
```

It needs numpy only and works without the other packages.

## Use

```
python -c "from opticalagent_core.units import convert; print(convert(1030, 'nm', 'mm'))"
```

## Test

With the package installed, from this folder:

```
python -m unittest discover -s tests
```

See `DEPENDENCIES.md` and `REFERENCES.md`.

## Licence

MIT. See [LICENSE](https://github.com/MR-AMJAD/OpticalAgent/blob/main/packages/opticalagent-core/LICENSE).
