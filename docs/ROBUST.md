# Robust design and simulated manufacturing yield

`opticalagent.robust` builds many random assemblies of a [coupled design](COUPLED.md), adjusts each one, and counts how many meet every requirement. It then chooses
designs of a [trade-off problem](OPTIMIZE.md) by this yield and compares them with the design that is best on paper. Simulation only: all tolerances of the
examples are assumed for the demonstration, none comes from a manufacturer, and no assembly was built.

![Passing fraction of 10,000 new assemblies for four ways to choose a design](images/robust_galilean_4x_yield.svg)

```
python -m opticalagent.robust studies
python -m opticalagent.robust run galilean_4x
python -m opticalagent.robust run my_study.json --out my_result
python -m opticalagent.robust show gaussian_focus
```

`--out` writes the study, the result, the raw samples, the charts and a drawing of every verified design to a new folder. The exit code is 0 when the required
yield is shown, 1 when it is not reached, 2 when the question stays open and 3 for a study that cannot be used. A complete run takes about 10 to 30 minutes on one core; `--samples 1000` is faster, with wider bounds.

```python
from opticalagent.robust import run_study, study

result, samples = run_study(study("galilean_4x"))
robust = str(result["methods"]["robust"]["design"])
print(result["status"], result["verified"][robust]["decision"]["text"])
```

