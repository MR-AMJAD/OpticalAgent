# Graphical application

`opticalagent.gui` is a local application in the web browser. It uses the same engines as the command line, needs no
internet connection and sends nothing to other computers.

```
python -m opticalagent.gui --open
```

| option | meaning |
|---|---|
| `--port N` | port on this computer (default 8770) |
| `--workspace DIR` | folder for projects, reports and saved designs (default `opticalagent_workspace` in the current folder) |
| `--records FILE` | your own recorded external-tool verifications (see `adapters/capability.py`) |
| `--catalog FILE` | additional component catalogue (`docs/COMPONENTS.md`); can be repeated. Without it only synthetic components are loaded |
| `--open` | open the default browser |

The version of the running program is shown at the top of every page, in the page title and on the home page, which also lists
the library versions. If the port is in use, the program stops with a message; it never shares a port with another copy.

Any current Chrome, Edge or Firefox works. The 3-D view needs WebGL; without it the section drawing and the clearance
table show the same geometry.

## Pages

| page | what it calculates |
|---|---|
| Home and projects | create, open, duplicate, import and export projects; external tool states; engine list |
| Design assistant | plain-language request, extracted requirements, questions for missing values, editable assumptions, confirmation, calculation, saved design with replay (`docs/ASSISTANT.md`) |
| Diagnosis and redesign | failed requirements, physical cause, verified corrections with diagrams before and after, trade-offs, acceptance, report, replay |
| Component selection | two catalogue lenses for a beam expander: ranked candidates, layout, beam along the axis, clipping, tubes, trade-offs, missing data, bill of materials |
| Optical system editor | editable spherical surfaces, marginal, chief and fan rays, Gaussian envelope, spots, ray errors, first-order data |
| Beam propagation | Gaussian envelope through thin lenses, clipping, spacing sensitivity, search of a lens pair for a target diameter |
| Optical performance | vectorial focus in XY, XZ and YZ; 1P, 2P and 3P; linear or logarithmic; polarization, pupil fill, eight Zernike terms |
| Microscope designer | scan relay layout, field, pupil fill, pupil walk, transmission, relay search with trade-off plot, comparison of up to six designs |
| Adaptive optics | modal parabolic correction and SPSA at an equal measurement budget; calibration of a synthetic phase modulator |
| Mechanical CAD | lens cells, rings, spacers and tube in 3-D with section cut, exploded view and part visibility; clearances to the beam and between parts; optional CAD-kernel check and STEP file |
| Tolerance analysis | Monte Carlo yield per tolerance class with 95 % interval, distributions, failure modes, sensitivity ranking, effect of adjustment |
| Reports | HTML and PDF with inputs and their origin, plots, checks, model limits and digests |

An *Extensions* page appears only when you enabled an extension (`docs/EXTENSIONS.md`).

## Inputs, units and origin

* Every input shows its unit. A compatible unit may be typed and is converted visibly: `1.03 um` in a wavelength field
  becomes `1030` nm. The whole text must be a number with an optional unit; anything else is refused and the last valid
  value stays in use.
* The round mark beside an input states its origin: synthetic reference, assumption, requirement, catalogue value or
  measured. An edited example value becomes an assumption. Only you can mark a value as measured.
* Values in tables (surfaces, lenses, tolerance classes) have no individual origin mark.
* All results are simulations. The header says so and counts the inputs marked as measured.

## Projects and reports

A project file holds the inputs, origins, notes and compared designs, not the results; results are recalculated.
A SHA-256 digest detects edits outside the application. Reports reuse a finished tolerance run only when its inputs equal
the saved project; everything else is recalculated when the report is made. Identical inputs give identical digests on
the same platform.

## Saving

Every change is saved automatically about half a second after the last edit. The header says *Saving...* until the project file is
written, and *Saved* only after that. If saving fails:

* The header shows the reason. The changes stay on the screen; *Retry* saves again, and so does the next edit.
* *Discard changes* goes back to the last saved state after a confirmation.
* Opening, creating, importing or duplicating a project first saves the present one. If that fails, you choose between *Retry*,
  *Keep editing* and *Discard changes*. Nothing is discarded without your choice.
* The browser asks before a reload or before the page is closed while a change is not saved.
* Reports and the export of the open project stop with a message instead of using older inputs.

Do not edit one project in two browser windows at the same time: the last window that saves replaces the changes of the other.

## Diagnosis and redesign

