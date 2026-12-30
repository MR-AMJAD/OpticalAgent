# Architecture

```
src/opticalagent/
  optics/      two-lens expander search, sequential real-ray trace, system analysis (stop, aimed rays, spots, layout)
  microscope/  generic laser-scanning microscope relay: fill, FOV, pupil walk, transmission, relay search
  diagnosis/   failed requirements -> tested causes -> corrective candidates (see DIAGNOSIS.md)
  redesign/    constrained search for corrections, final verification, replay (see REDESIGN.md)
  components/  component records, catalogue files, CSV import, lens pairs, tube compatibility (see COMPONENTS.md)
  coupled/     lenses, beam and mechanical parts in one configuration, positions from contacts, checks, drawing (see COUPLED.md)
  optimize/    choices, spacings and parts of coupled assemblies: proofs, deterministic search, front of compromises, yield (see OPTIMIZE.md)
  robust/      as-built assemblies with random errors and adjustments, choice of a design by yield, confidence bounds (see ROBUST.md)
  alignment/   simulated bench with imperfect adjusters and instruments, alignment by observations only, required accuracy (see ALIGNMENT.md)
  selection/   request -> checked, verified and ranked lens pairs for a beam expander (see SELECTION.md)
  adapters/    external tools known to the application; CODE V command-plan contract
  app/         public engines (own and library engines), project model, command line
  assistant/   written request -> confirmed specification -> calculation -> checked report
  gui/         local browser application: input schemas and calculations per page, redesign page, coupled design page, workspace, reports, HTTP server
  report/      PDF writer
  reference/   synthetic inputs of the examples
packages/opticalagent-core/   shared library, a separate distribution
```

Multiphoton focusing comes from ThreePhotonSim, wavefronts, adaptive optics and modulator calibration from WavefrontLab,
mechanics and tolerances from OptoMechanicalDesigner; see `PACKAGES.md`.

Dependency direction: `gui` -> `assistant`, `app` -> engines -> libraries -> core. Engines never import `app`. A test
restricts imports to the standard library, numpy, scipy (optional), cadquery (optional) and the packages above.

## Engine contract

An engine is an `EngineSpec`: name, title, `run(inputs) -> outputs`, declared inputs (unit, required, default),
outputs, validity statements, Python dependencies, cost class, origin and references.  `runner.execute` resolves
defaults, refuses missing or unknown inputs, runs the engine and returns inputs, outputs and timing.

## Run folders

`opticalagent_core.runs.run_to_folder` writes `inputs.json`, `outputs.json` and `manifest.json` (schema `opticalagent.run/1`: engine,
origin, package and core version, engine source SHA-256, Python version, platform, input and output digests, file hashes with
CRLF normalised).  The folder name is derived from the input digest, so a run is addressable by its inputs.
`verify_folder` checks the hashes and re-runs the engine.

## Project model

`opticalagent.project/1`: named items (value, unit, provenance status, source), results and notes, saved as
canonical JSON with a digest; editing a saved file without updating the digest is detected on load.

## Extensions

Additional engines live in separate packages that depend on this one.  They are loaded only when named explicitly
(`OPTICALAGENT_EXTENSIONS` or `Registry.load_extensions`), and every listing and run manifest records their origin.
The public core works identically when no extension is present.
