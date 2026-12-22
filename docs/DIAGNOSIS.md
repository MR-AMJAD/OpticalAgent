# Diagnosis

`opticalagent.diagnosis` answers three questions about a design that misses its requirements: what fails and by how much,
which cause is supported by calculation, and which parameters could correct it. It changes nothing; the caller decides.

```
python -m opticalagent.diagnosis examples/diagnosis/expander_spacing.json
python -m opticalagent.diagnosis CASE.json --json RESULT.json
```

```python
from opticalagent.diagnosis import diagnose, render_text
result = diagnose(case)          # a dictionary that can be written as JSON
print(render_text(result))
```

## Case

| key | contents |
|---|---|
| `kind` | `beam_focus`, `expander`, `expander_tube`, `expander_tol` or `scan` |
| `design` | every parameter of the kind (`PARAMETERS[kind]`) |
| `requirements` | list of `{"id", "metric", "min", "max", "units"}`; one per metric (`METRICS[kind]`), units optional but checked |
| `adjustable` | optional; `{"min", "max"}` or `{"values": [...]}` per parameter. Everything not listed is fixed |

| kind | system | covers |
|---|---|---|
| `beam_focus` | Gaussian beam, lens, target plane | beam propagation, focus position, clipping |
| `expander` | two-lens expander or relay | magnification, afocality, divergence, clipping, length |
| `expander_tube` | the same in a lens tube | plus buildability, tube dimensions, beam clearance |
| `expander_tol` | the same with tolerances | manufacturing yield |
| `scan` | scanning microscope with free relay distances | pupil fill, field, pupil walk, transmission, afocality, pupil conjugation, telecentricity, length |

## Method

1. The case is brought into a canonical form. The order of parameters, requirements and listed values has no influence.
2. The engines evaluate the design. Failed requirements are symptoms, not causes.
3. The specification is tested for contradictions, before any physical cause is considered. See below.
4. Every candidate cause has a controlled change that removes it, for example "set the spacing to f1 + f2". The changed
   design is recalculated completely.
5. A cause is **supported** only if its change restores every failed requirement and breaks none. If no single change
   does, two and then three together are tested. Candidate causes are derived again after each change, because one fault
   can hide another. A change that needs a value outside the stated range or list supports a cause only if the design
   also breaks a condition of its own type (evidence 3).
6. All sufficient explanations are reported. Their order follows this evidence:

| evidence | meaning |
|---|---|
| 3 | the design departs from a condition of its own type: afocal spacing, focal-plane distances, waist at the target |
| 2 | a requirement controlled by this parameter fails while its other controls are right |
| 1 | the change is sufficient, but nothing else singles the parameter out |

The fraction orders causes of equal rank; the reason is always in `basis`. This order is an engineering judgement. Whether an
explanation is sufficient is calculated.

For the yield, each tolerance is also calculated acting alone, and bisection gives the loosest value that still passes.

## Contradictory requirements

A proven conflict is reduced to a smallest set of requirements that still conflict (`core`) and gets a `scope`:

| scope | meaning | effect |
|---|---|---|
| `requirements` | holds for any parts and any ranges | contradictory specification |
| `ranges` | follows from the requirements with the stated ranges or lists of parts | contradictory specification |
| `fixed_parts` | disappears when the fixed parts are released (`depends_on`) | no statement about the requirements; the diagnosis goes on |

A contradictory requirement is no evidence for a faulty part. Beside a contradiction, a cause is supported only if

* the requirements outside the contradiction fail and the cause restores all of them, and
* the design breaks a condition of its own type, or nothing simpler explains the failure. Not supported are causes that a parameter
  driven towards a contradictory requirement explains as well (for example a scan angle raised for an unreachable field), causes with
  a rival of similar evidence, and causes that nothing singles out.

Everything else is listed as a possible contributing factor, with the reason. A real fault that shows only in the contradictory
requirements therefore stays unresolved. `findings` keeps the statements apart:

