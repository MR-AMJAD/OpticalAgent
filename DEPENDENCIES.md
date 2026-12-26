# Dependency and licence inventory

| dependency | use | required | licence |
|---|---|---|---|
| Python 3.10+ standard library | everything | yes | PSF-2.0 |
| numpy >= 1.24 | numerical work | yes | BSD-3-Clause |
| opticalagent-core >= 0.9, < 0.10 | shared foundation | yes | MIT |
| threephotonsim >= 0.9.1, < 0.10 | engine; 0.9.0 can return false focal fields far from the focus | yes | MIT |
| wavefrontlab, optomechanicaldesigner >= 0.9, < 0.10 | engines | yes | MIT |
| scipy >= 1.10 | one cross-check test | no | BSD-3-Clause |
| cadquery >= 2.4 | STEP export and CAD-kernel checks (extra `cad`) | no | Apache-2.0; installs OpenCascade (LGPL-2.1 with exception) |
| web browser | graphical application | no | not distributed |
| CODE V | the user's own licensed installation; detected only | no | commercial; nothing distributed |
| SOLIDWORKS | the user's own licensed installation; detected only | no | commercial; nothing distributed |

This repository contains no third-party source code, data files, glass catalogues, vendor templates, vendor
component data or vendor documentation. The dispersion formulas of two glasses are written in the code (see docs/REFERENCES.md). Its own licence is not selected yet (see README).
