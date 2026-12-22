# Natural-language design assistant

`opticalagent.assistant` turns a plain-English engineering request into a confirmed, typed design specification,
runs validated tools of this package, verifies the result independently and writes a reproducible project folder.
It is deterministic by default and uses no language model and no network.

## Workflow

| step | what happens |
|---|---|
| 1. Requirement extraction | `extract.py` reads the request with a documented vocabulary (see below). |
| 2. Structured specification | Every value is a `SpecItem` with a canonical unit and a provenance status. |
| 3. Numbers and units | `numerics.py` reads numbers strictly (see below); nm, um/µm, mm, cm, m, inch, %, deg, mrad; every conversion is listed in the report. |
| 4. Missing inputs | Required fields not found become questions, with an offered default where one exists. |
| 5. Editable assumptions | Values the user did not state are assumptions; `edit_assumption()` changes them. |
| 6. Confirmation | `confirm(digest)` binds the confirmation to the SHA-256 digest of the specification shown; any later edit needs a new confirmation. Nothing is computed before confirmation. |
| 7. Engine selection | The task template names the registered public engines (`beam_expander`, `vector_focus`, `relay_search`, `lens_cell`, `scan_tolerance`). |
| 8. Budgeted optimisation | `budget` caps model evaluations. A search truncated by the budget is labelled *not exhaustive* and can never be reported as infeasible. A Monte Carlo request larger than the budget is refused, not shrunk. |
| 9. Independent verification | Each tool recomputes the selected design by a different route (see table). |
| 10. Constraint checks | One row per requirement or acceptance limit; the origin of each limit (requirement, assumption, engine default) is shown. |
| 11. Candidate comparison | Ranked top candidates with the ranking rule stated. |
| 12. Engineering report | Markdown and self-contained HTML grouped by provenance. |
| 13. Reproducible saving | `session.json`, `project.json`, `report.md`, `report.html`, `manifest.json` (hashes). `replay()` rebuilds the session from the request text and the recorded user actions and compares digests. |

## Numbers

Every numeric expression is either read completely or reported completely. A malformed expression never contributes
a part of itself.

| input | treatment |
|---|---|
| `3`, `-3`, `+3`, `.3`, `3e-3`, `3E+2`, `3 x 10^-3`, `3 × 10⁻³` | read, sign and exponent included |
| Unicode minus or dash directly before the number, `minus 3`, `negative 3` | read as a negative number |
| `µ` (micro sign), `μ` (Greek mu), `um`, `micron(s)`, `micrometre(s)` | micrometre |
| `3 µm input and 1.2 cm output` | each value converted from its own unit |
| `3e mm`, `3.0.5 mm`, `3,000 um`, `3,5 mm`, `1/2 inch`, `3+1 mm`, `3 mm²`, `3 mm 500 um`, `- 3 mm`, `3 Mm` | rejected: question quoting the whole expression |
| `3-5 mm`, `3 to 5 mm`, `3 mm or 5 mm`, `between 3 and 5 mm` | rejected as a range (`from 3 mm to 12 mm` is input to output for a beam expander) |
| `nan`, `inf`, `1e400 mm`, `1e-400 mm`, `1e308 m` | rejected: not finite, overflow or underflow |

A negative or zero value of a quantity that must be positive (wavelength, diameter, aperture, thickness, tolerance,
magnification, sample count) is kept as written and makes the request `infeasible_request`; it is never turned into its
absolute value. Signed quantities such as focal lengths stay signed in the engines and in
`opticalagent_core.units.parse_quantity`. If a magnification and both beam sizes are stated they must agree to 0.1 %, otherwise the
conflict is reported; if one size is missing it is derived from the magnification. The original spelling of each
expression is kept in the source column of the report. `provide()`, `edit_assumption()` and the command line use the
same rules.

## Provenance

| status | meaning |
|---|---|
| requirement | stated by the user; the tool never changes it |
| measured | a value the user labelled as measured |
| assumption | proposed default or user-edited assumption; listed separately; never a requirement |
| synthetic_reference / catalog_reference | library values (synthetic lens lists in this package; no vendor catalogue) |
| calculated | produced by an engine |
| commercial_verification | never produced here: the assistant does not launch commercial applications; every report says so |

## Tasks

| task | engines | independent verification |
|---|---|---|
| Gaussian beam expander | `beam_expander` | complex-q transform through the composed ABCD matrix; afocal C = 0; geometric vs Gaussian magnification; registered engine picks the same pair |
| Three-photon microscope | `vector_focus`, `relay_search` | closed-form pupil fill and walk; paraxial chief-ray trace of the 4f relay for the field; PSF quadrature convergence; 3P narrower than 1P; 1P width vs scalar reference |
| Scan relay optimisation | `relay_search` | closed-form fill and walk; paraxial chief-ray trace |
| Lens cell | `lens_cell` | Pappus volume vs raster integration; outer diameter closed form |
| Assembly yield | `scan_tolerance` | yield recomputed from stored per-sample metrics; engine recompute; second independent seed within 4.5 standard errors |

## Outcomes

`state` after reading: `refused`, `unsupported`, `needs_input`, `infeasible_request`, `needs_confirmation`,
`confirmed`, `completed`. Result `status`: `feasible`, `infeasible` (exhaustive search, closest candidates and reasons
reported), `requirements_not_met`, `no_feasible_within_budget`, `verification_failed`.

Requests that contain code, ask for shell commands or ask to launch a commercial application are refused before any
other processing. Unsupported physics (non-ideal beam quality, thermal effects, zoom, aspheres, fibre coupling) and
unknown optimisation methods are reported as unsupported.

## Model providers

`interpret(text, provider=...)` accepts any object with `name`, `external` and `propose(text)`. The package ships
only `DeterministicProvider` and `StaticProposalProvider` (a recorded JSON proposal). Providers with
`external = True` are refused unless `allow_external=True` is passed. A proposal may only name a task and typed
fields; a value labelled as a requirement that the deterministic extractor does not find in the text is downgraded to
an assumption.

## Command line

```
python -m opticalagent.assistant design "Design a lens cell for a 25.4 mm reference lens."
python -m opticalagent.assistant design "Design a lens cell for a 25.4 mm reference lens." --confirm <digest> --out run1
python -m opticalagent.assistant design "Design a beam expander with a 3 mm input beam and a 12 mm output beam." \
    --provide wavelength_nm=1030nm --assume tolerance_rel=0.01 --confirm yes --out run2
python -m opticalagent.assistant replay run1
python -m opticalagent.assistant examples example_designs
```

## Limits

* The vocabulary is narrow by design; unrecognised wording becomes a question rather than a guess.
* Digit grouping, decimal commas, fractions, ranges and value-with-tolerance expressions are rejected, not read.
* One task per request. All optical models are first order or ideal-objective models as stated in each report.
* Lens libraries are synthetic reference lists, not vendor catalogues; a real design needs catalogue confirmation.
* Water index 1.333 is used without dispersion.
* A focus without a central maximum (azimuthal polarization, or radial polarization at lower NA) has no width; such a
  request ends as `verification_failed` with this reason instead of a number.
