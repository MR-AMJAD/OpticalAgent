# Contributing to OpticalAgent

Thank you for your interest. OpticalAgent is a public preview maintained by MR-AMJAD. Issues and pull requests are welcome.

## Set up

Install the packages in development mode, as described in [docs/INSTALL.md](docs/INSTALL.md). Then, from this repository:

```
python -m unittest discover -s tests
```

The browser tests of saving need Chrome or Edge and `python -m pip install playwright`; without them they are skipped.

The shared library has its own tests: `python -m unittest discover -s packages/opticalagent-core/tests`.

## What a change needs

* **A test.** A change to a calculation needs a test against an independent result: a closed-form case, a second
  implementation in the test, or a published value with its reference.
* **Synthetic or redistributable data only.** Do not add unpublished measurements, manufacturer data sheets, lens files,
  vendor drawings or any value you may not redistribute under the MIT licence.
* **No new runtime dependency** without discussion in an issue first. The core needs numpy only, and the three libraries never import each other.
* **Honest results.** Every number shown to a user must come from a calculation in this code, and its limits must be stated.
* Keep the existing style: plain Python, short functions, SI-like units in names (`_mm`, `_nm`), no network access.

## Pull requests

Describe what changed and why, how it was tested, and on which operating system and Python version. Keep a pull request to one
topic. Add a line to `CHANGELOG.md` under "Unreleased".

## Licence

By contributing you agree that your contribution is licensed under the MIT licence of this repository.
