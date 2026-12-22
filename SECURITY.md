# Security policy

## Supported versions

| version | supported |
|---|---|
| 0.9.x | yes |
| older | no (never published) |

## Reporting a vulnerability

Please do not open a public issue. Use the private reporting of this repository on GitHub: *Security*, then
*Report a vulnerability*. Describe the problem, how to reproduce it and the version you used. You should get an answer within
14 days. Fixed problems are listed in `CHANGELOG.md` after a release.

## Scope

OpticalAgent's graphical application is a local web server. It listens on 127.0.0.1 only and must not be exposed to a network: it has no user accounts. It makes no outgoing network connections. External design programs are detected, never started. Reports about the local server, its file handling and project import are in scope.
