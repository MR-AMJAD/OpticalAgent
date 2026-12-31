# Coupled optical and mechanical assemblies

`opticalagent.coupled` describes lenses, beam and mechanical parts in one configuration. The mechanical contacts decide where the lenses are, the
optics are calculated at exactly these positions, and the checks and the drawing use the same result. Simulation only; all examples are invented.

![Section of a Keplerian expander with two lens cells, spacer, adjuster and beam, with the air gap longer than the spacer](images/coupled_keplerian_4x_cells.svg)

```
python -m opticalagent.coupled examples
python -m opticalagent.coupled evaluate keplerian_4x_cells
python -m opticalagent.coupled evaluate my_assembly.json --out my_result
python -m opticalagent.coupled schema
```

`--out` writes `config.json`, `result.json` and `assembly.svg` to a new folder, `--step` also a STEP file when CadQuery is installed. The exit code is
0 for feasible, 1 for infeasible, 2 for undetermined and 3 for a configuration that cannot be used.

```python
from opticalagent.coupled import adjusted, evaluate, example

result = evaluate(example("galilean_4x_barrel"))
print(result["status"], result["quantities"]["air_gap_L1_L2_mm"]["value"])
focused = evaluate(adjusted(example("galilean_4x_barrel")))
print(focused["optics"]["system"]["beam_size_ratio"])
```

[Trade-offs between optical and mechanical design](OPTIMIZE.md) searches lenses, spacings and parts of such a configuration.
[Robust design](ROBUST.md) simulates manufactured assemblies of it.

## Conventions

* Lengths in mm, wavelengths in nm, angles in mrad. Apertures and mechanical sizes are diameters, beam sizes are 1/e² intensity diameters.
* Light travels along +z. z = 0 is **datum A**, the front face of the housing, or of the first part when there is no housing.
* A radius is positive when its centre lies to the right of the surface. A flat surface is `"plane"`.
* `reversed: true` turns a lens around: the order of the surfaces is reversed and every radius changes its sign.
* `null` means *not known*. It is accepted everywhere, listed under `missing`, and never replaced by a default.

## Lengths that are not the same

Every entry of `quantities` names the two planes it is measured between.

| quantity | from | to |
|---|---|---|
| centre thickness | front vertex of a lens | its rear vertex |
| air gap | rear vertex of a lens | front vertex of the next lens |
| spacer length | front face of the spacer | its rear face |
| effective focal length | rear principal plane | rear focal point |
| back focal length | last vertex | rear focal point |
| optical track length | first vertex | rear focal point |
| vertex length | first vertex | last vertex |
| optical path | first vertex | last vertex, distance times index |
| mechanical envelope length | foremost point of any part | rearmost point of any part |

A focal length and principal planes are not given for an assembly that is afocal for its beam: the convergence caused by the remaining power (beam
radius times power) is then below the diffraction divergence of the beam.

![Section of a focusing lens behind a stop with effective focal length, back focal length and optical track length as separate dimensions](images/coupled_focusing_with_stop.svg)

## Parts

| type | meaning |
|---|---|
| `housing` | barrel with a front wall (seat of the stack), a bore and a thread at the rear |
| `cell` | holder for one lens: shoulder at the front or rear, bore, thread and its own retaining ring; one cell may be adjustable sideways |
| `lens` | a lens directly in the bore of the housing |
| `spacer` | ring with a fixed length |
| `adjuster` | ring with a length that can be set within a travel; the axial compensator |
| `stop` | plate with the aperture stop |
| `ring` | retaining ring that closes the stack |

Every part states the origin of its sizes: `synthetic_demonstration`, `user_entered` or `manufacturer_specification` with its document. A lens comes from
the [component catalogue](COMPONENTS.md) or is given by its surfaces. `python -m opticalagent.coupled schema` prints the JSON Schema of a configuration;
a copy is in `examples/coupled/schema.json`.

![Section of a Galilean expander with both lenses in one barrel; the concave lens touches the seat with its edge](images/coupled_galilean_4x_barrel.svg)

## Mathematics

**Surfaces.** The height of a sphere of radius R over its vertex plane is s(r) = R − sign(R) √(R² − r²). A lens with centre thickness t, radii R₁, R₂ and
diameter 2h has the edge thickness t − s₁(h) + s₂(h) and the volume π h² · edge + V₁ − V₂, where V = ± π s (3h² + s²)/6 is the cap of a surface with the sign
of its radius.