1. Choose one of six synthetic examples, or take the present design from *Microscope designer* or *Beam propagation*.
2. Edit the original design, what may change and within which values (`5 to 900`, or a list of available parts such as
   `20, 25, 30`), and the requirements. A *must* is never relaxed; a *wish* only ranks the solutions.
3. *Diagnose and redesign* calculates the result of [DIAGNOSIS.md](DIAGNOSIS.md) and [REDESIGN.md](REDESIGN.md), unchanged.
4. Inspect each proposal and accept one, or none. The accepted design is stored beside the original, which is not changed.
   A design that misses a requirement can be accepted only after you confirm which one.
5. *Create engineering report* writes HTML, PDF, the original and accepted designs, and `result.json`. *Replay* calculates that
   file again and compares every design.

* Mechanical parts exist only for the lens tube, and a yield only for the expander with tolerances. For the other systems the
  page says so instead of showing a number.
* If requirements conflict, a cause is named only if the requirements outside the conflict show it on their own. The page says so.
  Correcting such a cause does not remove the conflict.
* A design taken from another page gets the search bounds of the example of the same kind and general requirements. Check both.
* The order of parameters, requirements and listed values in a case does not influence the result.
* The page always uses the ranking *fewest changes*. The robustness ranking is available in Python and on the command line.
* Results stored by version 0.5 are reported as different when they are replayed, because the method has changed.
* The case and the accepted design are part of the project file. Versions before 0.5 ignore them and drop them when they save.

## Component selection

1. Write a request, or press one of the five examples. Unclear or missing values become questions; nothing is guessed.
2. Check the design requirements on the left, change them if needed, and press *Select components*.
3. Choose a candidate to see its parts, layout, beam diameter, clipping, tubes, trade-offs against rank 1 and missing specifications.
4. If one property matters more to you, open *Ranking weights* and change them, or choose another *Rank by*. Equal weights are the default.
   The weights order the pairs; they never admit one that misses a requirement.
5. Export the bill of materials (CSV), the report (text) or the complete result (JSON).

* The calculation is that of [SELECTION.md](SELECTION.md), unchanged. The same sentence gives the same digest on the command line.
* The installed components are **synthetic**: invented for demonstrations, labelled in every table and in the exported files, and not for
  sale. They work without a network connection.
* Real components come only from a catalogue file that you load with `--catalog`. They are labelled *Verified manufacturer data* or
  *User-entered*, show the manufacturer's page and the date it was read, and are never compared with synthetic ones. A link opens only when
  you click it.
* "Partly checked" means that a lens has no usable surface data, so the independent calculation relies on its stated focal length.
  "Not known" is never counted as met.
* The project file keeps the request, not the result. Versions before 0.9 ignore the request and drop it when they save.
* The page makes no statement about aberration correction, diffraction-limited performance or suitability for short pulses.

## External tools

| state | meaning |
|---|---|
| Not installed | no installation or registration was found |
| Registered (not verified) | an automation interface is registered; nothing was started or checked |
| Available after verified launch | you recorded a successful start |
| Verified for a specific analysis | a recorded session reproduced a named analysis within tolerance |
| Blocked | disabled by configuration |
| Unavailable | cannot be used on this operating system |

The application never starts an external program.

## Independent checks

| page | second route |
|---|---|
| Component selection | two rays through the lens surfaces against focal lengths and beam parameter |
| Optical system editor | paraxial focal length against a real ray close to the axis |
| Beam propagation | step-by-step beam parameter against one composed matrix |
| Optical performance | field quadrature against doubled node counts |
| Microscope designer | pupil walk against a matrix ray; transmission against a finer quadrature |
| Adaptive optics | residual of the sampled pupil map against the coefficients |
| Mechanical CAD | volumes and distances against CadQuery solids, on request |
| Tolerance analysis | yields recomputed from the stored samples |

## Interface protection

The server listens on 127.0.0.1 only. It refuses requests with a foreign `Host` or `Origin`, accepts JSON only, limits the
request size, serves files only from its own static folder and the workspace, and sends a content security policy that
blocks external content.

## Limits

* One user at a time. There is no login; anyone who can use this computer account can use the application.
* The optical system editor has no dispersion model, aspheres, coatings or optimisation.
* 3-D solids are coaxial. Threads are plain cylinders. The files are not manufacturing drawings.
* A run with many Monte Carlo samples takes minutes; it shows progress and can be cancelled.
