# Design report: Three-photon laser-scanning microscope

## Status

- FEASIBLE: every requirement is met and independent verification passed

## Request (verbatim)

- Design a three-photon microscope with a 1700 nm excitation wavelength, NA 0.95 water immersion objective and a minimum 300 µm scanning field.

## User requirements

| quantity | value | source | note |
|---|---|---|---|
| wavelength_nm | 1700 nm | stated: '1700 nm' |  |
| objective_NA | 0.95 | stated: 'NA 0.95' |  |
| immersion | water | stated: 'water' |  |
| min_fov_um | 300 um | stated: '300 µm' |  |

## Measured quantities supplied by the user

- none

## Assumptions (editable; not requirements)

| quantity | value | source | note |
|---|---|---|---|
| objective_magnification | 25 | offered default | synthetic water objective |
| tube_reference_mm | 210 mm | offered default |  |
| beam_diameter_galvo_mm | 5 mm | offered default |  |
| scan_half_angle_deg | 4 deg | offered default |  |
| galvo_separation_mm | 8 mm | offered default |  |
| fill_min | 0.8 | offered default |  |
| fill_max | 1.2 | offered default |  |
| polarization | x | offered default |  |

## Catalogue and synthetic references

- relay focal lengths: synthetic reference list; clear-aperture diameters 22 mm (f < 150 mm) or 45 mm

## Unit conversions and interpretations

- 300 um -> 0.3 mm (minimum full scan field)

## Engine selection and method

- task: Three-photon laser-scanning microscope
- engine: vector_focus + relay_search (public-core)
- method: vectorial Richards-Wolf focus of the selected pupil fill (1P/2P/3P widths) and enumerate scan/tube pairs of the synthetic relay lens list, first-order relay model with Gaussian aperture transmission; ranked by transmission, then pupil walk, then field
- evaluations: 47 of budget 9998 (exhaustive)

## Constraint checks

| check | value | limit | limit origin | pass |
|---|---|---|---|---|
| fov_full_um | 440.539 um | >= 300.0 | requirement | PASS |
| pupil_fill | 0.835422 | [0.8, 1.2] | assumption | PASS |

## Candidate comparison (ranked)

| rank | scan_lens_f_mm | tube_lens_f_mm | relay_magnification | transmission | pupil_walk_pct | fov_full_um | pupil_fill | pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 75 | 200 | 2.66667 | 0.932382 | 6.60929 | 440.539 | 0.835422 | True |
| 2 | 50 | 150 | 3 | 0.884265 | 7.43545 | 391.59 | 0.93985 | True |
| 3 | 60 | 200 | 3.33333 | 0.825499 | 8.26161 | 352.431 | 1.04428 | True |
| 4 | 75 | 250 | 3.33333 | 0.823242 | 8.26161 | 352.431 | 1.04428 | True |
| 5 | 40 | 125 | 3.125 | 0.805449 | 7.74526 | 375.927 | 0.97901 | True |

## Calculated quantities (selected design)

| calculated quantity | value |
|---|---|
| scan_lens_f_mm | 75 mm |
| tube_lens_f_mm | 200 mm |
| relay_magnification | 2.66667 |
| pupil_fill | 0.835422 |
| fov_full_um | 440.539 um |
| pupil_walk_pct | 6.60929 % |
| transmission_worst_corner | 0.932382 |
| psf_3P_fwhm_lateral_um | 0.677274 um |
| psf_3P_fwhm_axial_um | 2.41296 um |
| psf_1P_fwhm_lateral_um | 1.15783 um |
| immersion_index | 1.333 |
| pupil_fill_used_for_psf | 0.835422 |

## Independent numerical verification

| independent check | detail | pass |
|---|---|---|
| pupil fill: closed form vs engine | {"engine": 0.835421888053467, "independent": 0.835421888053467, "rel_diff": 0.0} | PASS |
| pupil walk %: closed form vs engine | {"engine": 6.609286270611553, "independent": 6.609286270611553, "rel_diff": 0.0} | PASS |
| scan field: paraxial chief-ray trace vs engine (tangent model) | {"engine": 440.5389152441156, "independent": 439.8229715025711, "rel_diff": 0.00162779979203602} | PASS |
| chief ray crosses the axis at the pupil (telecentric relay) | {"height_mm": 0.0} | PASS |
| 3P lateral FWHM converged (quadrature 48 vs 32) | {"q32": 0.6772743716687634, "q48": 0.6772743716687639, "rel_diff": 8.196257462759397e-16} | PASS |
| 3P PSF narrower than 1P PSF (lateral and axial) | {} | PASS |
| 1P lateral FWHM within 0.8-1.6 x scalar uniform-pupil reference 0.514 lambda/NA | {"ratio": 1.257675242764776} | PASS |

## Commercial verification

- not performed: no commercial application was launched or queried

## Model validity and limitations

- first-order thin-lens 4f scan relay
- independent-aperture Gaussian transmission estimate
- relay lenses from a synthetic reference list (22 mm or 45 mm clear-aperture diameter)
- no aberrations or coating losses
- ideal aplanatic objective, homogeneous immersion medium
- immersion index 1.333 (literature value; dispersion at 1700 nm not modelled)

## References

- Negrean and Mansvelder, Biomed. Opt. Express 5, 1588 (2014)
- Richards and Wolf, Proc. R. Soc. A 253, 358 (1959)
- Horton et al., Nat. Photonics 7, 205 (2013)

## Reproducibility

- package opticalagent 0.9.0
- spec digest 6b5da01a28a05a83b409e66b4745c786c4d7170a55d865e3177f9ca63f4e9b44
- result digest de799f671696d8acc2cc10a7a4482b070ba70b5705ccf53411254263fcea01e7
- provider: deterministic; budget 10000
- re-run: python -m opticalagent.assistant replay <project folder>
