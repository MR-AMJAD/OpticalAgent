# Tutorial: a 4x beam expander at 1064 nm

> Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm.

This tutorial solves the request twice:

| | part A | part B |
|---|---|---|
| components | **synthetic**, invented, included in this repository | **real Thorlabs parts**, values entered by you |
| network | not needed | needed to read the product pages |
| label in every result | `Synthetic demonstration component`, id `syn:` | `User-entered component`, id `usr:` |
| can be bought | no | yes |

The two classes are never compared in one result. This repository contains no manufacturer specifications, lens files or drawings:
only part numbers and links to the official pages. Thorlabs is the only manufacturer covered so far. This project has no connection
with Thorlabs, and naming a part is not an endorsement by either side.

Everything here is a first-order calculation. No expander was built or measured.

## Part A: offline, with synthetic components

Install the packages ([INSTALL.md](INSTALL.md)), open a terminal in the `OpticalAgent` folder and run:

```
python examples/tutorial/beam_expander_tutorial.py my_tutorial
```

The new folder `my_tutorial` holds the report, the comparison, four figures and the bill of materials. The same files are stored in
`examples/tutorial/synthetic`, and a test compares them. For the report alone:

```
python -m opticalagent.selection "Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm."
```

In the application, open *Component selection*, paste the sentence and press *Read and select*.

### Galilean or Keplerian

With focal lengths f1 and f2 the magnification is M = -f2/f1. A negative first lens gives an upright beam and no focus (Galilean); a
positive one gives an inverted beam and a real focus between the lenses (Keplerian).

| quantity | Galilean | Keplerian |
| --- | --- | --- |
| lenses | SYN-PCV-24-48-NIR + SYN-PCX-24-192-L1064 | SYN-PCX-24-48-NIR + SYN-PCX-24-192-L1064 |
| rank | 1 | 4 |
| signed magnification | +4.000 | -4.000 |
| air gap (mm) | 140.2 | 234.8 |
| length (mm) | 145.9 | 242.7 |
| output beam (mm) | 8.00 | 8.00 |
| output half divergence (mrad) | 0.085 | 0.085 |
| internal focus (um) | none | 33 |
| clipping, both lenses | 4.7e-07 | 4.7e-07 |
| edge ray / diffraction angle | 0.09 | 0.15 |
| magnification with tolerances | 3.92 to 4.08 | 3.92 to 4.08 |
| one tube for both | SYN-TUBE-24-260 | SYN-TUBE-24-260 |
| ranking score | 0.577 | 0.960 |

Both meet the request. The Galilean pair is shorter by about 2|f1| and has no focus, which matters for strong pulses. The Keplerian pair
allows a pinhole at the focus for spatial filtering. If you need one type, write "Galilean" or "Keplerian" in the request.

### Optical layout

![Galilean layout with synthetic lenses](../examples/tutorial/synthetic/layout_galilean.svg)

![Keplerian layout with synthetic lenses](../examples/tutorial/synthetic/layout_keplerian.svg)

*Beam: 1/e² radius. Short black bars: clear apertures. The heights are enlarged. The flat sides face each other, so the curved sides face the
collimated beams; this keeps spherical aberration low.*

### Gaussian propagation

![Beam diameter along the axis](../examples/tutorial/synthetic/beam_diameter.svg)

Values you can check by hand, with w = 1 mm and λ = 1064 nm:

| quantity | formula | value |
|---|---|---|
| Rayleigh range of the input beam | πw²/λ | 2.95 m, long compared with the expander, so ray optics is a good first estimate |
| output beam diameter | 4 × 2 mm | 8 mm |
| output half divergence | λ/(π · 4 mm) | 0.085 mrad, a quarter of the input value |
| focus diameter in the Keplerian pair | 2 λ f1/(πw), f1 = 48 mm | 33 µm |
| lens spacing for thin lenses | f1 + f2 = -48 mm + 192 mm | 144 mm |

The program propagates the complex beam parameter through both lenses with their principal planes. A second calculation traces two rays
through the lens surfaces. A pair on which the two disagree by more than 1 % is rejected.

### Clipping estimate

A centred Gaussian beam loses exp(-2a²/w²) at a circular aperture of radius a. At the second lens w = 4 mm and a = 10.8 mm, so the loss is
exp(-14.6) = 4.7e-7.

