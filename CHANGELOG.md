# Changelog

All notable changes are listed here. Versions follow [semantic versioning](https://semver.org); before 1.0 a change that breaks
callers raises the minor version.

## Unreleased

## 0.10.0 - Public Preview

Requires ThreePhotonSim 0.9.1 (`threephotonsim>=0.9.1,<0.10`), which corrects focal fields far from the focus. Update both repositories, see `docs/INSTALL.md`.

* Coupled optical and mechanical assemblies (`opticalagent.coupled`, `docs/COUPLED.md`): one configuration for lenses, beam, cells, spacers, retaining rings,
  stop and adjuster; positions from the mechanical contacts; named reference planes; checks for clearance, seating, interference, clipping and adjustment;
  section drawing and optional STEP file from the same result.
* Trade-off search for coupled assemblies (`opticalagent.optimize`, `docs/OPTIMIZE.md`): discrete choices and continuous values, proofs for impossible requests,
  deterministic search, front of compromises, recommendations with reasons, first-order robustness and simulated yield. Nine synthetic benchmark problems.
* Robust design and simulated manufacturing yield (`opticalagent.robust`, `docs/ROBUST.md`): as-built assemblies with stated distributions and shared causes,
  axial and lateral adjustment, selection by yield, verification with new samples, exact confidence bounds, sensitivity ranking and failure modes. Four synthetic studies.
* Coupled assemblies have a second transverse plane (`decenter_y_mm`, `tilt_y_mrad`, `offset_y_mm`, `angle_y_mrad`) and one cell that can be set sideways
  (`lateral_travel_mm`). Without these entries the results are unchanged.
* New application page *Coupled design and optimization* (`docs/APPLICATION.md`): engineering request, editable requirements and constraints, candidates, optical and mechanical
  evaluation, interactive Pareto comparison, robustness analysis, final choice and engineering report. New project template for a 4x expander and new option `--workers`.
* `optimize` and `run_study` can hand over all feasible designs (`detail`), and `robust.verify_design` simulates one given design. Results are unchanged.
* Practical alignment (`opticalagent.alignment`, `docs/ALIGNMENT.md`): resolution, backlash, repeatability, coupling, stops, noise and unknown instrument errors; a procedure that sees
  readings only; yield against accuracy, required accuracy with PASS, FAIL or INCONCLUSIVE from simultaneous confidence bounds, other meanings of the centration angle, shared causes and comparison of designs. Results of the other modules are unchanged.
* Corrected: after a failed save, opening, creating, importing or duplicating a project discarded the unsaved changes without a word, and the header said
  "Saved". Now the present project is saved first; if that fails, you choose between retry, keep editing and discard.
* Corrected: a project or request above 4,000,000 bytes was refused, but the connection was reset before the answer arrived, so the page said that the server does not answer. The refusal now
  arrives and names the limit; the changes stay in the page.
* Corrected: on Windows a project was not saved if another window read the list of projects at the same moment. A file that cannot be written is told with the reason.
* Windows is named as the supported platform. The licence is MIT everywhere; two dependency lists still said that it was not selected.
* Corrected: the header could say "Saved" while a newer change was still waiting to be saved. A reload within that moment lost the change.
* A failed save keeps its message, with the buttons *Retry* and *Discard changes*. The browser asks before a reload or before closing the page while a change
  is not saved.
* Reports and the export of the open project no longer use older inputs when the last changes cannot be saved.
* Corrected: the local server refused a request from another web page correctly, but closed the connection before it had read the request. On Windows the answer
  403 could then be lost, and a test failed at random. Nothing was accepted that should have been refused.
* Browser tests of saving for Chrome and Edge (`tests/test_browser_saving.py`); they are skipped without the optional package playwright.
* New application page *Practical alignment* (`docs/APPLICATION.md`): design on paper, manufacturing errors of single assemblies, alignment step by step with readings and hidden truth,
  yield, remaining error, required accuracy, and yield runs with other hardware.
* The page *Optical performance* shows the numerical error estimate of ThreePhotonSim 0.9.1.
* `coupled.evaluate` can leave out the pair comparison and the drawing data for repeated calculations; the default is unchanged.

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
