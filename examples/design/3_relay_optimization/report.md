# Design report: Microscope scan relay optimisation

## Status

- FEASIBLE: every requirement is met and independent verification passed

## Request (verbatim)

- Optimize a microscope relay for at least 75% transmission while limiting pupil walk to 10%.

## User requirements

| quantity | value | source | note |
|---|---|---|---|
| min_transmission | 0.75 | stated: '75%' |  |
| max_walk_pct | 10 % | stated: '10%' |  |

## Measured quantities supplied by the user

- none

## Assumptions (editable; not requirements)

| quantity | value | source | note |
|---|---|---|---|
| objective_NA | 0.95 | offered default |  |
| objective_magnification | 25 | offered default |  |
| tube_reference_mm | 210 mm | offered default |  |
| beam_diameter_galvo_mm | 5 mm | offered default |  |
| scan_half_angle_deg | 2.5 deg | offered default |  |
| galvo_separation_mm | 8 mm | offered default |  |
| fill_min | 0.8 | offered default |  |
| fill_max | 1.2 | offered default |  |

## Catalogue and synthetic references

- relay focal lengths: synthetic reference list; clear-aperture diameters 22 mm (f < 150 mm) or 45 mm

## Engine selection and method

- task: Microscope scan relay optimisation
- engine: relay_search (public-core)
- method: enumerate scan/tube pairs of the synthetic relay lens list, first-order relay model with Gaussian aperture transmission; ranked by transmission, then pupil walk, then field
- evaluations: 45 of budget 10000 (exhaustive)

## Constraint checks

| check | value | limit | limit origin | pass |
|---|---|---|---|---|
| transmission | 0.939853 | >= 0.75 | requirement | PASS |
| pupil_walk_pct | 4.12671 % | <= 10.0 | requirement | PASS |
| pupil_fill | 0.835422 | [0.8, 1.2] | assumption | PASS |

## Candidate comparison (ranked)

| rank | scan_lens_f_mm | tube_lens_f_mm | relay_magnification | transmission | pupil_walk_pct | fov_full_um | pupil_fill | pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 75 | 200 | 2.66667 | 0.939853 | 4.12671 | 275.064 | 0.835422 | True |
| 2 | 50 | 150 | 3 | 0.891487 | 4.64255 | 244.501 | 0.93985 | True |
| 3 | 100 | 300 | 3 | 0.891407 | 4.64255 | 244.501 | 0.93985 | True |
| 4 | 40 | 125 | 3.125 | 0.839979 | 4.83599 | 234.721 | 0.97901 | True |
| 5 | 60 | 200 | 3.33333 | 0.834504 | 5.15839 | 220.051 | 1.04428 | True |

## Calculated quantities (selected design)

| calculated quantity | value |
|---|---|
| scan_lens_f_mm | 75 mm |
| tube_lens_f_mm | 200 mm |
| relay_magnification | 2.66667 |
| pupil_fill | 0.835422 |
| fov_full_um | 275.064 um |
| pupil_walk_pct | 4.12671 % |
| transmission_worst_corner | 0.939853 |

## Independent numerical verification

| independent check | detail | pass |
|---|---|---|
| pupil fill: closed form vs engine | {"engine": 0.835421888053467, "independent": 0.835421888053467, "rel_diff": 0.0} | PASS |
| pupil walk %: closed form vs engine | {"engine": 4.1267099486860594, "independent": 4.126709948686059, "rel_diff": 2.1522676193487273e-16} | PASS |
| scan field: paraxial chief-ray trace vs engine (tangent model) | {"engine": 275.063940323626, "independent": 274.8893571891069, "rel_diff": 0.0006351032877531038} | PASS |
| chief ray crosses the axis at the pupil (telecentric relay) | {"height_mm": 0.0} | PASS |

## Commercial verification

- not performed: no commercial application was launched or queried

## Model validity and limitations

- first-order thin-lens 4f scan relay
- independent-aperture Gaussian transmission estimate
- relay lenses from a synthetic reference list (22 mm or 45 mm clear-aperture diameter)
- no aberrations or coating losses

## References

- Negrean and Mansvelder, Biomed. Opt. Express 5, 1588 (2014)

## Reproducibility

- package opticalagent 0.9.0
- spec digest 35264b4d73d89a553ed663f702a6bd1caa7d20c7ab3ed16e390e934f15541e74
- result digest 1e314158ce02d46820a738e67364eca167219fa3b7c265f9e3b58bc591e48fe7
- provider: deterministic; budget 10000
- re-run: python -m opticalagent.assistant replay <project folder>
