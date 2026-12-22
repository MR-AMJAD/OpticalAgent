# Design report: Lens cell

## Status

- FEASIBLE: every requirement is met and independent verification passed

## Request (verbatim)

- Design a lens cell for a 25.4 mm reference lens.

## User requirements

| quantity | value | source | note |
|---|---|---|---|
| lens_diameter_mm | 25.4 mm | stated: '25.4 mm' |  |

## Measured quantities supplied by the user

- none

## Assumptions (editable; not requirements)

| quantity | value | source | note |
|---|---|---|---|
| lens_edge_thickness_mm | 4 mm | offered default |  |
| wall_mm | 2.5 mm | offered default |  |
| seat_lip_mm | 1 mm | offered default |  |
| radial_clearance_mm | 0.05 mm | offered default |  |
| material | aluminium | offered default |  |

## Catalogue and synthetic references

- none

## Engine selection and method

- task: Lens cell
- engine: lens_cell (public-core)
- method: parametric solid of revolution (Pappus volume), single candidate
- evaluations: 1 of budget 10000 (exhaustive)

## Constraint checks

| check | value | limit | limit origin | pass |
|---|---|---|---|---|
| wall_under_thread_mm | 1.9 mm | >= 1 | engine default | PASS |

## Candidate comparison (ranked)

| rank | bore_diameter_mm | clear_aperture_diameter_mm | outer_diameter_mm | length_mm | mass_g | valid |
|---|---|---|---|---|---|---|
| 1 | 25.5 | 23.4 | 30.5 | 10 | 5.8418 | True |

## Calculated quantities (selected design)

| calculated quantity | value |
|---|---|
| bore_diameter_mm | 25.5 mm |
| clear_aperture_diameter_mm | 23.4 mm |
| outer_diameter_mm | 30.5 mm |
| length_mm | 10 mm |
| volume_mm3 | 2163.63 mm3 |
| mass_g | 5.8418 g |

## Independent numerical verification

| independent check | detail | pass |
|---|---|---|
| volume: Pappus (analytic) vs raster integration | {"analytic_mm3": 2163.6305684905583, "raster_mm3": 2164.260041556577, "rel_diff": 0.00029093370891776846} | PASS |
| outer diameter = lens + 2 (clearance + wall) | {"engine": 30.5, "independent": 30.5} | PASS |
| engine wrapper and direct model agree (default clearance, aluminium) | {} | PASS |

## Commercial verification

- not performed: no commercial application was launched or queried

## Model validity and limitations

- solid of revolution; retaining-ring thread modelled as a plain counterbore
- no stress, thermal or deformation analysis

## References

- Yoder, Opto-Mechanical Systems Design, 4th ed., CRC Press (2015)

## Reproducibility

- package opticalagent 0.9.0
- spec digest 88ecf0e13c59f40d2e199ea80954d6505c258ac15a2c4fbb7a9484a439c3e16a
- result digest d822e05c2cdcb935dda1764ec9104532b8f1b9a4ba53481ada4e02980fd1e16e
- provider: deterministic; budget 10000
- re-run: python -m opticalagent.assistant replay <project folder>
