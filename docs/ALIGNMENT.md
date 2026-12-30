# Practical alignment and required accuracy

`opticalagent.robust` compensates each simulated assembly from its true errors. Nobody can do that at a real bench. `opticalagent.alignment` replaces it by a
procedure that turns imperfect adjusters, reads imperfect instruments, and never sees the hidden errors. It then asks which accuracy the required yield needs.

**Simulation only.** The adjusters, the instruments and most tolerances are invented for the demonstration. No number here is a property of a product, and nothing was built or measured.

![Yield of the ideal compensation and of the practical alignment](images/alignment_conditions.svg)

```
python -m opticalagent.alignment studies
python -m opticalagent.alignment run galilean_4x_156 --workers 8 --out my_result
```

```python
from opticalagent.alignment import run_alignment, study

result, samples = run_alignment(study("galilean_4x_156"))
print(result["summary"])
```

A complete run takes one to two hours of processor time, so use `--workers`. `--samples 1000` is faster, with wider bounds. The exit code is 0 for PASS, 1 for FAIL,
2 for INCONCLUSIVE and 3 for a study that cannot be used.

The application shows this study on the page *Practical alignment* ([APPLICATION.md](APPLICATION.md#practical-alignment)).

## PASS, FAIL and INCONCLUSIVE

A simulation with a finite number of assemblies gives an interval for the yield, not one number. The interval is compared with the required yield:

| state | rule |
|---|---|
| **PASS** | the lower confidence bound meets the required yield |
| **FAIL** | the upper confidence bound is below it |
| **INCONCLUSIVE** | the interval contains it; these assemblies do not decide |

INCONCLUSIVE is not a weak FAIL. It says that more assemblies are needed. The command line, the application, the result files and this page use the same three words from the same function
(`opticalagent.alignment.decision`).

The bounds are one-sided Clopper-Pearson bounds. With m statements in a family, each bound uses the error probability 0.05/m, so that all statements of the family hold together with 95 %. The
verified conditions are one family (16 statements, 10,000 new assemblies each). The points of the property curves are a second one (122 statements, 2,000 assemblies each), and the points for
other direction limits a third one (90 statements). Where a level was verified, the verification decides and not the curve.

All of this concerns the random error of the simulation only. A PASS is not a physical validation.

## Result for the 4x expander

Design 156 of the study `galilean_4x`: a second lens cell that can be moved sideways. 10,000 new assemblies for each line; the bounds of all lines hold together with 95 %.

| condition | passing | bounds | required 95 % |
|---|---|---|---|
| nothing adjusted | 0.85 % | 0.62 to 1.13 % | FAIL |
| ideal compensation, axial only | 4.47 % | 3.92 to 5.06 % | FAIL |
| **ideal compensation, upper bound** | 99.85 % | 99.71 to 99.93 % | PASS |
| true errors known, plus stated setting errors (the robust study) | 99.85 % | 99.71 to 99.93 % | PASS |
| practical alignment, axial only | 4.49 % | 3.94 to 5.09 % | FAIL |
| **practical alignment, prediction** | 99.85 % | 99.71 to 99.93 % | PASS |
| setting error alone, 110 um | 96.55 % | 96.02 to 97.03 % | PASS |
| setting error alone, 120 um | 94.33 % | 93.67 to 94.94 % | FAIL |
| adjuster grade, 70 um | 96.79 % | 96.28 to 97.25 % | PASS |
| adjuster grade, 80 um | 95.20 % | 94.59 to 95.77 % | INCONCLUSIVE |
| resolution alone, 150 um | 97.54 % | 97.09 to 97.94 % | PASS |
| resolution alone, 160 um | 95.34 % | 94.73 to 95.90 % | INCONCLUSIVE |
| reference axis, 0.15 mrad | 99.36 % | 99.11 to 99.56 % | PASS |
| reference axis, 0.2 mrad | 94.60 % | 93.95 to 95.20 % | INCONCLUSIVE |
| fixed cells (design 27), ideal | 45.10 % | 43.74 to 46.47 % | FAIL |
| fixed cells (design 27), practical | 45.11 % | 43.75 to 46.48 % | FAIL |

* **The ideal compensation is an upper bound, not a prediction.** The practical alignment is the prediction, and only for the stated hardware and procedure.
* **Both have the same yield here.** Every remaining failure is a wrong magnification from the two focal lengths, which no adjuster corrects. The practical alignment leaves larger errors
  (95 % of the assemblies within 28 um of the exact place), but the limit of 0.5 mrad for the direction allows about 96 um.
* **The high yield therefore comes from a generous direction limit.** It is not a sign of a precise alignment. See *A tighter direction limit*.
* The final test accepts all 15 bad assemblies, because it measures direction and wavefront and not the magnification.

## Which accuracy is needed?

![Yield against lateral accuracy](images/alignment_accuracy.svg)

"Accuracy" has several meanings, and each one has its own answer. Two neighbouring levels were chosen with 2,000 assemblies per point and then decided with 10,000 new ones.

**70 um is the coarsest tested adjuster resolution demonstrated to meet the 95 % target under the stated assumptions** (backlash, repeatability and lock shift grow with the
resolution as stated in the third line). At 80 um the result is INCONCLUSIVE: 9520 of 10,000 assemblies pass, and the interval from 94.59 to 95.77 % contains 95 %. So 80 um is neither
shown to be sufficient nor shown to be insufficient. At 100 um the curve shows FAIL.

| meaning | coarsest tested level with PASS | next tested level |
|---|---|---|
| final setting error alone, three standard deviations per axis | 110 um | 120 um: FAIL, 94.33 % |
| resolution alone, other errors as stated | 150 um | 160 um: INCONCLUSIVE, 95.34 % |
| grade g: resolution g, backlash 2 g, repeatability 0.3 g, lock shift 0.5 g | **70 um** | 80 um: INCONCLUSIVE, 95.20 % |
| pointing error of the reference axis, one standard deviation per axis | 0.15 mrad | 0.2 mrad: INCONCLUSIVE, 94.60 % |

By hand: a lens with f = 192 mm that is displaced by d turns the beam by d/f, so 0.5 mrad allows 0.096 mm. With a standard deviation s per axis the share exp(-(0.096 mm/s)²/2) lies outside.
For 5 % this gives s = 0.039 mm, or 118 um for three standard deviations. The simulated curve crosses 95 % at 117 um.

One micrometre brings nothing here: between 1 um and 30 um the yield does not change. Under these assumptions a usual fine screw is sufficient in the simulation.

![One property at a time](images/alignment_properties.svg)

| property, all others as stated | least demanding tested level with PASS | INCONCLUSIVE | first FAIL |
|---|---|---|---|
| lateral backlash | 500 um, the largest level | | none |
| lateral repeatability, standard deviation | 40 um | | 50 um |
| shift when the lateral adjuster is locked, standard deviation | 40 um | 50 um | 75 um |
| pointing noise of one reading | 0.4 mrad, the largest level | | none |
| coupling | 20 times the stated values, the largest level | | none |
| axial resolution | 300 um | | 400 um |
| axial backlash | 1000 um, the largest level | | none |
| constant error of the wavefront sensor, standard deviation | 0.002 1/m | | 0.003 1/m |
| lateral travel | 0.15 mm | | 0.1 mm; 0.43 mm is too large, also FAIL |
| axial travel, half range | 1.5 mm | | 1 mm |

* Errors that the procedure can see in the next reading (backlash, coupling, noise) hardly matter. Errors that it cannot see or that come after the last reading decide:
  the reference axis, the locking, and the last movement.
* **More travel is not always better.** With 0.43 mm the cell comes within 0.02 mm of the bore, and the clearance check fails for about half of the assemblies.
* These states come from the curves with 2,000 assemblies per level. They were not confirmed with new samples, except for the four lines of the first table.

### A tighter direction limit

The limit of 0.5 mrad is an assumption of the study. The required grade depends on it directly:

| allowed direction error | coarsest tested grade with PASS | INCONCLUSIVE | first FAIL | best yield at any grade |
|---|---|---|---|---|
| 0.7 mrad | 100 um | | 150 um | 99.9 % |
| 0.5 mrad (study) | 70 um | 80 um | 100 um | 99.9 % |
| 0.3 mrad | 30 um | 40 um | 50 um | 99.9 % |
| 0.2 mrad | 10 um | 20 um | 30 um | 99.8 % |
| 0.15 mrad | 5 um | 10 um | 20 um | 98.5 % |
| 0.1 mrad | **none** | | 1 um | 85.4 % |

At 0.1 mrad a better screw does not help. The unknown error of the reference axis (0.05 mrad per axis) then limits the yield. These states come from the curves.

## The bench

| hidden from the procedure | visible to the procedure |
|---|---|
| all manufacturing errors, the true place of every part | the setting of each dial after a movement |
| the true direction and wavefront of the beam | the mean of four noisy readings of both |
| place of the steps, actual play, coupling, random error of a movement | whether a stop was felt |
| constant and scale errors of the instruments | the data sheet: nominal reaction of the readings, stated backlash and resolution |

| property (one standard deviation, except resolution and backlash) | axial | lateral |
|---|---|---|
| resolution | 20 um | 10 um |
| backlash | 50 um | 20 um |
| repeatability of a movement | 5 um | 3 um |
| shift when locked | 10 um | 5 um |
| movement of the other axes | 1 % | 1 % axial, 2 % between x and y |

| observation, one standard deviation | noise of one reading | constant error | scale error |
|---|---|---|---|
| direction of the beam, per axis | 0.02 mrad | 0.05 mrad (the reference axis) | 1 % |
| wavefront curvature | 0.0003 1/m | 0.0005 1/m | 2 % |

All values are `assumed_demonstration`. The hardware block must say `invented_demonstration`; a block that claims to be catalogue hardware is refused, because its numbers
would be mixed with invented mounts. The bench stops the axial adjuster at its travel and the cell at its travel or at the bore, whichever comes first.

## The procedure

1. Read the wavefront curvature and turn the axial adjuster by the nominal amount that would make it flat.
2. Read the direction and move the cell in x and y by the nominal amounts.
3. Approach every setting from the same side, so that the backlash is taken up.
4. Repeat until no correction is larger than the resolution and the noise allow, at most five times.
5. Lock, read again, and compare with the limits. A failed test allows one new alignment.

`alignment/procedure.py` imports only `math`. It receives a port with four functions: move, read the curvature, read the direction, lock. Every answer is recorded. A test runs the procedure again
against the record alone, without any assembly, and requires the same commands. This proves that no hidden value reached it.

| procedure | stated adjusters | grade 50 um |
|---|---|---|
| one round, no test | 99.9 % | 64.8 % |
| two rounds | 99.9 % | 97.3 % |
| five rounds, approach from both sides | 99.9 % | 98.6 % |
| five rounds | 99.9 % | 98.8 % |
| five rounds and one rework | 99.9 % | 99.3 % |

With coarse adjusters the second reading matters most. The one-sided approach gives little here, because the readings show the effect of the play anyway.

## What does the centration angle mean?

A lens record states an angle in arc minutes. The model reads it as the deviation of the beam and displaces the lens by f times this angle. Suppliers and drawings use other
definitions. Beam deviation and wedge are related by the factor n - 1 (University of Arizona, *Specifying optical components*); see also ISO 10110-6, whose full text was not available for this work.

| the angle is read as | displacement | design 156, practical | fixed cells (design 27) |
|---|---|---|---|
| deviation of the beam (the model) | f a | 99.9 % | 44.9 % |
| full opening of the circle drawn by a turning lens | f a / 2 | 99.9 % | 57.3 % |
| tilt of the curved surface, or wedge | f (n - 1) a, here 0.507 f a | 99.9 % | 57.1 % |
| only half of the deviation (pessimistic) | 2 f a | 99.6 % | 22.2 % |
| factor not known, 1/2 to 2 | | 99.9 % | 42.6 % |
| pessimistic, and every lens exactly at its limit | 2 f a | **86.2 %** | 0.1 % |

The adjustable design is insensitive as long as its travel of 0.35 mm is sufficient. In the last line it is not. The fixed design changes by a factor of more than two, so its yield cannot
be stated without knowing the definition.

## Shared causes

Stated: the diameters of both lenses share one cause (correlation 0.25), and so do the bores and the outer diameters of both cells (0.64 each). Everything else is independent.

| assumption | design 156 | fixed cells |
|---|---|---|
| as stated | 99.9 % | 44.9 % |
| all quantities independent | 99.9 % | 44.6 % |
| both focal lengths err together (0.90) | 100.0 % | 45.1 % |
| both cells made in the same chuck (runout 1.0) | 99.9 % | 45.5 % |
| both lenses decentred to the same side (1.0) | 99.9 % | 52.1 % |
| strong common causes everywhere (0.90) | 100.0 % | 52.7 % |

**The instruments are a shared cause too, and this one is dangerous.** A bench builds a whole batch with the same constant error:

| constant error, in standard deviations | reference axis, 0.05 mrad | reference axis, 0.15 mrad | wavefront sensor, 0.0005 1/m | wavefront sensor, 0.0015 1/m |
|---|---|---|---|---|
| 0 | 99.9 % | 99.9 % | 99.9 % | 99.9 % |
| 1 | 99.9 % | 99.9 % | 99.9 % | 99.9 % |
| 2 | 99.9 % | 99.9 % | 99.9 % | 99.8 % |
| 2.5 | 99.9 % | 99.9 % | 99.9 % | 91.8 % |
| 3 | 99.9 % | 92.4 % | 99.9 % | 26.0 % |

The average yield hides this. A reference axis or a sensor that is acceptable on average can spoil one complete batch, so the calibration of the bench needs its own limit.

## Does finite accuracy change the preferred design?

![Yield of the adjustable and of the fixed design](images/alignment_designs.svg)

All 112 feasible designs were simulated with eight grades of the adjuster (240 assemblies each), and the leaders again with 2,000 new assemblies.

* **Up to a grade of 150 um the adjustable design stays the best choice.** Other adjustable designs differ by less than the statistical uncertainty.
* **From about 200 um on the fixed cells win**: 45.2 % against 40.8 % at 200 um and 18.8 % at 300 um. A coarse adjuster then does more harm than good. No design reaches 95 % there.
* At every grade with PASS the preferred design does not change.

## Limits

* The hardware is invented. Before a decision, replace its values by measured ones.
* Normal distributions for the errors of screws and sensors are assumptions. Friction, creep, drift with time and temperature, and a tilt of the moved cell are not in the model.
* The input beam at the bench is the beam of the later use. A different laser would add its own direction error.
* The procedure is one reasonable choice and was not optimized. A better one can have a higher yield at coarse grades.
* The wavefront sensor is assumed to read curvature directly. The limit 0.0043 1/m corresponds to a sag of 34 nm at the 1/e² radius of 4 mm, so this instrument is not a simple one.
* The bounds describe the finite number of samples. They say nothing about wrong assumptions.
* Nothing was compared with a measurement.
