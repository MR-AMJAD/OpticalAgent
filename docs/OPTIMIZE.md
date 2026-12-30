# Trade-offs between optical and mechanical design

`opticalagent.optimize` varies lenses, spacings and mechanical parts of a [coupled assembly](COUPLED.md) together, keeps only designs that meet every
requirement, and shows which of them are the best compromises. The search is deterministic. Simulation only; all examples, tolerances and parts are invented.

![Section of the most robust Galilean design: two lens cells, a stock spacer and an adjuster](images/optimize_galilean_robust.svg)

```
python -m opticalagent.optimize problems
python -m opticalagent.optimize run galilean_expander
python -m opticalagent.optimize run my_problem.json --out my_result
python -m opticalagent.optimize show gaussian_focus
```

`--out` writes the problem, the result, a drawing of every recommended design and the plot of the front to a new folder. The exit code is 0 for solved, 1 for
proven infeasible, 2 for incomplete or unresolved and 3 for a problem that cannot be used.

```python
from opticalagent.optimize import assembly, optimize, problem

result = optimize(problem("galilean_expander"))
print(result["status"], result["combinations"]["outcomes"])
for r in result["recommendations"]:
    print(r["title"], r["design"], r["reasons"])
```

`assembly(design)` returns the complete coupled result of a design, for the drawing or a STEP file.

## Status

| status | meaning |
|---|---|
| `solved` | at least one design meets every requirement and passed the complete recalculation |
| `infeasible` | every combination is ruled out by a proof; the reasons are in `combinations.ruled_out_because` |
| `unresolved` | no design was found, and this is **not** a proof that none exists; the closest designs and what they miss are listed |
| `incomplete` | the limit of calculations ended the search; the designs found so far are kept and are valid |

Requirements are never relaxed. A value that is not known, such as the reflectance of a coating outside its range, makes a design undetermined and not feasible.
Proofs hold inside the model and for the lenses, architectures and limits that are offered, not for every imaginable design.

## A problem

A problem has one or more **architectures**. Each is a complete configuration of `opticalagent.coupled` with variables:

| kind | meaning |
|---|---|
| `choice` | a list of options that set values together, or for a lens a list of components or a catalogue query |
| `range` | a continuous value between two limits, in the configuration or as `planes/...` for object and image planes |
| `solved` | a length that follows from the optics, so that the adjuster is near the middle of its travel; whole steps (`step_mm`) or stock lengths (`stock_mm`) |

`fit_housing` derives the housing length and the start of its thread from the parts. `requirements` are hard limits (`min`, `max`, or `target` with
`tolerance`). `preferences` have a weight and an optional aim, and only choose between designs that meet all requirements. `tolerances` state their
distribution and basis. `prices` need a value, currency, source and date; without them the cost is reported as not known. `show` prints complete problems.

## Metrics

Every number comes from the coupled result, from first-order matrices between two planes, or from exact rays on the axis.

| group | metrics |
|---|---|
| beam | `magnification`, `magnification_error_pct`, `output_diameter_mm`, `output_half_divergence_mrad`, `divergence_ratio`, `output_pointing_mrad`, `focus_diameter_um`, `clipping`, `transmission`, `aberration_rms_waves` |
| planes | `working_distance_mm`, `image_magnification`, `image_magnification_error_pct`, `image_defocus_mm`, `pupil_walk_mm`, `output_scan_angle_mrad`, `telecentricity_mrad`, `object_na`, `conjugate_length_mm` |
| mechanics | `envelope_length_mm`, `envelope_diameter_mm`, `smallest_clearance_mm`, `lens_count`, `part_count` |
| manufacture | `made_to_measure_parts`, `bore_length_ratio`, `cost` |
| sensitivity | `pointing_sensitivity_mrad_per_mm`, `spacing_sensitivity_mrad_per_mm`, `robustness_sigma`, `predicted_yield` |

* **Transmission** is a lower limit: the product of (1 − largest stated reflectance) over all surfaces times the part that is not clipped. Absorption is not included.
* **Aberration** is the spherical aberration on the axis. Exact rays give the optical path W(r) relative to the sphere around the paraxial focus; piston and
  the best r² term are removed with the weight exp(−2r²/w²) out to 1.5 w, and the RMS of the rest is given in waves. The focus diameter does not include it.
* **Made-to-measure parts** and the **bore length ratio** are simple counts and ratios. They indicate effort and are no assessment by a workshop.

## Method

1. **Proofs.** Limits that hold for all continuous values rule combinations out before anything is calculated. Two lenses set for parallel light have
   |A| = |f₂/f₁| for every spacing that is allowed. The air gap, the vertex length and the surface transmission then follow from the lenses. A waist of radius w₀
   at the distance L needs a beam radius of at least w₀ √(1 + (M² λ L / π w₀²)²) on the last lens. Mechanical checks that no continuous value can change also count.
