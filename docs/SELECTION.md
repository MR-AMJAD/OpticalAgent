# Component selection

`opticalagent.selection` answers a request for a beam expander with two lenses of a catalogue: it filters, calculates, checks,
ranks and explains. Every number comes from the component records and first-order optics; see the limits below.

```
python -m opticalagent.selection "Design a 4x beam expander at 1064 nm with a 2 mm input beam, minimum clipping, and a maximum optical length of 300 mm."
python -m opticalagent.selection --set wavelength_nm=1064 magnification=4 input_diameter_mm=2 configuration=galilean
python -m opticalagent.selection "4x expander at 1064 nm, 2 mm beam" --catalog my_components.json --json result.json --bom parts.csv
```

A worked example with synthetic and with real parts: [TUTORIAL_BEAM_EXPANDER.md](TUTORIAL_BEAM_EXPANDER.md).

The report and the bill of materials of the first command are in `examples/selection`. The page *Component selection* of the
application shows the same calculation ([APPLICATION.md](APPLICATION.md)). Exit codes: 0 result, 1 no pair found, 2 input error, 3 the request
leaves questions open.

```python
from opticalagent.components import Catalog
from opticalagent.selection import make_request, read_request, select, to_text

r = read_request("4x expander at 1064 nm, 2 mm beam")       # r["questions"] must be empty
result = select(Catalog.load(), make_request(**r["values"]))
print(to_text(result))
```

## Request

Required: wavelength, magnification (or output beam diameter), input beam diameter. A missing or unclear value becomes a question.
Defaults are listed in the result as assumptions:

| value | default |
|---|---|
| `m2` | 1 |
| `magnification_tolerance` | 0.05 (5 %) |
| `max_clipping` | 0.001 of the power, both lenses together |
| `max_length_mm` | no limit; measured between the outer lens surfaces |
| `configuration` | `any`, or `keplerian`, `galilean` |
| `objective` | `balanced`, or `clipping`, `length`, `magnification` |
| `weights` | 1 for each of the five ranking criteria |
| `allow_uncoated`, `require_tube` | false |
| `classes`, `manufacturer` | all real components that are loaded; the synthetic ones only when no others are loaded |
| `pulse_duration_fs`, `pulse_energy_uj` | not given |

## Sign conventions

Light travels to the right. f > 0 converges, f < 0 diverges. M = -f2/f1:

* Keplerian: f1 > 0, M < 0, inverted beam, real focus between the lenses, length about f1 + f2;
* Galilean: f1 < 0, M > 0, upright beam, no real focus, length about f2 - |f1|.

Beam sizes are 1/e^2 intensity diameters. The input beam has its waist at the first surface.

## Checks

| check | passes when |
|---|---|
| coating | the wavelength is inside the stated range, or at the line of a laser-line coating |
| focal length | it was recalculated from the glass, or the wavelength is inside the span of the stated design wavelengths |
| geometry | the air gap (sum of the back focal lengths) is positive |
| magnification, length | inside the limits |
| clipping | the summed loss exp(-2 a^2 / w^2) of a centred Gaussian beam at both clear apertures is below the limit |
| tube | only with `require_tube`: one tube holds both lenses |
| damage | only when wavelength and pulse duration of the stated test are similar to the request |
| verification | the independent calculation agrees within 1 % (catalogue radii are rounded) |

A check passes, fails or is unknown. A pair with an unknown check is `conditional` and is never recommended.

## Independent calculation

`verify.py` uses no formula of the engine. It traces two rays that represent the Gaussian beam through the lens surfaces (radii,
thickness, glass index) and compares magnification, beam sizes, the air gap for a collimated output, and clipping. For two plano
lenses it also traces exact rays and states the spherical aberration as a fraction of the diffraction angle. A lens without usable
surface data is placed from its stated focal lengths; the verdict is then `partial`.

## Ranking

The balanced score is a weighted sum of five penalties, 0 = best:

| criterion | penalty |
|---|---|
| `magnification` | magnification error / allowed error |
| `length` | length / length limit; without a limit, over the longest pair of the result |
| `clipping` | summed loss / clipping limit; 0 below one part per million |
| `aberration` | aberration angle of the exact edge ray / diffraction angle, at most 1; 0.5 when it is not known |
| `evidence` | share of the two focal lengths that were taken as stated and not recalculated |

The weights are 1 by default. Change them with `--weights length=3 evidence=0`, with `make_request(weights={...})`, or on the page. A weight
is a number from 0 to 100, at least one must be above 0, and criteria that are not named keep 1. Only the ratios matter. Weights and
objectives order the pairs that meet the requirements; they never admit or reject one. The score only compares pairs of one result.

An `objective` other than `balanced` sorts by that property first and uses the score for ties.

**Clipping losses below one part per million are treated as equal**, in the score and with the objective `clipping`: they are far below
reflection and alignment losses, which are not modelled. A pair chosen this way is not claimed to have the lowest clipping.
`ranking.clipping_equivalence` gives the threshold, the number of pairs below it and the pair with the lowest calculated loss.

Each pair has `score` with `penalties`, `contributions` (penalty times weight), `total`, and `basis` (the value and the limit behind every
penalty). Pairs with the same score are named.

## Result

`outcome`, `recommendation`, `accepted`, `conditional`, `rejected` (closest first, with reasons), `rejected_lenses`,
`nearest_other_magnifications`, `counts`, and `result_sha256`. The same catalogue and request in another order give the same digest.
Each pair holds `beam` (with a `profile` along the axis), `clipping`, `tolerances`, `mounting`, `damage`, `pulse`, `missing`,
`cautions`, `verification` and `compared_with_best`. `bill_of_materials` lists the parts of a pair with their sources, and
`bom_csv` writes them as CSV with the air gap and the digest of the result.

"No pair found" speaks about the loaded catalogue only.

## Not covered

* Aberration correction, wavefront quality and diffraction-limited performance. The spherical aberration of plano lenses on the axis is a
  comparison between pairs, not a statement about the wavefront.
* Suitability for short pulses. A coating range alone does not show it; dispersion, pulse duration and damage data are listed, and
  missing values are named.
* Ionisation at the internal focus of a Keplerian pair, thermal effects, reflections and ghosts, misalignment, stacked tubes,
  prices and availability.
* The focal shift of doublets and of glasses without a built-in dispersion formula.
