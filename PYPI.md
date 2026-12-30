# OpticalAgent

**From a requirement in plain English to an optical design that is selected, diagnosed, corrected, verified and reported, on your own computer.**

Public Preview 0.10.0 · MIT licence · Python 3.10 or newer · simulation only, no measured data

![Six steps from a request to a report: requirement, component selection, diagnosis, correction, verification, report](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/workflow.png)

*Every number is calculated by the program. The parts are synthetic and cannot be bought; real catalogue data can be
[entered by you](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/TUTORIAL_BEAM_EXPANDER.md).*

* **Selects components** for a beam expander, ranks them with visible weights and explains every rejection
* **Finds the cause** when a design misses its requirements, and proposes a correction inside your bounds
* **Verifies** the selected design by a second method and recalculates each correction; requirements are never relaxed silently
* **Designs optics, mount and manufacturing yield together** for a two-lens expander, from one request to a report ([guide](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/APPLICATION.md))
* **Covers** beam expanders, relays, scanning microscopes, three-photon focusing, adaptive optics, lens mounts and tolerance yield

## Quick start

Install the release from PyPI in a new virtual environment. Python 3.12 is recommended; on Windows (PowerShell):

```
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install opticalagent
opticalagent-gui --open
```

To install from source instead, put the four repositories, listed at the end of this page, side by side in one folder and run there:

```
python OpticalAgent/tools/install_local.py
opticalagent-gui --open
```

The first command installs the five packages and downloads numpy. The second opens the application in your browser; it listens on this
computer only. The workflow of the figure in Python:

```python
from opticalagent.components import Catalog
from opticalagent.redesign import redesign
from opticalagent.selection import make_request, read_request, select

# 1. A sentence becomes checked requirements, and two catalogue lenses are selected for them.
asked = read_request("Design a 4x beam expander at 1064 nm with a 2 mm input beam "
                     "and a maximum length of 300 mm.")
pair = select(Catalog.load(), make_request(**asked["values"]))["accepted"][0]
f1, f2 = (lens["efl_mm"] for lens in pair["focal_lengths"])
print(f"selected   f1 = {f1:g} mm, f2 = {f2:g} mm, length {pair['length_mm']:.1f} mm,", pair["verification"]["verdict"])

# 2. The same lenses, built with two faults: 6 mm too much spacing and a small aperture at lens 2.
fixed = redesign({
    "kind": "expander",
    "design": {"wavelength_nm": 1064, "input_diameter_mm": 2, "f1_mm": f1, "f2_mm": f2,
               "spacing_mm": f1 + f2 + 6, "ca1_mm": 21.6, "ca2_mm": 11.4},
    "adjustable": {"spacing_mm": {"min": 100, "max": 250}, "ca2_mm": {"values": [11.4, 15, 21.6]}},
    "requirements": [{"id": "R1", "metric": "defocus_waves", "max": 0.25},
                     {"id": "R2", "metric": "clip_loss_max", "max": 0.001}],
})
for cause in fixed["diagnosis"]["findings"]["supported_root_causes"]:
    print("cause     ", cause["title"])

# 3. The correction is calculated again before it is offered.
best = fixed["recommended"]
new = best["design"]
print(f"corrected  spacing {new['spacing_mm']:g} mm, aperture {new['ca2_mm']:g} mm, verified", best["verification"]["ok"])
```

```text
selected   f1 = -48 mm, f2 = 192 mm, length 145.9 mm, verified
cause      Lens 2 is too small for the beam
cause      Lens spacing departs from the afocal spacing
corrected  spacing 144 mm, aperture 15 mm, verified True
```

## The application

Short recordings with the steps to repeat them: [docs/DEMONSTRATION.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/DEMONSTRATION.md).

![Component selection page with ranked synthetic lens pairs and the recommended pair](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/selection.png)

*Component selection: lens pairs ranked with reasons, adjustable weights and the check of each pair.*

![Diagnosis and redesign page with failed requirements, causes and proposed changes](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/redesign.png)