| aperture diameter / beam diameter | loss |
|---|---|
| 1.5 | 1.1 % |
| 1.86 | 0.1 %, the default limit |
| 2.63 | one part per million |

**Losses below one part per million count as equal in the ranking.** Reflections, dust and a small decentration cost far more than that,
and they are not modelled. The recommended pair is therefore *not* claimed to have the lowest clipping. The report names the pair with the
lowest calculated loss: here one with a larger second lens, 5.7e-15, on rank 3.

### Focal-length assumptions

* A catalogue focal length belongs to a design wavelength, often 587.6 nm. From there to 1064 nm the focal length of an N-BK7 lens grows by
  about 2 %. The program recalculates plano lenses of N-BK7 and fused silica from the glass index.
* If both lenses are made of the same glass, the magnification stays the same and the air gap changes.
* For doublets and other glasses the stated value is used and marked as stated. This is what the criterion *evidence* counts.
* With the stated tolerances (1 % for these synthetic lenses) the magnification lies between 3.92 and 4.08, and the air gap needs ±2.4 mm of
  adjustment.

### Mechanical limitations

* The program tests whether **one** tube holds both lenses: diameter, thread depth, length and free aperture.
* Stacked tubes, spacers, adapters, focusing mounts, retaining-ring positions and stress on the lens are not evaluated.
* The air gap must be adjustable. Set it with a collimation test, not with a ruler.
* Decentration and tilt between the lenses are not part of the selection.

### The five ranking factors

Every pair that meets all requirements gets five penalties. 0 is best.

| criterion | compares | a penalty of 1 means |
|---|---|---|
| magnification | magnification error | the allowed error (5 %) |
| length | length between the outer surfaces | the length limit (300 mm) |
| clipping | summed loss of both lenses | the clipping limit (0.1 %); below one part per million the penalty is 0 |
| aberration | angle of the exact edge ray | the diffraction angle or more; 0.5 when it is not known |
| evidence | focal lengths taken as stated | both taken as stated |

![Weighted penalties of the first eight pairs](../examples/tutorial/synthetic/ranking.svg)

*The segments add up to the score. Pairs 7 and 8 contain a doublet: their aberration is not known and one focal length is taken as stated.*

The weights are equal by default. Equal weights are a neutral start, not a physical law. Choose your own when one property matters more:

```
python -m opticalagent.selection "4x expander at 1064 nm, 2 mm beam, at most 300 mm long" --weights length=3 evidence=0
python -m opticalagent.selection "4x expander at 1064 nm, 2 mm beam, at most 300 mm long" --set objective=length
```

A weight is a number from 0 to 100, and at least one must be above 0. Names that do not exist, negative numbers and text are refused. In
the application the weights are under *Ranking weights*. **Weights only order pairs: they never admit a pair that misses a requirement.**

### Bill of materials

| role | part | quantity |
|---|---|---|
| input lens | SYN-PCV-24-48-NIR | 1 |
| output lens | SYN-PCX-24-192-L1064 | 1 |
| tube | SYN-TUBE-24-260 | 1 |

[The CSV file](../examples/tutorial/synthetic/bill_of_materials.csv) also has the class, focal length, air gap and result digest. These parts are invented and cannot be bought.

## Part B: with real Thorlabs parts

You read the specifications on the manufacturer's pages, enter them in a table, and import the table. The program opens no web page.

**1. Copy the worksheet.** [commercial_parts_worksheet.csv](../examples/tutorial/commercial_parts_worksheet.csv) lists six parts. All specification cells
are empty on purpose.

