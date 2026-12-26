# Changelog

All notable changes are listed here. Versions follow [semantic versioning](https://semver.org); before 1.0 a change that breaks
callers raises the minor version.

## Unreleased

## 0.9.1 - Public Preview

Maintenance release: saving of projects in the application, and a corrected minimum version of ThreePhotonSim. The calculations of this package and the format of
project files are unchanged.

* Corrected: after a failed save, opening, creating, importing or duplicating a project discarded the unsaved changes without a word, and the header said
  "Saved". Now the present project is saved first; if that fails, you choose between retry, keep editing and discard.
* Corrected: the header could say "Saved" while a newer change was still waiting to be saved. A reload within that moment lost the change.
* A failed save keeps its message, with the buttons *Retry* and *Discard changes*. The browser asks before a reload or before closing the page while a change
  is not saved.
* Reports and the export of the open project no longer use older inputs when the last changes cannot be saved.
* Requires `threephotonsim>=0.9.1,<0.10` (before: `>=0.9`). With ThreePhotonSim 0.9.0 the page *Optical performance* and the engine `vector_focus` can show false fields
  far from the focus, or for strong aberrations. Maps with the automatic ranges and moderate aberrations do not change. Update both repositories, see `docs/INSTALL.md`.
* Corrected: the local server refused a request from another web page correctly, but closed the connection before it had read the request. On Windows the answer
  403 could then be lost, and a test failed at random. Nothing was accepted that should have been refused.
* Browser tests of saving for Chrome and Edge (`tests/test_browser_saving.py`); they are skipped without the optional package playwright.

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
