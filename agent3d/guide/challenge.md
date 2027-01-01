# challenge: doubting the answers before printing

[Guide](../project-guide.md) · [ready](ready.md)

A false `clear` shows up only on the printed part. Before printing, the tool itself doubts the overlaps it did not find, on the project's real geometry. **Only overlaps are challenged:** not measured gaps, not the required clearance, not how a screw sits.

```sh
uv run agent3d challenge                      # all requests
uv run agent3d challenge --request 'service:*'  # some
```

It takes the requests answered `clear` or `at_risk`; the report of `ready` and the project's files do not change.

The answer begins with `verdict`:

| `verdict` | Meaning | Code |
|---|---|---|
| `no_disagreement` | nothing that was compared contradicts the answers. It does not mean "everything is checked": how much is in `summary`, what is not in `without_faults` and `not_challenged` | 0 |
| `not_confirmed` | there is something in `problems` | 3 |
| `nothing_challenged` | nothing could be challenged | 3 |

Then `summary` (`requests` is how many were taken, `challenged` how many of them were challenged), `problems` (`request`, `result`, `bodies`, `at`, `what`), `without_faults` (challenged requests into which no fault was planted), `not_challenged` (name → reason), `not_checked`. With `--request` also `details`: per request `challenged` and the rows of disagreement whole.

| Field | Meaning | What to do |
|---|---|---|
| `result: disagreement` | the second calculation (exact solids placed along the free path) found an overlap the answer lacks | do not print; it is a bug of the tool, open an issue |
| `result: missed_fault` | the nearest obstacle was pushed into the body on purpose (overlap `overlap_mm3`, the push `move_mm` in `details`) and the ordinary check did not name this pair in `witnesses`; the bodies and the reason are named | do not trust this answer: `reason` `gap below the clearance` or `no_pose_witness` means an overlap thinner than the check sees for these bodies |
| `result: not_verified` | the CAD kernel could not compute it | this is not agreement: check the pair in CAD |
| `details.challenged` | per request: number of poses (`poses`), the largest step (`step_mm`), faults planted (`faults`) and obstacles where planting failed (`faults_skipped`) | with `faults: 0` (the request is in `without_faults`) nothing proves that an overlap here would be noticed |
| `not_challenged` | with the reason: requests answered `blocked` or `unknown`, and those with nothing to compare (no pose and no fault) | do not count them as confirmed |
| `not_checked` | what no answer touches: bodies nobody moves (`never_moved`) or installs (`never_installed`), operations with `mode="shift"` (`shifted`: the way of a shift is not looked at), paths with turning (`turning`), `mated` pairs and `excluded` bodies with reasons and states | not errors, but silence about them is not a check: go through the list by eye |

## What it does not find

- an overlap that lasts less than `step_mm` along the way: bodies are placed every 0.5 mm, coarser on a long way (at most 100 steps per pair of bodies);
- faults are planted into at most three obstacles nearest to the way, and only within 5 mm of it; `assembled:` requests and pairs of two boxes get no faults (`assembled:` is compared by exact solids over all pairs);
- overlaps are computed by the same OpenCASCADE kernel that confirms witnesses in the ordinary answer, and both calculations get the bounding boxes from `cad.bounds`: their common error may stay unseen;
- sizes of parts and everything not in `model3d.py`.

**Time:** most requests take seconds, large curved bodies need minutes. The default 900 s is for the whole run: raise `--timeout` if it does not fit.

## Before an expensive print

- Give the model for review to a second agent that knows what the product is for and does not see the tool's answers. This finds forgotten operations, bodies and states. Ask it explicitly: is every part fastened (drawn or declared), without glue unless the project allows it?
- Instead of the whole part, print a small sample with the same hole and slot: it shows the fit on your printer.
- Who answers for what: the developer for the sizes of their parts, the shared catalogue [model-parts](https://github.com/aadegtyarev/model-parts) for its own, the tool for what follows from these sizes.
- [Measure](ready.md#what-to-measure-first) the parts in `measure_first`; compare the print with [drawings](drawings.md).
