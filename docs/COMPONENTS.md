# Optical components

`opticalagent.components` describes lenses, lens pairs and mounting tubes in one vendor-independent form, checks the records,
imports tables, and calculates what a record supports. It selects nothing by itself; that is done by `opticalagent.selection`, see [SELECTION.md](SELECTION.md).

```
python -m opticalagent.components list
python -m opticalagent.components show syn:Synthetic/SYN-PCX-24-48-NIR
python -m opticalagent.components pair syn:Synthetic/SYN-PCV-24-48-NIR syn:Synthetic/SYN-PCX-24-192-NIR --wavelength-nm 1064
python -m opticalagent.components fit syn:Synthetic/SYN-PCX-24-48-NIR syn:Synthetic/SYN-TUBE-24-60
python -m opticalagent.components import examples/components/user_components.csv my_components.json
python -m opticalagent.components --catalog my_components.json list
```

## Three classes that never mix

| class | id starts with | who vouches for the values |
|---|---|---|
| `synthetic` | `syn:` | nobody; invented for demonstrations |
| `manufacturer_verified` | `mfr:` | read on the manufacturer's own page or datasheet, with address and date |
| `user_entered` | `usr:` | the user; not checked |

A file holds one class. Synthetic parts must have the manufacturer `Synthetic` and a part number that starts with `SYN-`, cannot
have a source address, and no other class may use those names. A verified record needs an https address on a host listed for that
manufacturer in the file. The program does not open the address: "verified" means that a person read the value there on that date.

**This package contains synthetic components only.** It contains no manufacturer data.

## Record

Identity (`record_class`, `kind`, `manufacturer`, `part_number`), `fields` and `provenance` (`confidence`, `sources`). Kinds:
`plano_convex`, `plano_concave`, `achromatic_doublet`, `beam_expander_pair`, `mounting_tube`. `FIELDS` in `schema.py` lists every
field with unit and meaning; `template KIND` prints them as a table header.

Every field has a status. An unknown value is recorded as unknown:

| status | meaning |
|---|---|
| `verified`, `user`, `synthetic` | value given by the source of its class |
| `derived` | follows from other values by the stated `rule` |
| `unknown` | not looked up, or not known |
| `not_published` | looked for in the source and not found there |
| `withheld` | the source shows it, but its terms do not allow copying |
| `not_applicable` | has no meaning for this component |

`bound` marks a limit: a clear aperture given as "more than 90 % of the diameter" is stored as `at_least`.

## Sign conventions

Light travels to the right and enters surface 1, the side meant for the collimated beam: the curved side of a plano lens, the
more strongly curved side of a doublet. Converging lenses have a positive focal length. A radius is positive when its centre
lies to the right. `"plane"` is a flat surface. The back focal length runs from the last surface to the rear focal point.

## Checks

Errors: wrong type or unit list, signs that do not fit the kind, clear aperture larger than the diameter, wrong number of surfaces
or glasses, a glass index outside 1.3 to 2.6 needed to reach the focal length, a status that its class may not use, a verified
value without a source, an edited file. Warnings: edge thickness or back focal length that does not fit the radius and thickness.

## Calculations

* `focal_length_at` recalculates a plano lens for another wavelength when its glass has a built-in dispersion formula (N-BK7 and
  fused silica). Everything else is returned as stated, with the reason.
* `lens_pair` gives the signed magnification -f2/f1, the thin-lens spacing, the air gap (sum of the back focal lengths, flat sides
  facing each other) and the length. For plano lenses with known radii a thick-lens matrix checks the result.
* `coating_at` tells whether a wavelength lies in the stated coating range. That says nothing about damage or short pulses.
* `check_lens` and `check_pair` compare lenses with a tube. A check passes, fails or is unknown; unknown is never a pass.
* `missing_for` lists what a record lacks for a purpose, for example `short_pulses`.
* `Catalog.select` returns `match`, `unknown` and `rejected` with reasons.

## Own and manufacturer data

Manufacturer pages are usually protected by law or by terms of use. Read the terms before you copy values, keep such a
catalogue on your own computer (`redistribution` `local_only`), and do not commit it. `export_public` refuses every component whose
file does not say that redistribution is permitted. No downloader is included on purpose.

`import` reads a CSV table, one row per component, always as user-entered. Cells hold plain numbers in the unit of the column name;
lists use semicolons; empty means unknown. A clear aperture stated as a lower limit is written `>=21.6`. Any cell that cannot be read exactly stops the import with its line number. After the import the
program names values that a beam expander needs and that are still unknown.

The workflow for manufacturer data, from an empty worksheet with part numbers and official links to a checked result, is part B of
[TUTORIAL_BEAM_EXPANDER.md](TUTORIAL_BEAM_EXPANDER.md).