| key | contents |
|---|---|
| `contradictory_specifications` | requirement ids, scope, law |
| `demonstrated_violations` | failed requirements outside every contradiction, and rejections by the engines |
| `supported_root_causes` | as `root_causes`, with `certainty` `identified` or `ambiguous` |
| `possible_contributing_factors` | causes that are possible but not supported, with the reason and the requirement that would have to be given up |
| `unresolved_causes` | failed requirements without a supported cause |
| `compensating_adjustments` | changes that restore requirements although the evidence points elsewhere |

## Result

| key | contents |
|---|---|
| `status` | see below |
| `failed`, `metrics`, `details` | failed requirement ids, all metrics, and intermediate values such as the loss at each aperture |
| `diagnoses` | per failed requirement: required and calculated value with units, violation, explanation, evidence, corrective parameters, assumptions |
| `findings` | the six kinds of statement above |
| `margins` | normalised remaining margin of every requirement, see [REDESIGN.md](REDESIGN.md#margins-and-robustness) |
| `root_causes` | the best supported explanation: `cause`, `parameters`, `evidence`, `basis`, `departure`, `explains` |
| `alternative_explanations` | other sufficient explanations |
| `corrective_candidates` | tested changes, each with `changes`, `allowed`, `sufficient`, `restores`, `breaks` and metrics before and after |
| `limits` | proven conflicts with the law, the best reachable value and the required value |
| `partial_changes` | if nothing is sufficient: what single changes restore |
| `tested_causes`, `sensitivities` | every test, and relative sensitivities of the failed metrics |
| `evaluations`, `search_complete` | designs calculated, and whether every candidate was tested |

| status | meaning |
|---|---|
| `compliant` | all requirements are met |
| `identified` | one explanation is clearly best supported |
| `ambiguous` | several explanations are sufficient and similar in evidence |
| `requirements_conflict` | a contradictory specification is proven; supported causes beside it are still listed |
| `not_identified` | no tested change is sufficient; no cause is named |
| `not_evaluable` | a requirement uses a metric that the model does not have; the others are met |

Changes to fixed parameters are tested too, because a fixed parameter can be the cause. They have `allowed: false` with the
reason and are not a correction.

`diagnose(case, evaluate_design, max_evaluations, sensitivities)` takes another evaluator, for example one that counts every
calculation in one place. It returns `{"valid", "errors", "metrics"}` and optionally `"details"`.

## Analytic limits

| law | applies to |
|---|---|
| half angle >= lambda / (pi w) | divergence and largest output diameter |
| spacing = f1 + f2, less the room the defocus limit gives | length and magnification, for listed focal lengths |
| outer diameter >= lens diameter + walls | tube diameter, output beam, clearance |
| NA < n | scanning microscope |
| transmission <= 1 - exp(-2 / fill^2) | transmission and pupil fill |
| fill x field <= beam diameter x tan(scan angle) / NA | pupil fill and field |
| walk >= M^2 x mirror separation x field / (2 sqrt(2) f_obj D) | pupil walk, field and fill |
| necessary conditions of every allowed lens set | all kinds with listed or fixed focal lengths: spacing, length, beam diameter, clipping, field, walk, telecentricity, pupil imaging, spot |

They hold for every design inside the bounds, within the model. A design exactly on a limit is never excluded: values are compared
with a relative tolerance of 1e-9. No reported limit does not mean that a solution exists.

## Limitations

* First-order models: thin ideal lenses, independent apertures, Gaussian beams. See [VALIDITY.md](VALIDITY.md).
* Only the listed causes are tested. A real fault outside the model, such as an aberrated lens, cannot be found; it shows
  up as `not_identified` or, if one of the listed changes happens to compensate it, as a wrong cause.
* At most three simultaneous causes.
* Beside a contradiction, a real fault that shows only in the contradictory requirements stays unresolved, and a supported cause can
  still be wrong if a fault outside the model produces the same failure.
* Requirements often cannot separate two causes. Thinner cell walls and a thinner tube give the same outer diameter; a wrong
  focal length and a wrong beam diameter can give the same spot. The result is then `ambiguous`.
* Tolerances and reference dimensions are assumptions of the engines, not data of a manufacturer.

## In the application

The page *Diagnosis and redesign* uses these functions unchanged. See [APPLICATION.md](APPLICATION.md#diagnosis-and-redesign).
