# check: can it be assembled and serviced

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [screws, turns, pairs](declare.md)

```sh
uv run agent3d check --report checks.json   # a full run
uv run agent3d check --since checks.json    # after an edit: only the requests it touched
```

After every edit of the model run `check` again; before publishing run it without `--stage`, with `--report` (differences from an earlier report are in `changes`). Before printing: [the rule](../project-guide.md#the-block-for-a-projects-agentsmd). `--workers` sets the number of processes (default: cores, at most 8). After an update of the tool `--since` runs everything and says `recalculated_all`.

## The answer

`summary`, then `problems`, the worst first. **The text** is for reading: one line per fault, not per request that meets it, `[request +N]` being the request to ask about and how many more meet it. A line of a way lists the pairs in the way of that request, `body / obstacle mm3, …`; `screw s1, s2 / tray` names the screws with the same trouble. Then knots not said above, and last the narrowest short gaps with the rest counted. **JSON** (`--json`, `--report`) keeps one row per pair and request:

| Field | Meaning |
|---|---|
| `request`, `result`, `bodies` | the request, the verdict of this pair (a request takes its worst), the two bodies |
| `at` | the path and the millimetre or angle of it where the pair was found; none for `assembled:` |
| `what` | `overlap_mm3`, or `gap_mm` and `required_mm` (`after_mm` for a seat), or `reason`; `at` is a point `[x, y, z]`, mm: inside the common solid of an overlap, in the narrowest place of a short gap on straight moves |

Beside them, only when there is something to say:

- `declared_overlaps`: the pairs you declare meant (`glued`, `slides`, `snaps`, [`mated`](declare.md#overlaps-as-assembled-and-mated); not screw threads) that overlap where they stand, with `depth_mm` (the thickness of what they share across its largest face: how far one must give; null if it cannot be told) and `overlap_mm3`. `clears` (also in the `problems` row of an overlap at rest): the named `body` moved by `mm` (at most twice the depth of the overlap and 0.1, and 2) along `axis` frees it to within `limit_mm3`, so it is drawn off by that much, not a snap; a real fit overlaps on both sides and has none. No `clears` proves nothing: a round part off-centre in a round hole often has none. **A declaration does not make a depth right.** `ask` (the `why` gives no length in mm as large as the depth): find out with the person or by measuring whether it is meant; then write the length in `why`, or move the part.
- `snapped`: the snaps the order of disassembly takes by hand, with `depth_mm`; the same question. The depth of a snap is the least that is not zero of the move chosen and the six axes, so a ring rolled off sideways because of the neighbours reads as the thickness of its ridge, not as its width.
- [`not_held`](#is-every-part-held), `accepted`, `left_out`, `not_good_to_print`, `never_installed` (bodies no state holds: nothing was checked against them), [`declared_bases`](declare.md#a-base-for-one-pair), [`measure_first`](#what-to-measure-first), [`no_source`](#sizes-without-a-source).
- `checked`, `carried_over`, `changes`, `results` (name → verdict), `limitation`, `next`.

`--request NAME` (or a pattern) adds `details`, the whole evidence of those requests, bad ones first, **in JSON only** (the text stays short): `witnesses`, `risks`, `unresolved`, `paths`, the terms of the required clearance, the steps. `clearance_not_evaluated` counts pairs with a body without `Body` (only geometry judged); `threaded`, pairs counted neither free nor in the way; `seats` and `mated`, pairs a path takes apart without a finding.

## Stages

| Run | What it looks at |
|---|---|
| `check --stage look` | only what overlaps where it stands (`assembled:`) |
| `check --stage layout` | also the requests of the project (moves), wires, screws |
| `check` | also [whether it comes apart](#does-it-come-apart) |

The answer of a stage names it in `stage` and what it left out in `not_checked`: a pass of an early stage is not a pass.

## What has not been checked

A full `check` (no `--stage`, `--request`, `--variant`, `--params`) ends with `checks`: what the other checking commands say about the model as it is now. It changes no exit code; before printing run what matters, or tell the owner what stays unchecked.

| Key | Meaning |
|---|---|
| `passed` | run on this model, nothing found; `(read it)`: its answer has no verdict |
| `look_at` | not passed: the number of `problems` or the verdict; a run of a part is named with its options |
| `run` | `never`, `outdated` (model or tool changed), `only …` (a part), `not run for …` (states of a one-state command) |
| `nothing_declared` | `model3d.py` gives the command nothing to check. This is not a pass |
| `not_needed` | `model3d.py` says so: `NOT_NEEDED = {"drop": "it stands on a shelf"}` |

Any change of bodies, states, requests or other records of the scene, or an update, makes every mark `outdated`. Runs with `--variant` or `--params` do not count. The marks are in `.cache/journal/`, not committed: a fresh clone has run nothing. `journal: not_kept` or `failed`: the run could not be recorded.

## Does it come apart

For each state that holds most the tool adds a request `apart:NAME`: it takes the state apart, one body or declared `group` at a time; assembly is the order reversed. A state whose bodies, `shapes` and `mated` another holds reads `in apart:…`. A group that leaves as one step is then taken apart itself (`within`); `after` of a step names what had to be off.

| Problem | What it says | What to do |
|---|---|---|
| `unknown` with `knot` | no straight way out along the axes and no declared path: what is in the way, a smallest set of pairs that lets the rest go on | make room; or declare the path, or [the pair](declare.md#how-two-bodies-part-anyway) |
| `knot` "… hold each other" | bodies that are out together and that no straight move parts | the same |
| `at_risk`, `unknown` | a step meets a gap below the required one, or one that cannot be told | change the gap, measure, or accept it |

**`check` does not search a way of two moves** (a short shift, then out), so a knot is `unknown`, not `blocked`: run [`agent3d disassemble --state NAME`](disassemble.md), which does. If it finds the way, declare that path as a request and `check` takes it; if the body stays, change the design.

Short gaps are one row per move (the worst pair, others in `also`); a gap a request of the project already names, as small or smaller, is not repeated. A short gap above 0 beside a never measured body is no problem of the design yet: the body goes to [`measure_first`](#what-to-measure-first). `steps`, `knots`, `stuck`, `good_to_print` are in `--request apart:…`. `good_to_print`: no knot, no short or unknown gap, nothing to measure, nothing `not_held` and nothing left out but wires (excluded bodies and bodies without `Body` are left out). Only then is the order [one to print](picture.md#the-order-of-assembly). `picture --problem apart:STATE:BODY` draws the pair that moves `BODY`.

### Is every part held

A part, or declared `group`, that leaves the finished product by a straight way or a declared path with nothing taken off, and that nothing declared holds, is a row of `not_held` (`bodies`, `leaves`), and `good_to_print` is false.

- **Holds:** geometry that locks it, a [`mated`](declare.md#overlaps-as-assembled-and-mated) pair, `glued`, `snaps`, `held`. **Does not:** `slides`, `accepted`, a flat contact.
- **Answer each row:** draw the fastening, or say it once: `Pair("lid", "box", "held", "two magnets")` (friction, weight, a cable tie, a screw not drawn); the [instruction](picture.md#the-order-of-assembly) says it at the step.
- The biggest part is not asked, nor is a state with bodies taken off. No forces: whether a magnet is strong enough is for [`drop`](drop.md).

### The moves it tries

- A straight move along each axis, of a tilted [frame](disassemble.md#a-tilted-product), and along the axis of a tilted screw that holds it (`disassemble` tries every such axis for every body). A tilted face without a tilted screw gives no direction.
- A path of your requests with several straight moves, or one move along no axis (a vector), without a turn, judged again against what stands then; the step names it in `request`. `apart:` judges such a path again with every body of its state standing at that moment, not as the verdict of its own request: where that is `clear`, `at_risk` or accepted, the body is no knot; a knot of a body that has a declared path names what blocks the path; each step along a vector is judged in a frame turned onto its nearest axis, so a path of a tilted product is declared in its own model, as `disassemble` finds it (a model never borrows the paths of another).
- In `disassemble`, the page of `view` and `picture --assembly` only: for a held body, a shift of up to 20 mm past what is in the way, then out.

A turn, three undeclared moves or a part that gives way are not found: declare the path or the pair.

## How a pair is judged

A path takes the worst of its pairs: `blocked` (overlap above `limit_mm3`), `unknown`, `at_risk` (gap below `required_mm`), `clear`. A request with several paths takes the best one.

`required_mm` is the sum over the two bodies of the accuracy of the surface (of the hole, for `hole=True`; `tol_mm` instead, if given), for a printed body also shrinkage and thermal expansion over its largest dimension (or [the declared base](declare.md#a-base-for-one-pair)), `warpage_mm` and, when `measured=False`, 1 mm, less `drawn_margin_mm` ([bodies](model3d.md#bodies)). A body without `Body` asks none. `gap_mm: 0` without overlap is touching: accept it on purpose and write that down.

**A seat the move leaves** is no shortage (straight paths, first step): a pair touching where it stands is measured again along the move, and if the gap grows as off the seat alone up to `required_mm`, it is listed in `seats`. A step no longer than 2 × `required_mm`, a later step and a turning path keep `gap_mm` 0. **What `seats` does not see:** a low rib, lip or ledge beside the seat. With r = `required_mm`, a rib beside a flat seat hides if it rises above it by up to 0.1 r within 0.2 r aside, 0.3 r within r / 2, 0.75 r within 0.85 r, or 1.5 r farther (beside a 45–58° seat: from 0.2 r to 1.85 r); a second rib can hide beside a flush ledge of 0.2 r. An overlap on the way is still `blocked`.

## What to measure first

`measure_first` names the unmeasured bodies (`measured=False`) whose allowance keeps requests from `clear`, the most useful first: give the owner this list. After measuring, correct the size, drop `measured=False` and write the accuracy (`tol_mm=0.1` for the part in hand, else the datasheet's ±; without it a bought body keeps ±0.5 mm, `pcb_fr4` 0.3).

| Field | Meaning |
|---|---|
| `helps_requests` | where measuring may remove the finding |
| `may_grow_mm` | how much larger the real part may be towards `towards_body`; with `shared_with_other` the two together |
| `also_measure`, `also_write_tol_mm` | bodies to measure too; `tol_mm` is needed as well |
| `already_overlaps_in` | overlaps already at the size in the model |
| `gap_mm` | of the order of coming apart: the smallest gap that waits for this size |

`assembled:` sees only overlaps: declare the move that puts a guessed body in, or its small gap is not judged.

### Sizes without a source

`no_source` lists bought bodies that do not say where their sizes come from. **The tool cannot know whether a drawn part is like the real one.** Find the maker's drawing and write `Body(source="https://…")` or `source="calliper"`; before printing the list should be empty or known to the owner.

## Variants

`check --variant NAME` answers about the edited build and names it in `variant`; `changes` is against the ordinary build; `--since` carries nothing out of its report. [Declaring variants](model3d.md#variants-parameters-own-scenes).

## What is remembered

What two bodies meet, shifts, paths and turning steps (per pair) are kept in `.cache/` beside `model3d.py`, keyed by the shapes (to 0.00001 mm) and places, not names: a later run computes only what changed. Make solids by `cad.solid` and do not move them after that (use `cad.moved`): the body keeps its old bounds and the answer is wrong. An `Instance` with `geometry=None` is computed every time. `challenge` never reads the store; delete `.cache/` to compute all anew. Drawing the model is cached by [`build()`](parts.md).

## What it does not prove

- **Coming apart:** straight moves and declared paths; no hand, no tool, no room to hold.
- **Movement:** declared steps of one rigid group; not several hinges at once or the flexing of [wires](wires.md); of tools only a screwdriver's straight access.
- **Completeness:** only what `model3d.py` declares.
- **Accuracy:** clearances are typical, not your printer's; the accuracy of the CAD kernel is not established.
- **Curved surfaces:** gaps are understated by the accuracy of the triangles (about 0.1 mm per pair to 50 mm, up to 0.7 for splines, 5 mm for bodies of a metre): check an extra `at_risk` in CAD. Gaps are measured up to 20 mm: `gap_mm` 20 means "20 or more".
- **A narrow barb:** one narrower than it sticks out reports its width as the depth, not how far it sticks out.
- **Touching on the way:** an overlap thinner than that accuracy, between the poses where exact solids decide, may go unnoticed and reads `gap_mm` 0; give the bodies a `body`, so a clearance applies.
- **A body must be closed:** otherwise `unknown`.
