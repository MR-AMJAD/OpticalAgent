# Redesign

`opticalagent.redesign` searches for changes that make a failing design meet its requirements. It starts from the
[diagnosis](DIAGNOSIS.md), keeps every fixed parameter, bound and requirement, and verifies each proposal with a separate
calculation. The original design is never modified.

```
python -m opticalagent.redesign examples/redesign/expander_two_faults.json --json RESULT.json
python -m opticalagent.redesign RESULT.json --replay
```

```python
from opticalagent.redesign import accept, redesign, render_text, replay
result = redesign(case)          # the case format of docs/DIAGNOSIS.md
print(render_text(result))
new_design = accept(result)      # a copy; 1, 2, ... choose an alternative
```

## Case

The format is that of the diagnosis. A requirement with `"hard": false` is a preference: it ranks solutions and never decides
whether a design is accepted. All others are hard. A parameter that is not listed under `adjustable` is fixed.

## Method

1. **Diagnosis**, with a fifth of the evaluations. Its sufficient and allowed corrections are the first candidates.
2. **Enumeration.** Lens sets that pass necessary first-order conditions are tried, fewest exchanged lenses first. For each set
   the other free parameters take the values that make the requirements easiest to meet.
3. **Compensation.** If nothing was found, the closest failures are repaired from their sensitivities: the smallest change of all
   free continuous parameters that meets every requirement to first order, recalculated and repeated. This finds a way
   around a fixed part. A bounded coordinate search and sweeps of single parameters follow. If all free parameters have
   listed values and few combinations, all are calculated.
4. **Reduction.** Every changed parameter goes back to its original value, or as near to it as the requirements permit.
   Evaluations that are left complete the diagnosis.
5. **Verification.** See below.

The order of solutions is: preferences, number of changed parameters, removal of the diagnosed cause, exchanged parts, size of
the changes. The search uses no random numbers and no population-based method. All values come from the engines; the
first-order laws only propose.

## Verification

Every proposal is calculated again with the requirements as you stated them, and bounds and fixed parameters are checked again.
A yield is also estimated with another seed and 20,000 samples, because a search tends to pick lucky samples; the search
itself demands a yield three standard errors above the limit. A proposal that fails is listed under `rejected_by_verification`.

The verification uses the same physical models as the search. It finds search errors, not model errors.

## Margins and robustness

`verification["margins"]` lists every hard requirement with its absolute and normalised remaining margin, the smallest first. The
normalised margin is the distance to the nearest limit over the available room: half the range for a two-sided requirement, the limit
itself for a one-sided one, and 1 - limit for a lower limit of a transmission or yield. A pass-or-fail requirement has none.

`ranking="robust"` (command line `--ranking robust`) recommends the design with the largest smallest margin that was found, instead of
the one with the fewest changes. It usually changes more parameters. Margins above 50 % are treated as equal.

A margin is a property of the nominal design. `manufacturing` states separately what is known about real parts: `not assessed`, or the
yield for the tolerances that the case itself contains (`expander_tol`). No tolerance is assumed.

## Result

| key | contents |
|---|---|
| `status` | see below |
| `recommended`, `alternatives` | `design`, `changes` (from, to, adjusted value or exchanged part), `performance` before and after, `verification`, `smallest_margin`, `notes`; alternatives also have `trade_offs` |
| `relaxed_alternatives` | designs that miss exactly one requirement, with the value they need |
| `limits`, `unresolved` | proven conflicts, and requirements that stay unmet |
| `search` | why the search ended, and whether infeasibility is proven |
| `trace` | every calculated design with its changes, stage, failed requirements and metrics |
| `case`, `settings`, `result_sha256` | what `replay` needs; `case` keeps the order in which you wrote it, and `result_sha256` protects the file |
| `case_sha256`, `semantic_sha256` | digests of the meaning: equal for every order of the same case, floats to 12 digits |
| `reproducible` | false only if a time limit stopped the search |

| status | meaning |
|---|---|
| `compliant` | nothing to correct |
| `corrected` | a verified correction exists |
| `infeasible` | an analytic limit or a complete enumeration proves that no design inside the bounds can meet the requirements; never the result of an exhausted budget |
| `unresolved` | nothing was found; this is not a proof |
| `not_evaluable` | a requirement uses a metric that the model does not have |

## Relaxed requirements

If no correction exists, the search looks for a design that misses only one requirement, for each requirement of the conflict.
Such a design is labelled `NOT A CORRECTION`, never changes the status, and `accept` returns it only with `relaxed=True`.
Physical laws, such as NA < n, are never relaxed. If a correction exists, relaxed designs are not searched.

## Settings

`redesign(case, evaluate_design=None, max_evaluations=300, alternatives=3, relax=True, time_limit_s=None, ranking="fewest_changes")`. One evaluation is one full
set of metrics; the second yield estimate counts as ten. Diagnosis, search and verification share the limit. `alternatives` and
`relax` do not change the recommendation. A run that reaches `time_limit_s` depends on the speed of the computer and may not
replay identically. Runtime and time stamps are not part of a result.

`replay` calculates a stored result again and compares every design. `identical` means equal to the last digit; across processors
or numpy versions use `equal_within_1e-9`.

## Limitations

* First-order models; see [VALIDITY.md](VALIDITY.md). A real design needs a check with lens data.
* The search is not exhaustive unless all free parameters are listed values with few combinations. A solution can be missed,
  most likely if the faulty part itself is fixed; the result is then `unresolved`, never `infeasible`.
* "Fewest changes" means that no single change can be undone; a different set with fewer changes may exist.
* A changed input beam is a change of the setup before the system; such proposals carry a note.
* Margins are nominal. Robustness against manufacturing is stated only for tolerances in the case (`expander_tol`).
* Results of version 0.5 (schema `opticalagent.redesign/1`) replay as different: the method and the margins have changed.
* Relaxed values are found in steps and are not the exact smallest relaxation.

## In the application

The page *Diagnosis and redesign* uses these functions unchanged. See [APPLICATION.md](APPLICATION.md#diagnosis-and-redesign).