*Diagnosis and redesign of a scanning microscope: which requirement fails and why. The verified correction follows below on the page, and you
accept or reject it.*

| | |
|---|---|
| ![Design assistant with extracted requirements and assumptions](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/assistant.png) | ![Lens tube in three dimensions with clearances](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/mechanics.png) |
| Design assistant: requirements in your words, assumptions listed | Lens tube with beam and part clearances |
| ![Vectorial three-photon focus with maps and widths](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/focus.png) | ![Monte Carlo yield per tolerance class](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/tolerance.png) |
| Three-photon focus of a high-NA objective | Monte Carlo yield per tolerance class |

*Screenshots of the running application, version 0.9.0. All inputs are synthetic.*

![Practical alignment page: beam direction, simulated readings and hidden truth during one alignment](https://raw.githubusercontent.com/MR-AMJAD/OpticalAgent/main/docs/images/alignment_page.png)

*Practical alignment, new in version 0.10.0: one simulated assembly is aligned with noisy readings and imperfect screws. Invented hardware.
See [docs/APPLICATION.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/APPLICATION.md).*

## The engineering problem

Early optical design moves between a requirement in words, a spreadsheet, a ray tracer, a CAD model and a report. Units
get lost, assumptions are not written down, and nobody can repeat the calculation later. OpticalAgent keeps these steps
together:

* **Nothing is guessed silently.** Missing values become questions, malformed numbers are rejected whole, and defaults
  are shown as assumptions.
* **Nothing runs before you confirm.** The confirmation is tied to a digest of the exact specification on screen.
* **Every result is checked by a second route** and saved with the inputs, versions and hashes needed to repeat it.
* **Infeasible means infeasible.** Requirements are never relaxed to produce an answer.

The assistant works with fixed rules. It uses no language model and no network connection.

## Command line and details

Without the helper script, the installation is one pip command:

```
python -m pip install ./OpticalAgent/packages/opticalagent-core ./ThreePhotonSim ./WavefrontLab ./OptoMechanicalDesigner ./OpticalAgent
```

Development installs, offline installation, STEP export and single libraries: [docs/INSTALL.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/INSTALL.md).

Commands, from this folder:

```
python -m opticalagent engines
python -m opticalagent run beam_expander --set wavelength_nm=1030 input_diameter_mm=3 output_diameter_mm=12
python -m opticalagent.assistant design "Design a lens cell for a 25.4 mm reference lens."
python -m opticalagent.diagnosis examples/diagnosis/microscope_two_faults.json
python -m opticalagent.redesign examples/redesign/microscope_two_faults.json
python -m opticalagent.components list
python -m opticalagent.selection "4x beam expander at 1064 nm, 2 mm input beam, at most 300 mm long"
```

The `diagnosis` command explains why a design misses its requirements: which requirement fails, which cause is supported by
recalculation, and what could correct it. It covers beam expanders, relays, lens tubes, manufacturing yield and scanning
microscopes, and says so when it cannot identify a cause. See [docs/DIAGNOSIS.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/DIAGNOSIS.md).

The `redesign` command then searches for a correction inside the stated bounds, verifies it with a new calculation, and lists
alternatives with their trade-offs. It never relaxes a requirement by itself: a design that misses one is listed separately and
needs your acceptance. See [docs/REDESIGN.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/REDESIGN.md).

Contradictory requirements are recognised before any cause is named, and a contradiction alone never blames a part. Each result
lists the remaining margin of every requirement; `--ranking robust` recommends the design with the largest smallest margin.
Margins are nominal and say nothing about manufacturing unless the case contains tolerances. The same case written in another
order gives the same result and the same digest.

The `components` command lists, checks and imports optical components: lenses, lens pairs and mounting tubes, each value with its
status and source. Only synthetic components are included; manufacturer data stay on your computer. See
[docs/COMPONENTS.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/COMPONENTS.md).

The `selection` command chooses two of these lenses for a beam expander. It checks coating, magnification, length, clipping and tubes,
verifies each result with an independent calculation, ranks the pairs and explains the rejected ones. Missing data are named and never
count as a pass. The five ranking criteria are shown with their weights, which you can change. See [docs/SELECTION.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/SELECTION.md), the
[example report](https://github.com/MR-AMJAD/OpticalAgent/blob/main/examples/selection/beam_expander_4x_report.txt), and the
[beam expander tutorial](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/TUTORIAL_BEAM_EXPANDER.md), which works offline with synthetic parts and explains how to repeat it with real
catalogue parts that you enter yourself.

Diagnosis and redesign are also a page of the application, with diagrams before and after, trade-offs, acceptance, a report and replay. Six
synthetic examples are built in. The reports of the first three are in `examples/demonstration`:

* [beam expander correction](https://github.com/MR-AMJAD/OpticalAgent/blob/main/examples/demonstration/expander/report.html)
* [scanning microscope relay correction](https://github.com/MR-AMJAD/OpticalAgent/blob/main/examples/demonstration/microscope/report.html)
* [optical and mechanical compatibility](https://github.com/MR-AMJAD/OpticalAgent/blob/main/examples/demonstration/tube/report.html)

## The design assistant from Python

```python
from opticalagent.assistant import interpret

design = interpret("Design a 10x beam expander for a 532 nm laser with a 1 mm input beam.")
print(design.state)

design.confirm(design.spec.digest())
design.execute()
result = design.result
best = result["selected"]
print(result["status"], best["kind"], f"f1 = {best['f1_mm']:g} mm, f2 = {best['f2_mm']:g} mm")
print(f"output {best['output_diameter_mm']:.3f} mm, length {best['length_mm']:g} mm")
print(sum(c["pass"] for c in result["verification"]["checks"]), "independent checks passed")

print(interpret("Design a 10x beam expander for a 532 nm laser with a -1 mm input beam.").state)
```

```text
needs_confirmation
feasible galilean f1 = -20 mm, f2 = 200 mm
output 10.001 mm, length 180 mm
4 independent checks passed
infeasible_request
```

The last line shows a negative beam diameter being refused, not read as 1 mm. `design.save(folder)` writes the specification,
result and report; `python -m opticalagent.assistant replay folder` recalculates them and compares the digests. Five saved
designs are in `examples/design`.

## Mathematical foundations

*Gaussian beams.* The complex beam parameter $q$ passes through an optical system with ray matrix elements $A, B, C, D$ as

$$
q' = \frac{A q + B}{C q + D}, \qquad \frac{1}{q} = \frac{1}{R} - \frac{i \lambda}{\pi w^2} .
$$

An afocal pair needs $C = 0$, which gives the spacing $f_1 + f_2$ and the magnification $|f_2 / f_1|$. An aperture of radius $a$ clips
the fraction $e^{-2a^2/w^2}$ of a centred beam.

*Ray tracing.* Rays meet spherical surfaces exactly and refract by Snell's law in vector form. The first-order focal length from
the matrices is compared with a real ray close to the axis.

*Scanning microscope.* A scan lens $f_s$ and tube lens $f_t$ image the mirrors onto the objective pupil. The beam grows by
$M = f_t / f_s$, the scan angle shrinks by the same factor, and mirrors that are a distance $s$ apart move the beam in the pupil.

Focusing, wavefront correction, mechanics and yield are described in the READMEs of the three libraries.

## Validation evidence

| check | result |
|---|---|
| Beam expander against one composed ray matrix | agrees to rounding |
| Focal length of a thick lens, ray trace against the matrix value | passed (test `test_thick_lens_efl`) |
| 3 mm written in 33 ways, and 80 malformed or ambiguous numbers | all read as 3 mm; all rejected with the full expression quoted |
| Five saved designs recalculated | identical digests |
| Application driven in a real browser | 117 of 117 checks of the general pages, 45 of 45 of coupled design, 21 of 21 of practical alignment, version 0.10.0 |

These checks compare the code with theory and with a second calculation. No design was built, and no result was
verified with commercial software. What each model covers is listed in [docs/VALIDITY.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/VALIDITY.md).

## Known limitations

* First-order or ideal-objective models in most pages. The ray tracer has spherical surfaces and one wavelength: no
  dispersion, aspheres, coatings or free optimisation of surfaces.
* The assistant understands five kinds of task with a narrow vocabulary. Unknown wording becomes a question.
* Lens lists and the built-in component catalogue are synthetic, not a vendor catalogue. Yields depend on assumed tolerances.
* CAD models are envelopes, not manufacturing drawings.
* External design programs are only detected, never started.
* The application accepts requests up to 4,000,000 bytes. A larger project is not saved or imported: the application says so and names the limit, nothing is changed on the disk,
  and your changes stay in the page. Ordinary projects are far smaller.

## Status

Version 0.10.0 was tested on Windows 11 with Python 3.10 to 3.13, and in Chrome and Edge. Windows is the supported platform of the application. The automated tests of version 0.9.1 also
passed on Ubuntu and on Windows with Python 3.10 to 3.13 (GitHub Actions, 2026-12-26); the *Actions* tab shows newer versions. macOS and Firefox are not tested. The interface can still change before version 1.0.

## Tests

With the package installed, from this folder:

```
python -m unittest discover -s tests
```

The tests recalculate the stored results in `examples/results`, run the Python examples of this page and compare their
output with the text shown. The shared library in `packages/opticalagent-core` is a separate distribution with its own tests.

## Figures

The workflow figure is calculated, not drawn: `python docs/figures/readme_figures.py` makes it again with the installed package.
It needs matplotlib. `docs/figures/record_application.py` makes the recordings; see [docs/DEMONSTRATION.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/DEMONSTRATION.md).

## Documentation

[Application guide](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/APPLICATION.md) · [Demonstrations](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/DEMONSTRATION.md) · [Design assistant](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/ASSISTANT.md) · [Diagnosis](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/DIAGNOSIS.md) · [Redesign](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/REDESIGN.md) · [Components](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/COMPONENTS.md) · [Selection](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/SELECTION.md) · [Coupled assemblies](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/COUPLED.md) · [Trade-offs](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/OPTIMIZE.md) · [Robust design](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/ROBUST.md) · [Practical alignment](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/ALIGNMENT.md) · [Beam expander tutorial](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/TUTORIAL_BEAM_EXPANDER.md) · [Installation](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/INSTALL.md) · [Packages and versions](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/PACKAGES.md) ·
[Architecture](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/ARCHITECTURE.md) · [Extensions](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/EXTENSIONS.md) · [Dependencies](https://github.com/MR-AMJAD/OpticalAgent/blob/main/DEPENDENCIES.md)

## The four repositories

| repository | what it does |
|---|---|
| [OpticalAgent](https://github.com/MR-AMJAD/OpticalAgent) | the application: requirement, selection, diagnosis, correction, verification, report |
| [ThreePhotonSim](https://github.com/MR-AMJAD/ThreePhotonSim) | vectorial focusing and multiphoton excitation |
| [WavefrontLab](https://github.com/MR-AMJAD/WavefrontLab) | aberrations, sensorless adaptive optics, modulator calibration |
| [OptoMechanicalDesigner](https://github.com/MR-AMJAD/OptoMechanicalDesigner) | lens mounts, clearances, CAD export, tolerance yield |

## References

* H. Kogelnik and T. Li, Appl. Opt. 5, 1550 (1966). [doi:10.1364/AO.5.001550](https://doi.org/10.1364/AO.5.001550)
* G. H. Spencer and M. V. R. K. Murty, J. Opt. Soc. Am. 52, 672 (1962). [doi:10.1364/JOSA.52.000672](https://doi.org/10.1364/JOSA.52.000672)
* A. E. Siegman, *Lasers* (University Science Books, 1986). ISBN 978-0-935702-11-8

The full list is in [docs/REFERENCES.md](https://github.com/MR-AMJAD/OpticalAgent/blob/main/docs/REFERENCES.md).

## Licence

MIT. See [LICENSE](https://github.com/MR-AMJAD/OpticalAgent/blob/main/LICENSE).