| part | kind | role | official page |
|---|---|---|---|
| LC1715-C | plano-concave | input lens, Galilean | [N-BK7 plano-concave lenses, 1050 to 1700 nm coating](https://www.thorlabs.com/n-bk7-plano-concave-lenses-ar-coating-1050---1700-nm) |
| LA1131-C, LA1951-C | plano-convex | input lenses, Keplerian | [N-BK7 plano-convex lenses, 1050 to 1700 nm coating](https://www.thorlabs.com/n-bk7-plano-convex-lenses-ar-coating-1050---1700-nm) |
| LA1708-C, LA1509-C | plano-convex | output lenses | the same page |
| SM1L40 | tube | mounting | [1 inch lens tubes](https://www.thorlabs.com/1-inch-lens-tubes) |

```
copy examples\tutorial\commercial_parts_worksheet.csv my_worksheet.csv
```

(`cp` with forward slashes on Linux and macOS.)

**2. Fill in the values.** Read the manufacturer's terms of use first. Then open `my_worksheet.csv` in a text editor or spreadsheet and enter,
for every part, the date in `retrieved` as `YYYY-MM-DD` and:

| column | what to enter |
|---|---|
| `efl_mm`, `bfl_mm` | effective and back focal length; **negative for the plano-concave lens** |
| `diameter_mm`, `center_thickness_mm`, `edge_thickness_mm` | plain numbers in mm |
| `clear_aperture_mm` | the diameter. If the page gives a lower limit such as "more than 90 % of the diameter", calculate it and write `>=` in front, for example `>=21.6` |
| `radii_mm` | curved side first: `30.4;plane` for a convex lens, `-30.4;plane` for a concave one |
| `glasses` | `N-BK7` |
| `design_wavelengths_nm` | the wavelength for which the focal length is stated |
| `coating_type`, `coating_range_nm` | `broadband`, and for example `950;1250` |
| `efl_tolerance_rel` | the tolerance as a fraction: `0.01` for 1 % |
| `damage_threshold` | `fluence_j_cm2=2;wavelength_nm=1064;pulse_ns=8;rate_hz=20`, with the conditions of the test |
| `gdd_fs2` | leave it empty, or write `not_published` when you looked and did not find it |
| `accepts_diameter_mm`, `thread_depth_mm`, `length_mm` | tube only |

The numbers in this table are invented examples of the format. An empty cell means unknown; do not estimate.

**3. Import, then calculate.**

```
python -m opticalagent.components import my_worksheet.csv my_parts.json --name "My Thorlabs parts"
python examples/tutorial/beam_expander_tutorial.py my_commercial_result --catalog my_parts.json
```

The import stops with the line number if a cell cannot be read, a sign does not fit the lens type or the date is missing. It names
important values that are still unknown. To use the parts in the application: `opticalagent-gui --open --catalog my_parts.json`.

**4. Compare with the expected result.** With the values shown on those pages on 2026-12-22:

| | Galilean, recommended | Keplerian |
|---|---|---|
| lenses | LC1715-C + LA1708-C | LA1131-C + LA1708-C |
| magnification | about +3.99 | about -4.00 |
| length between the outer surfaces | about 154 mm | about 257 mm |
| output beam | about 8.0 mm | about 8.0 mm |
| internal focus | none | about 34 µm |
| clipping | below one part per million | below one part per million |
| pairs that meet the request | 3, with LA1951-C + LA1509-C as the third | |

The recommended pair has the lowest weighted sum of penalties at equal weights. It does **not** have the lowest calculated clipping: the
third pair clips slightly less, and all three are below the threshold. A different result usually means a missing minus sign, a wrong design
wavelength or a changed product page.

### Bill of materials

| role | part | quantity | source |
|---|---|---|---|
| input lens | Thorlabs LC1715-C | 1 | plano-concave page above |
| output lens | Thorlabs LA1708-C | 1 | plano-convex page above |
| mount | **open** | | the SM1L40 tube alone does not hold this pair; stacked tubes or an adjustable mount must be designed separately |

### Information that is still missing

* **Group delay dispersion:** not found on the lens pages. Suitability for short pulses is not assessed.
* **Damage at 1064 nm for your pulse:** a stated threshold applies only to the wavelength and pulse duration of its test. The program compares
  it only when both are similar.
* **Mounting:** the clear aperture of the tube and the largest lens thickness it holds were not found on the tube page.
* **Wavefront quality of the pair, ghost reflections, price and stock:** not evaluated.

Ask the manufacturer before you rely on any of these.

### Keep your data local

A file made by `import` is marked as not cleared for redistribution. Results made from it say that they are for local use, and
`export_public` refuses the records. `.gitignore` excludes `my_*` files and folders, so they are not committed by accident.

## References

* Gaussian beams and ray matrices: H. Kogelnik and T. Li, Appl. Opt. 5, 1550 (1966). [doi:10.1364/AO.5.001550](https://doi.org/10.1364/AO.5.001550)
* Aperture loss and beam parameters: A. E. Siegman, *Lasers* (University Science Books, 1986). ISBN 978-0-935702-11-8
* Record format and import rules: [COMPONENTS.md](COMPONENTS.md). Checks and ranking: [SELECTION.md](SELECTION.md).
* Component data: the official pages linked in part B, read on 2026-12-22. No values are copied here.
