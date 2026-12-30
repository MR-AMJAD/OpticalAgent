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
| `--workers N` | processes for the simulated assemblies of *Coupled design and optimization*; the results do not depend on it |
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
| Coupled design and optimization | from one request to a chosen beam expander: requirements and constraints, candidates, optical and mechanical evaluation, Pareto comparison, simulated yield, final choice, engineering report |
| Practical alignment | one synthetic expander from the design on paper to the aligned assembly: manufacturing errors, alignment step by step, yield, remaining error, required accuracy, other hardware |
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

A project file holds the inputs, origins, notes and compared designs, not the results; results are recalculated (the coupled design keeps finished results beside the projects).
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

## Coupled design and optimization

1. Write a request, or press the first example: *Design a 4x beam expander for a 1064 nm Gaussian beam with a 2 mm input diameter, maximum mechanical
   length of 200 mm, and a predicted assembly yield target of 95%.* The project template *Coupled 4x beam expander, 1064 nm* holds the same request.
2. Check the optical requirements, the mechanical constraints and the manufacturing target on the left. Grey values are first values of the page and were not
   stated by you; the list *Assumptions* names them. Layouts, mounting options, assumed tolerances and preference weights can be changed too.
3. *Generate candidates* calculates all combinations of layout, mount, lenses and orientation. The table *Configurations* says how many are feasible and why the others
   are ruled out.
4. Click a point of the Pareto plot, or a row, to see that design: optical layout with traced rays, beam envelope, three-dimensional assembly, cross-section, distances
   between parts and the margin to every limit. The drawing (SVG) and, with CadQuery, the assembly (STEP) can be downloaded.
5. *Run the robustness analysis* simulates assemblies with manufacturing errors. It compares the best nominal design, a simple engineering choice and the most
   robust designs, estimates the yield of all candidates, and adds the yield to the Pareto comparison. Any other candidate can be verified on its own.
6. Compare before and after, choose the final design with a reason, and create the engineering report (HTML, PDF, inputs, results, drawing, STEP).

* The calculations are those of [COUPLED.md](COUPLED.md), [OPTIMIZE.md](OPTIMIZE.md) and [ROBUST.md](ROBUST.md), unchanged. The report folder holds `robust_study.json`, which
  `python -m opticalagent.robust run robust_study.json` calculates again.
* All mounts and lenses of this page are **invented demonstration parts**, and the mounting tolerances are **assumed**. A yield is a prediction of the model, not of a
  production. "Yield shown" needs a lower confidence bound at or above the target; otherwise the page says "not reached" or "not decided".
* If a catalogue with real components is loaded, the page searches its lenses for the same request and says what is missing. It never puts a real part into an
  invented mount. Without such a catalogue it says that this was not checked.
* The estimated yield of a candidate uses few samples and only orders the candidates. A verified yield uses new samples.
* The project file keeps the request and the choice. Finished results are kept in the folder `results` of the workspace and are used again only while the complete input, the
  package version and the content of the file are unchanged. A choice is dropped when the request changes.
* The page designs two-lens expanders with a collimated input beam, spherical surfaces and one wavelength. It has no thermal or stress model. The alignment
  procedure is on the next page.

## Practical alignment

![One simulated assembly during its alignment: direction of the beam, readings and hidden truth](images/alignment_page.png)

1. *The design on paper* meets every requirement.
2. *Manufacturing variation*: choose one of 10,000 simulated assemblies. The page shows its errors and its state with nothing adjusted, with the axial adjuster only, after the
   practical alignment, and with the ideal compensation.
3. *Alignment*: play the procedure or go through it step by step. Orange is the hidden truth, blue are the readings that the procedure receives.
4. *Yield*, 5. *what remains* and 6. *required accuracy* show the stored run of [ALIGNMENT.md](ALIGNMENT.md) with 10,000 assemblies per condition.
   Every condition and every level is marked PASS, FAIL or INCONCLUSIVE.
7. *Other hardware*: change the errors of screws and instruments, or take a complete grade, and simulate the yield with 250 to 2,000 assemblies.

* The page explains one fixed study. It uses **invented** screws, instruments, mounts and lenses and **assumed** mounting tolerances, and it is not part of a project file or report.
* The ideal compensation knows the true errors. It is an upper bound and not a prediction.
* Your own run uses other random numbers than the stored one, and fewer. INCONCLUSIVE means that the bounds include
  the required 95 %, so more assemblies are needed. It does not mean that the hardware fails.
* Assembly *n* is the same on the page and in the stored run; a test compares them.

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
| Coupled design and optimization | beam ratio from ray matrices against an exactly traced ray close to the axis; volumes and distances against CadQuery solids, on request and in every report |
| Practical alignment | single assemblies against the stored run; remaining error against a formula |
| Component selection | two rays through the lens surfaces against focal lengths and beam parameter |
| Optical system editor | paraxial focal length against a real ray close to the axis |
| Beam propagation | step-by-step beam parameter against one composed matrix |
| Optical performance | field quadrature against doubled node counts; error estimate of ThreePhotonSim |
| Microscope designer | pupil walk against a matrix ray; transmission against a finer quadrature |
| Adaptive optics | residual of the sampled pupil map against the coefficients |
| Mechanical CAD | volumes and distances against CadQuery solids, on request |
| Tolerance analysis | yields recomputed from the stored samples |

## Interface protection

The server listens on 127.0.0.1 only. It refuses requests with a foreign `Host` or `Origin`, accepts JSON only, limits the
request size, serves files only from its own static folder and the workspace, and sends a content security policy that
blocks external content.

The application accepts requests up to 4,000,000 bytes. A larger project is not saved or imported: the application says so and names the limit, nothing is changed on the disk,
and your changes stay in the page. Ordinary projects are far smaller.

## Limits

* One user at a time. There is no login; anyone who can use this computer account can use the application.
* The optical system editor has no dispersion model, aspheres, coatings or optimisation.
* 3-D solids are coaxial. Threads are plain cylinders. The files are not manufacturing drawings.
* A run with many Monte Carlo samples takes minutes; it shows progress and can be cancelled.
