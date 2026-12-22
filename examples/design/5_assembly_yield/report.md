# Design report: Monte Carlo assembly yield of a scanning microscope

## Status

- FEASIBLE: every requirement is met and independent verification passed

## Request (verbatim)

- Estimate assembly yield for a microscope with specified manufacturing tolerances.

## User requirements

| quantity | value | source | note |
|---|---|---|---|
| focal_tolerance_rel | 0.01 | user input | converted from 1.0 % |
| beam_tolerance_mm | 0.2 mm | user input |  |
| separation_tolerance_mm | 0.5 mm | user input |  |

## Measured quantities supplied by the user

- none

## Assumptions (editable; not requirements)

| quantity | value | source | note |
|---|---|---|---|
| min_transmission | 0.75 | offered default |  |
| max_walk_pct | 10 % | offered default |  |
| min_fov_um | 200 um | offered default |  |
| samples | 2000 | offered default |  |
| seed | 7 | offered default |  |

## Catalogue and synthetic references

- microscope nominal parameters: synthetic reference scan microscope of this package

## Engine selection and method

- task: Monte Carlo assembly yield of a scanning microscope
- engine: scan_tolerance (public-core)
- method: Monte Carlo over normally distributed tolerances (tolerance = 3 sigma) of the reference scan microscope, yield with Wilson 95 % interval
- evaluations: 4009 of budget 10000 (exhaustive)

## Constraint checks

- no constraint applies

## Candidate comparison (ranked)

| rank | seed | samples | passed | yield | wilson95_low | wilson95_high |
|---|---|---|---|---|---|---|
| 1 | 7 | 2000 | 2000 | 1 | 0.998083 | 1 |
| 2 | 1000010 | 2000 | 2000 | 1 | 0.998083 | 1 |

## Calculated quantities (selected design)

| calculated quantity | value |
|---|---|
| yield | 1 |
| yield_wilson95_low | 0.998083 |
| yield_wilson95_high | 1 |
| passed | 2000 |
| samples | 2000 |

## Independent numerical verification

| independent check | detail | pass |
|---|---|---|
| yield recomputed from stored per-sample metrics and limits | {"engine_passed": 2000, "recomputed_passed": 2000} | PASS |
| engine recompute_yield consistent | {} | PASS |
| independent second seed agrees within 4.5 standard errors | {"yield_seed_a": 1.0, "yield_seed_b": 1.0, "z": 0.0} | PASS |

## Commercial verification

- not performed: no commercial application was launched or queried

## Model validity and limitations

- first-order reference scan microscope (synthetic reference parameters)
- tolerances are user inputs or editable assumptions, independent and normally distributed
- no compensators

## References

- Wilson, J. Am. Stat. Assoc. 22, 209 (1927)

## Reproducibility

- package opticalagent 0.9.0
- spec digest cdf9e5e4a08d70c9c09024917c660b493cbe8837d8e07fad792edcc1efec626f
- result digest 2fbd39352c525e9d4ed37736e9e67a4e1e5de0b78328929cf9b9afbe8b7a498f
- provider: deterministic; budget 10000
- re-run: python -m opticalagent.assistant replay <project folder>
