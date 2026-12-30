# Installation

OpticalAgent is five Python distributions in four repositories. Install the full application with `python -m pip install OpticalAgent` and launch it with `opticalagent-gui`. To upgrade, run `python -m pip install --upgrade OpticalAgent`. Source installation is also available.

| distribution | repository and folder | needs |
|---|---|---|
| `opticalagent-core` | OpticalAgent, `packages/opticalagent-core` | numpy |
| `threephotonsim` | ThreePhotonSim | core, numpy |
| `wavefrontlab` | WavefrontLab | core, numpy |
| `optomechanicaldesigner` | OptoMechanicalDesigner | core, numpy; CadQuery for STEP export (optional) |
| `opticalagent` | OpticalAgent | all of the above |

Requirements: Python 3.10 or newer and pip 23 or newer. Python 3.12 in a new environment is recommended. Version 0.10.0 was tested with Python 3.10 to 3.13 on Windows 11; see
[PACKAGES.md](PACKAGES.md#compatibility) for what is and is not tested.

## 1. Put the repositories side by side

Clone or unpack the four repositories into one folder, with these exact names:

```
my_folder/
  OpticalAgent/
  ThreePhotonSim/
  WavefrontLab/
  OptoMechanicalDesigner/
```

A single library needs only its own repository and OpticalAgent (for the core).

## 2. Install into a new environment

From `my_folder`, on Windows (PowerShell):

```
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install ./OpticalAgent/packages/opticalagent-core ./ThreePhotonSim ./WavefrontLab ./OptoMechanicalDesigner ./OpticalAgent
```

On Linux or macOS (the application is supported on Windows; the automated tests also run on Ubuntu, macOS is not tested):

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install ./OpticalAgent/packages/opticalagent-core ./ThreePhotonSim ./WavefrontLab ./OptoMechanicalDesigner ./OpticalAgent
```

pip builds the five packages and installs them with numpy. Naming every folder in one command matters: pip then finds the
family packages locally instead of searching an index for them.

`python OpticalAgent/tools/install_local.py` checks the folders and runs the same command. Its options:

| option | effect |
|---|---|
| `--only wavefrontlab` | one library and the core (several names are allowed) |
| `--editable` | development install; changes to the sources take effect without reinstalling |
| `--cad` | also CadQuery, for STEP export and the CAD kernel check |
| `--wheelhouse DIR` | offline, see below |
| `--print` | show the pip command and stop |

## Upgrade from version 0.9.0

Update **OpticalAgent and ThreePhotonSim** in `my_folder`, then run the same installation command again in the same environment:

```
python OpticalAgent/tools/install_local.py
python -m pip check
```

OpticalAgent 0.10.0 requires ThreePhotonSim 0.9.1 or newer, because 0.9.0 can return false focal fields far from the focus. If the folder still
holds ThreePhotonSim 0.9.0, or if only OpticalAgent is installed over an old environment, pip stops with an error and changes nothing.
Only options that switch the check off, such as `--no-deps`, can leave the old version in place; `pip check` then reports it. Your projects are not touched.

## 3. Check the installation

```
python -m opticalagent engines
opticalagent-gui --open
```

The second command starts the application in your browser; it listens on this computer only. Stop it with Ctrl+C.

Run the tests against the installed packages, from each repository folder:

```
cd OpticalAgent
python -m unittest discover -s tests
python -m unittest discover -s packages/opticalagent-core/tests
```

and the same `python -m unittest discover -s tests` in ThreePhotonSim, WavefrontLab and OptoMechanicalDesigner. A few tests
are skipped without the optional CadQuery or scipy, and say so.

## One library alone

```
python -m pip install ./OpticalAgent/packages/opticalagent-core ./WavefrontLab
```

The same works for ThreePhotonSim and OptoMechanicalDesigner. The core alone: `python -m pip install ./OpticalAgent/packages/opticalagent-core`.

## STEP export (CadQuery)

```
python -m pip install ./OpticalAgent/packages/opticalagent-core "./OptoMechanicalDesigner[cad]"
```

or `install_local.py --cad`. CadQuery is large and is tested here with Python 3.12 only.

## Development install

```
python OpticalAgent/tools/install_local.py --editable
```

## Offline

On a computer with internet access and **the same operating system and Python version**, collect the dependencies:

```
python -m pip download --dest wheelhouse "numpy>=1.24" "setuptools>=77"
```

Copy `wheelhouse` and the four repositories to the offline computer, then:

```
python OpticalAgent/tools/install_local.py --wheelhouse wheelhouse
```

which runs `pip install --no-index --find-links wheelhouse` with the five folders. For `--cad`, also download
`"cadquery>=2.4"` into the wheelhouse.

## Uninstall

```
python -m pip uninstall opticalagent opticalagent-core threephotonsim wavefrontlab optomechanicaldesigner
```

or delete the environment folder `.venv`.

## Problems

* *No matching distribution found for opticalagent-core*: pip searched an index because a family folder was missing from the
  command. Name all needed folders in one command, or use `install_local.py`.
* *No matching distribution found for threephotonsim* or *conflicting dependencies* with `threephotonsim>=0.9.1`: the folder ThreePhotonSim is missing from the
  command or still holds version 0.9.0. Update that repository.
* *setuptools>=77 not found* while offline: the wheelhouse lacks setuptools.
* Behind a proxy, pip needs the usual `--proxy` option or `HTTPS_PROXY` for numpy and setuptools.
