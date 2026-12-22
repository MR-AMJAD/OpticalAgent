# Design report: Gaussian beam expander

## Status

- FEASIBLE: every requirement is met and independent verification passed

## Request (verbatim)

- Design a Gaussian beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm output beam.

## User requirements

| quantity | value | source | note |
|---|---|---|---|
| wavelength_nm | 1030 nm | stated: '1030 nm' |  |
| input_diameter_mm | 3 mm | stated: '3 mm' | radius/diameter not stated; see size_convention |
| output_diameter_mm | 12 mm | stated: '12 mm' | radius/diameter not stated; see size_convention |

## Measured quantities supplied by the user

- none

## Assumptions (editable; not requirements)

| quantity | value | source | note |
|---|---|---|---|
| size_convention | 1/e2 diameter | convention: beam sizes stated without 'radius' or 'diameter' are read as 1/e2 diameters |  |
| tolerance_rel | 0.02 | offered default |  |
| kinds | keplerian, galilean | offered default |  |

## Catalogue and synthetic references

- lens focal lengths and clear apertures: synthetic reference library (not a vendor catalogue)

## Engine selection and method

- task: Gaussian beam expander
- engine: beam_expander (public-core)
- method: screen library pairs by afocal magnification, evaluate each by q-parameter propagation
- evaluations: 21 of budget 10000 (exhaustive)

## Constraint checks

| check | value | limit | limit origin | pass |
|---|---|---|---|---|
| output_diameter_error_pct | 0.00023887 % | <= 2 | assumption (tolerance) | PASS |
| max_clip_loss | 0.000686821 | <= 0.001 | engine default | PASS |

## Candidate comparison (ranked)

| rank | kind | f1_mm | f2_mm | spacing_mm | output_diameter_mm | diameter_error_pct | length_mm | max_clip_loss | feasible |
|---|---|---|---|---|---|---|---|---|---|
| 1 | galilean | -20 | 80 | 60 | 12 | 0.00023887 | 60 | 0.000686821 | True |
| 2 | galilean | -25 | 100 | 75 | 12 | 0.000373234 | 75 | 0.000686834 | True |
| 3 | galilean | -30 | 120 | 90 | 12.0001 | 0.000537457 | 90 | 0.00068685 | True |
| 4 | keplerian | 20 | 80 | 100 | 12.0001 | 0.000663526 | 100 | 0.000686863 | True |
| 5 | keplerian | 25 | 100 | 125 | 12.0001 | 0.00103676 | 125 | 0.0006869 | True |

## Calculated quantities (selected design)

| calculated quantity | value |
|---|---|
| f1_mm | -20 mm |
| f2_mm | 80 mm |
| lens_spacing_mm | 60 mm |
| magnification | 4 |
| output_diameter_mm | 12 mm |
| beam_diameter_at_L2_mm | 12 mm |
| output_waist_mm | 6 mm |
| input_rayleigh_range_mm | 6862.7 mm |

## Independent numerical verification

| independent check | detail | pass |
|---|---|---|
| output diameter: engine vs ABCD-matrix q transform | {"engine": 12.000028664404093, "independent": 12.000028664404093, "rel_diff": 0.0} | PASS |
| afocal condition /C/ of the two-lens matrix | {"value": 0.0} | PASS |
| geometric magnification /f2/f1/ vs diameter ratio | {"gaussian": 4.000009554801364, "geometric": 4.0, "rel_diff": 2.388700341082739e-06} | PASS |
| registered beam_expander engine selects the same pair | {"engine_pair": [-20.0, 80.0]} | PASS |

## Commercial verification

- not performed: no commercial application was launched or queried

## Model validity and limitations

- TEM00 Gaussian beam (M2 = 1)
- thin lenses, paraxial propagation
- lens focal lengths and apertures from a synthetic reference library, not a vendor catalogue

## References

- Kogelnik and Li, Appl. Opt. 5, 1550 (1966)

## Reproducibility

- package opticalagent 0.9.0
- spec digest 873821a58729008178a082f65acf0cccfc96a5fb30604067fe0695cdc2617973
- result digest 1552085198466971047988f305638ed88d9043f50c9c6818a694685bb6d938a2
- provider: deterministic; budget 10000
- re-run: python -m opticalagent.assistant replay <project folder>
