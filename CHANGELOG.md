# Changelog

All notable changes are listed here. Versions follow [semantic versioning](https://semver.org); before 1.0 a change that breaks
callers raises the minor version.

## Unreleased

## 0.9.0 - Public Preview

First public release candidate. Earlier development versions were not published.

* Local graphical application and command line: design assistant with confirmed requirements, Gaussian beam propagation,
  sequential ray tracing, scanning microscopes, vectorial focusing, adaptive optics, mechanics and tolerancing.
* Component catalogue with a status and source for every value, synthetic parts included, user-imported data kept local.
* Component selection for two-lens beam expanders with ranked, independently verified pairs and a bill of materials; five visible
  ranking criteria with weights that can be changed.
* Beam expander tutorial, offline with synthetic parts and with real parts entered by the user.
* Diagnosis of failed requirements, verified constrained redesign with alternatives, acceptance and replay.
* `opticalagent-core` 0.9.0, shared by all packages, in `packages/opticalagent-core`.
* Source installation of the whole family with one command (`tools/install_local.py`, `docs/INSTALL.md`).
* One synthetic reference microscope for all examples, with its rationale in `docs/VALIDITY.md`.
* Demonstration page with four recordings of the application (`docs/DEMONSTRATION.md`).
* MIT licence.
