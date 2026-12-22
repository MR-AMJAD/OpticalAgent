# Demonstrations

Recordings of the running application, version 0.9.0. All inputs are synthetic and all results are simulated. The recordings repeat by
themselves; the orange ring that marks the pointer was added and the colours are reduced to 256, everything else is the page as the browser shows it.
Waiting times are changed for reading.

To follow along, start the application with `opticalagent-gui --open`, create a project on the home page, and use the steps below each recording.

## 1. A beam expander from one sentence

![Recording: a request is typed, the ranked lens pairs appear, then the layout and the beam of the first pair](images/demo_selection.png)

1. Open *Component selection* and enter `Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm.`
2. Press *Read and select*.

Expected result: 12 valid pairs. First is SYN-PCV-24-48-NIR with SYN-PCX-24-192-L1064, a Galilean pair with magnification +4, length 145.9 mm and an
output beam of 8.0 mm. The first Keplerian pair is fourth, with 242.7 mm.

What to look for: the Galilean pair is shorter and has no internal focus. The Keplerian pair is longer but has a real focus where a pinhole can
clean the beam. The request does not ask for one, so length decides. The program also lists what it does not know, for example the damage
threshold.

## 2. A faulty expander, diagnosed and corrected

![Recording: the example is opened, failed requirements, causes, proposed changes, beam before and after, and the final values](images/demo_correction.png)

1. Open *Diagnosis and redesign* and choose *Beam expander correction*.
2. Read the page from top to bottom, then press *Accept the recommended design* if you agree.

![Beam through the lenses and over 10 m behind them, before and after the correction](images/before_after.png)

| quantity | limit | before | after |
|---|---|---|---|
| lens spacing | at most 280 mm | 256 mm | 250 mm |
| clear aperture of lens 2 | listed sizes | 11.4 mm | 15 mm |
| output defocus | at most 0.25 waves | 1.166 waves | 0.0034 waves |
| half divergence | at most 0.11 mrad | 0.607 mrad | 0.085 mrad |
| largest clipping loss | at most 0.1 % | 2.18 % | 0.089 % |

What to look for: the two causes are separate. A wrong spacing explains defocus and divergence, a small lens explains the clipping. The
recommendation exchanges one part. *Alternative 1* exchanges two parts and is 100 mm shorter. The clipping margin of the recommendation is only 11 %.

The example *Requirements that exclude each other* shows the opposite case: no correction exists, and the page names the law of diffraction
that forbids it.

## 3. The lens tube in three dimensions

![Recording: the assembly is turned with the mouse, pulled apart and cut in half](images/demo_assembly.png)

1. Open *Mechanical CAD*.
2. Drag the picture to turn it, move *Exploded view*, and choose *Half cut*.

Expected result: length 69.85 mm, outer diameter 35.6 mm, smallest distance between a part and the beam envelope 2.58 mm, at retaining ring 1.

What to look for: a wider seat or ring holds the lens better but comes closer to the beam. With a *Seat width* of 2 mm instead of 1 mm the
smallest clearance falls to 1.58 mm. The solids
are envelopes, not manufacturing drawings.

## 4. How many assemblies will work

![Recording: a Monte Carlo run and the yield of three tolerance classes with and without adjustment](images/demo_tolerance.png)

1. Open *Tolerance analysis* and press *Run Monte Carlo*. The run has 2400 simulated assemblies.

| tolerance class | not adjusted | adjusted |
|---|---|---|
| coarse | 69.3 % (64.6 to 73.6) | 96.3 % (93.9 to 97.7) |
| standard | 96.3 % (93.9 to 97.7) | 100 % (99.0 to 100) |
| precision | 100 % (99.0 to 100) | 100 % (99.0 to 100) |

*In brackets the 95 % confidence interval. The tolerances are assumptions, not supplier data.*

What to look for: coarse parts with an adjustment and standard parts without one give the same yield. The choice is
between assembly time and part cost. The nominal design is the one of the *Microscope designer* page, a synthetic microscope that is explained in [VALIDITY.md](VALIDITY.md#synthetic-reference-microscope).

## More recordings

Each library has its own animation, calculated by a script in `docs/figures`:

* [ThreePhotonSim](https://github.com/MR-AMJAD/ThreePhotonSim): the three-photon focus while spherical aberration grows
* [WavefrontLab](https://github.com/MR-AMJAD/WavefrontLab): a wavefront correction, mode by mode
* [OptoMechanicalDesigner](https://github.com/MR-AMJAD/OptoMechanicalDesigner): the CAD solids of a lens tube, and the yield as the number of builds grows

## Make the recordings again

```
python -m pip install matplotlib playwright
python docs/figures/record_application.py
```

The script starts the installed application with an empty workspace and operates it in Chrome or Edge. It stops if the selected pair or the
result of the correction differs from this page. It was run on Windows only. The images are animated PNG files, which current browsers play.
