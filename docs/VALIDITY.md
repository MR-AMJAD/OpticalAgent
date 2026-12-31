# Model validity

| engine / module | valid for | not modelled |
|---|---|---|
| `opticalagent_core.gaussian`, `beam_expander` | TEM00 beams with optional M^2, thin ideal lenses in air | lens thickness and aberrations; diffraction after clipping (clip losses are isolated estimates, reliable below about 1e-2) |
| `optics.raytrace` | spherical surfaces, homogeneous isotropic media, single wavelength per trace | aspheres, dispersion models, polarisation, coatings |
| `optics.system` | centred spherical systems, one wavelength, rays aimed at the stop; spots are geometric | diffraction, dispersion, vignetting by mounts other than the entered semi-apertures |
| `threephotonsim.vectorial` | ideal aplanatic objective, homogeneous immersion medium, Debye approximation (Fresnel number >> 1) | refractive-index mismatch layers, objective transmission apodisation beyond sqrt(cos), scattering |
| `wavefrontlab.ao` | scalar Fourier-optics focus, modal corrector in the same Zernike basis, Poisson shot noise | detector read noise, sample motion, corrector influence functions, vectorial effects |
| `wavefrontlab.slm` | synthetic phase response and four-step interferometry | pixel crosstalk (fringing field), spatial non-uniformity, temperature drift |
| `microscope.scanning` | first-order thin-lens scan relay; collimated Gaussian beams; worst scan corner; the power of a displaced beam inside a circular aperture is integrated exactly (version 0.6; before, a coarse grid was wrong by up to 0.16 for beams much smaller than the aperture) | correlated clipping between apertures, diffraction between apertures, lens aberrations, galvo mirror outlines |
| `diagnosis` | the models of the engines it calls; the listed causes, at most three at once | causes outside those models; a cause is supported by recalculation, not by a measurement; a real fault that shows only in contradictory requirements stays unresolved |
| `redesign` | the models of the engines it calls; the stated bounds and catalogues | everything those engines do not model; `unresolved` is not a proof that no solution exists; margins are nominal, not manufacturing robustness |
| `components` | stated values of single components; first-order pairs of plano lenses and doublets; dispersion of N-BK7 and fused silica | aberrations, wavefront quality, focal shift of doublets and other glasses, damage, dispersion of short pulses, tube tolerances and thread play |
| `selection` | two-lens beam expanders from catalogue records: first-order layout, centred Gaussian beam, clipping at both clear apertures; checked by a second calculation | aberration correction, wavefront quality, short-pulse suitability, ionisation at an internal focus, misalignment, stacked tubes, prices |
| `coupled` | coaxial rigid parts placed by their contacts; first-order optics and Gaussian beams at these positions; power lost at centred or offset circular openings | aberrations, diffraction at the apertures, chamfers, preload, stress, friction, temperature, thread standards; clearances of tilted or decentred lenses |
| `optimize` | the model of `coupled`; first-order relay and scan figures; spherical aberration on the axis from exact rays; independent stated tolerances with axial readjustment | coma, astigmatism, field curvature, colour, tilt and lateral adjustment, correlated errors, prices; `unresolved` is no proof that no design exists, and `infeasible` holds for the offered parts and limits only |
| `robust` | the model of `coupled` in two transverse planes; stated distributions and shared causes; axial and lateral adjustment; exact binomial bounds for the random error of the simulation | whether the assumed distributions are true, aberration of displaced lenses, clearances of tilted or displaced parts, temperature, stress, prices; a yield is a model value and no manufacturing data |
| `optomechanicaldesigner.montecarlo` | any deterministic model; independent parameter distributions | correlated manufacturing errors unless the model introduces them |
| `optomechanicaldesigner.assembly` | coaxial cells, rings, spacers and tube; clearances between calculated profiles; lenses as equi-curved envelopes | threads, assembly process, stress, thermal effects |
| `optomechanicaldesigner.lenscell` | straight-edged solids of revolution; thread as plain counterbore | thread form, stress, thermal effects |

Demonstration limits of the scanning-microscope examples (default inputs, not recommendations):

* minimum transmission 75 %: a centred Gaussian beam with 1/e2 diameter F times the aperture passes 1 - exp(-2/F^2), which is
  75.1 % at the largest demonstrated pupil fill, F = 1.2;
* maximum pupil walk 10 % of the back-aperture diameter: a beam with F = 1 displaced by that much loses 2.5 % of its
  transmitted power (86.5 % becomes 84.3 %).

Both follow from the model above. Replace them with the limits of your own instrument.

## Synthetic reference microscope

The default microscope, the scan relay examples and the tolerance examples use one invented instrument. It was chosen for a clear
demonstration. It describes no existing instrument, contains no measured value, and its objective is a set of numbers, not a product.

| input | value | reason |
|---|---|---|
| scan lens, tube lens | 75 mm, 225 mm | relay magnification 3; the 4f relay is 600 mm long |
| beam at the scanner | 5 mm (1/e2) | 15 mm at the objective |
| optical scan half-angle | 2.5° per axis | 0.83° at the objective |
| objective | 25x, NA 0.95 | chosen for the example; real objectives can have the same nominal values |
| objective design tube lens | 210 mm | invented, not the usual 165, 180 or 200 mm; gives a focal length of 210 / 25 = 8.4 mm |
| immersion | water, index 1.333 | the marginal ray has 45.5° in water; NA must stay below the index |
| pupil | hard circular aperture, 2 NA f = 15.96 mm | aplanatic objective, Abbe sine condition |
| distance between the scan mirrors | 8 mm | the relay images the point midway between them |
| clear apertures | 22 mm, 45 mm | the beam edge stays 3.9 mm and 10.4 mm inside |

| result | value | meaning |
|---|---|---|
| pupil fill | 0.940 | uses nearly the whole NA and still passes 89.6 % of a centred beam |
| full field of view | 244.5 µm | above the required 200 µm |
| pupil walk, scan corner | 4.64 % | below the limit of 10 % |
| transmission, scan corner | 89.1 % | above the limit of 75 %; almost all loss is at the pupil |

The tube lens in the relay is longer than the design tube lens, so the microscope magnifies 225 / 8.4 = 26.8 times instead of 25. The model needs only the
focal length of the objective. The diagnosis and redesign examples start from the same relay with a 4.25 mm beam (fill 0.80), smaller lenses and faults
that are put in on purpose. All results are simulations.

Synthetic reference parameters (examples, default inputs, lens lists) are illustrative values chosen for these
examples. They are not datasheet values of any product. The components with ids starting with `syn:` are synthetic too.