**Contact.** A part is moved along +z until its front face touches the part before it: the shift is the maximum over the common annulus
[r₁, r₂] of z_before(r) − z_after(r). For flat and spherical faces this difference is monotonic in r, so the maximum lies at r₁ or r₂. A convex surface
touches the inner edge of a ring, a concave one the outer edge or the edge of the lens. The vertex is therefore displaced from the contact plane by s(r), and
**the air gap differs from the spacer length**. Example: two surfaces of 25 mm radius against a 20 mm spacer with a 14 mm opening. s(7 mm) = 25 − √(625 − 49)
= 1 mm on both sides, so the air gap is 18 mm.

**First-order optics.** Ray vector (y, u) with the real slope u. Refraction: [[1, 0], [−(n₂ − n₁)/(R n₂), n₁/n₂]]; distance: [[1, d], [0, 1]]. With
M = [[A, B], [C, D]] between the vertices in air: f = −1/C, back focal length −A/C, front focal length D/C, principal planes (D − 1)/C from the first and
(1 − A)/C from the last vertex.

**Beam.** q′ = (A q + B)/(C q + D) with the same matrices; inside glass the wavelength is λ/n. The waist lies at −Re q, the Rayleigh range is Im q.

**Displaced lenses.** A surface with lateral offset δ and tilt θ changes the slope to u₂ = (n₁/n₂) u₁ + (1 − n₁/n₂) θ − (n₂ − n₁)(y − δ)/(R n₂). A decentred lens turns
the beam by δ/f; a tilted plate of thickness t shifts it by t θ (1 − 1/n). The same equations hold in the second plane with `decenter_y_mm`, `tilt_y_mrad`, `offset_y_mm` and `angle_y_mrad`.

**Lateral adjustment.** One cell may state `lateral_travel_mm`. The slope of the outgoing beam is linear in the displacement of its lens, so `required_lateral` solves for the displacement
that makes the beam leave parallel to the axis, in both planes.

**Clipping.** A circular opening of radius a removes exp(−2a²/w²) of a centred Gaussian beam; for an offset beam the integral over the opening is calculated.
Diffraction at one opening changes the beam at the next, which is neglected. The loss of the assembly lies between the largest single loss and the sum. A limit
between the two gives `unknown`.

**Adjustment.** `collimated_output` asks for C = 0, `focus_at` for a parallel ray that crosses the axis in a given plane. As functions of the adjuster length these
conditions are polynomials of degree one and at most two, so three evaluations give the exact solution. `evaluate` reports the required setting and never
applies it; `adjusted` returns the changed configuration.

**Clearances.** All parts are solids of revolution. The smallest distance of two coaxial parts equals the smallest distance of their (r, z) profiles. Lens faces
have 48 chords there; positions and volumes use the exact sphere.

## Checks

Each check is `pass`, `fail`, `unknown` or `not_requested`, with value, limit and margin. The assembly is `feasible` when no check fails and none is unknown.

| group | checks |
|---|---|
| lens | edge and centre thickness; radial clearance, nominal and with the largest lens; length of the edge in the plain bore |
| seat and ring | width of the contact with the lens pushed to one side; contact outside the clear aperture; ring reaches the lens before its thread ends; thread engagement; thread names |
| parts | clearance in the housing, overlap of any two parts, distance between lenses and parts that must not touch, lens to lens gap on the axis and at the edge |
| envelope | length and diameter |
| beam | smallest aperture ratio, power lost at the apertures |
| adjustment | setting inside the travel, required setting reachable, present setting close enough |
| mount | a cell can name a catalogue mount; the lens record is then compared with it |

Two lenses with the same diameter are not interchangeable. In the example `same_diameter_misfit` the exchanged lens fits the bore, but its thicker edge pushes the
retaining ring out of its thread.

## Limits of the model

* First order and Gaussian beams: no aberrations, no diffraction at the apertures, no coatings or absorption.
* Coaxial rigid parts with sharp corners and square faces. No chamfers, preload, stress, friction, temperature or thread standards.
* Decentre and tilt of a lens change the beam centre, not the clearances. A stated decentre is compared with the play; a stated tilt is not.
* There are two compensators: an axial distance, and one cell with `lateral_travel_mm`. The check `lateral_travel_room` compares the travel with the clearance in the housing; the mechanism itself is not designed.
* Tolerances are stored and checked here; [Robust design](ROBUST.md) samples them.

## Verification

`tests/test_coupled.py` holds cases worked out by hand (the arithmetic is in the comments), comparisons with the sequential ray trace, a brute-force search
for the contacts, and a comparison with CadQuery solids with true spherical faces. No commercial program and no measurement has been compared.