2. **Combinations.** The remaining combinations are enumerated completely, each first with one calculation. This is a branch and bound: a branch ends when a
   bound excludes it.
3. **Continuous values.** A coarse grid, damped and bounded Gauss-Newton steps on the violated limits, then a coordinate search with shrinking steps for every
   objective. When a step violates a limit, the other variables are moved by least squares to repair it, because some must move together. Compromises are found
   by minimising the largest weighted distance to the best values. A step is only taken when it is better, so the best design is never lost.
4. **Robustness.** Central differences give the standard deviation of every margin from the stated tolerances. `robustness_sigma` is the smallest margin divided by
   its deviation, at most 10. Designs with large values are refined in this direction.
5. **Simulated yield.** Selected designs are built many times with random errors. Every assembly is readjusted along the axis within the travel of its adjuster. All
   designs use the same random numbers. The passing fraction has a 95 % Wilson interval; a required yield must be met by the lower end of it.
6. **Front and check.** A design is on the front when no other is at least as good in all objectives and better in one. Every reported design is calculated again from
   its configuration alone, including the comparison of all pairs of parts.

Random numbers are used only in step 5, with a stored seed. The search itself uses none, so the same problem gives the same designs. The number of calculations is limited by `budget`.

## Recommendations

| category | rule |
|---|---|
| best nominal optical performance | smallest mean share of the allowed optical errors |
| most compact | smallest envelope length, then diameter |
| most robust | largest simulated yield, then largest `robustness_sigma`, among the designs that were simulated |
| preferred | smallest weighted distance to the best values or stated aims, when preferences are given |

Each recommendation lists its reasons. One design can win several categories; the result says so. The mean share of limits is a convention for ranking, and another
one can prefer another design.

## Benchmark problems

| problem | combinations | calculations | feasible designs | on the front | result |
|---|---|---|---|---|---|
| `galilean_expander` | 1872 | 192 | 64 | 2 | solved |
| `gaussian_focus` | 48 | 1112 | 682 | 144 | solved |
| `impossible_focus` | 48 | 0 | 0 | 0 | infeasible |
| `impossible_length` | 256 | 0 | 0 | 0 | infeasible |
| `impossible_magnification` | 1872 | 0 | 0 | 0 | infeasible |
| `keplerian_expander` | 256 | 474 | 195 | 46 | solved |
| `lens_cells` | 675 | 675 | 54 | 6 | solved |
| `relay_4f` | 128 | 7804 | 1203 | 25 | solved |
| `scan_relay` | 64 | 1519 | 341 | 35 | solved |

For the Galilean expander the shortest design has both lenses directly in one barrel. It is 155.5 mm long, and 54 % of its simulated assemblies pass. Lens cells, a thread
that starts 3 mm before the ring and a stock spacer make it 9 mm longer, and 397 of 400 simulated assemblies pass (95 % interval 97.8 to 99.7 %). The reason is the
assumed error of ±1 % of the radii: it moves the second lens by up to about 2 mm when the expander is adjusted for parallel light.

![Section of the most compact Galilean design with both lenses in one barrel](images/optimize_galilean_compact.svg)

![Plot of aberration over envelope length for the Keplerian designs; dominated designs are open circles and the recommended designs are ringed](images/optimize_keplerian_expander_pareto.svg)

![Plot of working distance over focus diameter for the focusing problem](images/optimize_gaussian_focus_pareto.svg)

The plots show two of the objectives. A design can look dominated there and still be on the front of all objectives. Crosses mark feasible designs without a
calculated robustness, which are not compared.

The tests compare the results with hand calculations, with a complete independent enumeration, with a dense grid and with the closed form of the shortest relay.
The stored results are in `examples/optimize`.

## Limits

* First-order optics and Gaussian beams on one axis. Only spherical aberration on the axis is calculated: no coma, astigmatism, field curvature or colour. The
  relay and scanning problems are therefore first-order layouts, not finished designs.
* All combinations are enumerated: the method is meant for a few lenses from a catalogue, not for free optimization of many surfaces.
* Continuous searches are local after the coarse grid. "Not found" is reported as such and is no proof.
* Tolerances are independent here, and only the axial adjuster corrects errors. [Robust design](ROBUST.md) adds tilt, shared causes and lateral adjustment.
* Robustness is calculated for a limited number of feasible designs; the result states how many were left out of the front.
* Stress, temperature, glue, chamfers and prices are not modelled. Manufacturability needs the judgement of a workshop.
* No value has been compared with a measurement or with commercial software.