`run_study(..., mapper=pool.map)` uses the processes of a pool. The result does not depend on it.
`verify_design(study, architecture, pick, values)` simulates one given design with the same random numbers, for example a point of the Pareto front that you prefer.
The application page *Coupled design and optimization* ([APPLICATION.md](APPLICATION.md#coupled-design-and-optimization)) uses both functions unchanged.

## Results of the four studies

Every yield is counted from 10,000 assemblies that took no part in the choice of the design.

| study | nominal only | simple baseline | robust | robust without lateral adjustment | required 95 % |
|---|---|---|---|---|---|
| `galilean_4x` | 35.6 % | 23.9 % | **99.9 %**, lower bound 99.8 % | 44.3 % | shown |
| `keplerian_8mm` | 49.5 % | 77.5 % | **99.7 %**, lower bound 99.5 % | 83.5 % | shown |
| `gaussian_focus` | 51.2 % | no design meets the requirements | **99.8 %**, lower bound 99.7 % | not separate | shown |
| `tight_magnification` | 27.8 % | 20.1 % | **71.2 %**, upper bound 72.2 % | 31.9 % | not reached |

* **Where the gain comes from.** In the Galilean study the nominal and the robust design use the same lenses, have the same length and the same optical figure. The
  robust design has a longer thread and a cell that can be set sideways. Without that adjustment the choice of the design alone gains only 9 points. The
  adjustment is an additional part and an additional working step; its cost is not known here.
* **When nothing is adjusted** the robust expander is the worst of all (0.9 %), because its movable cell has more play. The yield belongs to the design and the adjustment together.
* **In the focusing study** no part changes. The input beam is made 3 % wider, away from the edge of the allowed focus diameter. The optical figure gets worse by 2.2 points, and the yield doubles.
* **`tight_magnification` fails.** A magnification within 0.5 % depends on the ratio of two focal lengths, and no adjuster corrects it. By hand: two independent deviations with a standard
  deviation of 0.333 % give 0.471 % for the ratio, so 71 % stay inside. The simulation gives 71.2 %. If both focal lengths err together, the ratio stays constant and 98.7 % pass.
* The simple baseline beats the nominal design in the Keplerian study. The best design on paper is not always the better one to build.

![Yield gained when one variation is removed](images/robust_galilean_4x_sensitivity_nominal.svg)

![Smallest margin of every assembly in the focusing study](images/robust_gaussian_focus_margins.svg)

![Section of the robust expander](images/robust_galilean_4x_section.svg)

## One assembly

1. Every quantity of the table below gets a random value.
2. The displacement of a lens is not drawn as one number. It is the sum δ = p_bore (D_bore − D_lens)/2 + f·α + runout + p_cell (D_housing − D_cell)/2 in both transverse directions, with the
   diameters of this assembly. p is a position inside the unit circle and α the centration angle. A small lens in a wide bore can therefore move further.
3. All radii of a lens are scaled by one factor 1 + ε. This scales the focal length of a thin lens by the same factor.
4. The axial adjuster goes to the setting that this assembly needs, plus a setting error, and stops at the end of its travel.
5. If the design has a cell with `lateral_travel_mm`, the cell moves to the place where the beam leaves parallel to the axis, plus a setting error. It stops at its travel or at the actual
   clearance, whichever is smaller.
6. The assembly is judged with the same calculation and the same limits as the nominal design.

The yield is reported in three conditions: **not adjusted** (preset lengths), **axial adjustment**, and **all adjustments**. An assembly that cannot be put together counts as failed.

## Distributions of the examples

| quantity | distribution | value | source |
|---|---|---|---|
| focal length, thickness, centration angle | normal, tolerance = 3 σ | from the lens record | synthetic record |
| lens diameter | uniform between the limits | from the lens record; shared cause 0.5 | synthetic record |
| lens tilt on the seat | normal, 3 σ per direction | 1 mrad | assumed |
| lens in its bore, cell in the housing | uniform over the circle of the clearance | the actual clearance | assumed |
| bore and outer diameter of the cells | normal, 3 σ | 0.02 mm; shared cause 0.8 each | assumed |
| cell opening, housing opening | normal, 3 σ | 0.1 mm | assumed |
| seat thickness, spacer length | normal, 3 σ | 0.05 mm | assumed |
| mount runout | normal, 3 σ per direction | 0.03 mm | assumed |
| housing bore, start of the thread | normal, 3 σ | 0.02 mm, 0.1 mm | assumed |
| input beam position, angle | normal, 3 σ per direction | 0.1 mm, 0.3 mrad | assumed |
| input beam diameter | normal, 3 σ | 0.05 mm, in the focusing study 0.2 mm | assumed |
| axial and lateral setting | normal, 3 σ | 0.03 mm, 0.02 mm per direction | assumed |

Every variation of a study states its distribution, value and `basis`: `manufacturer_specification` with a source, `user_entered`, or `assumed_demonstration`. With `record_field` the
value comes from the lens record, and the class of the record decides the basis; a record without the value stops the study and is never replaced. The result repeats all of it.
Normal distributions are not cut off at the tolerance: 0.27 % of the parts lie outside, as if nobody sorted them out.

**Shared causes.** `common: {cause, loading}` states that quantities err together, for instance bores made with one tool setting. For normal scores z = a c + √(1 − a²) e, with the shared part c and
the own part e. Two quantities with loadings a and b have the correlation a·b of their normal scores, and the distribution of each one does not change. `scenarios` repeat the simulation with
other assumptions. In the examples the stated shared causes change the yield by less than 0.5 points.

## Random numbers

Every quantity has its own stream, given by the seed, the purpose and its name. Therefore

* a result can be repeated from the stored seed,
* two designs see the same parts where they share them (common random numbers), so differences are more precise than the yields themselves,
* selection, verification and sensitivity never share a sample.

## Choosing a design

| way | rule |
|---|---|
| nominal only | best mean share of the optical limits; tolerances are never seen |
| simple baseline | the lens pair closest to the wanted ratio, the first option of everything else, starting values; nothing is optimized |
| robust | largest simulated yield among designs whose optical figure is at most `max_optical_loss` worse than the nominal one |
| robust without lateral adjustment | the same rule, only designs with fixed cells; separates the choice from the additional adjuster |

The robust selection starts with 60 assemblies for every candidate, keeps the best quarter for 240 and again for 960, and then improves continuous values by a coordinate search with 480
assemblies. It is deterministic for a given seed. All ways may use the same `budget`; the result lists what each really used. The nominal search ends by itself after a few hundred
calculations because it has nothing more to gain, so the effort is not equal: the robust choice of the Galilean study needed 16,800 simulated assemblies more.

## When is a yield shown?

With k of n passing, the one-sided Clopper-Pearson bound is the yield at which k or more would pass with probability α. If m designs are verified, each bound uses α = 0.05/m, so that all of
them hold together with 95 %.

| state | meaning |
|---|---|
| `shown` | the lower bound reaches the required yield |
| `not reached` | the upper bound lies below it |
| `open` | neither; more samples are needed |

The study of the practical alignment ([ALIGNMENT.md](ALIGNMENT.md#pass-fail-and-inconclusive)) calls the same three states PASS, FAIL and INCONCLUSIVE; both use the same function.

A high estimate alone is never enough: 58 of 60 is 96.7 %, but the lower bound for one design is 89.9 %. The bounds describe the random error of the simulation. They say nothing about whether the
assumed distributions are true.

The result also holds, for every condition, how often each limit failed and how often it was the only reason, the distribution of every margin, and the travel the adjusters needed. `smallest_relative_margin` leaves out
margins that change by less than 0.001 and are never violated, such as the transmission; they are listed under `practically_constant`. The
sensitivity ranking removes one variation at a time with the same random numbers. The table `variance_shares` gives squared correlations with each variation; shares that do not add up to 1
indicate nonlinear effects.

## Checks

`tests/test_robust.py` and `tests/test_robust_study.py` compare the output direction with exact skew rays through tilted and displaced spheres, the bounds with their defining equation and
scipy, the coverage with simulated experiments, the correlations with a·b, one assembly and one yield with hand calculations, and stored samples with a new calculation.
The stored results in `examples/robust` contain one bit for every verified assembly.

## Limits

* The yield is as good as the assumed distributions. Replace them by real ones before any decision; no number here is a statement about a real product.
* The centration angle is read as the deviation of a ray through the middle of the lens edge. Other readings change it by a factor of 1/2 to 2; [ALIGNMENT.md](ALIGNMENT.md) shows the effect.
* The adjustments of this module know the true errors and add a stated setting error. That is close to an upper bound. [ALIGNMENT.md](ALIGNMENT.md) replaces them by a procedure that sees only simulated readings.
* Aberration is calculated for centred lenses. For the robust designs, exact rays through displaced and tilted lenses give at most 0.002 waves more, which is small for these slow beams and
  would not be for fast ones.
* A displaced or tilted lens and a moved cell change the beam, not the clearances between parts. The openings of a moved cell are treated as centred.
* The lateral adjustment sets the direction of the beam and not its position. Its mechanism is not designed; only its travel and room are checked.
* A selection from a few hundred samples can miss a slightly better design. The verification is not affected.
* No temperature, stress, wear, glue or measurement error of the adjustment beyond the stated setting errors, and no price of the additional parts.
* No value has been compared with a measurement or with commercial software.
