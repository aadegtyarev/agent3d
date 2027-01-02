# ready: the run before printing

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [screws, turns, pairs](declare.md)

```sh
uv run agent3d ready                      # the whole run, minutes on a large model
uv run agent3d ready --state with_stop    # one state
uv run agent3d ready --report ready.json  # also the report that `view --show` reads
```

While editing run `agent3d quick` after each edit ([cli](cli.md#cost-of-a-command)); ask the question of a line (`overlaps`, `screws`, `thin`, `fit`, `sweep`, `holes`, `near`, `section`: seconds each; `origin BODY X Y Z` names the line that made the face at a point) to check a fix. Run `ready` once when all the changes of a series are done, by whoever ends it (a sub-agent only when its brief says so), and once more after its lines are fixed; then the work goes to the owner, with what it still finds as a list for the owner to accept in writing or not. Do not run it to see whether a fix worked: each line ends with the command that checks its fix (`→ agent3d overlaps a b`, `thin BODY`, `screws`, `printing --body B`, `disassemble --state S` for a way, `held` and `snaps`, `run NAME` for a plugin; `--model` when the project has several), seconds each. A line of a declared way or of a screw's access names none: ask the question of its request. A line that asks `is it meant? measure or confirm` (a `mated` overlap, a snap) stays after the fix: its command shows the depth, the agent compares it with the `why`. A brief for a sub-agent carries these rules, never "ready until clean". A model that is not built and checked this way is not fit to print. `--workers` sets the number of processes (default: cores, at most 8); what bodies meet is [kept between runs](#what-is-remembered), so the second run after a small edit is much quicker.

## What it runs

**`ready` checks only what `model3d.py` declares.** Whatever the brief asks (a part taken out for service, a plug that reaches its socket through the cover, a wire exit from a chamber) is checked only when it is a request there ([ways](model3d.md), [a plug](kicad.md#does-a-plug-reach), [wires](wires.md)); else `not checked` says `ways (no ways declared…)` or `wires (none declared)`, and a clean run proves nothing about it.

| Source | What it says |
|---|---|
| `overlaps` | bodies that overlap where they stand (0.01 mm³ and more) unless the model accepts it, and those that could not be told. Only a [`mated`](declare.md#overlaps-as-assembled-and-mated) pair may overlap, and only as deep as its `why` says in mm |
| `ways` | every request of the project except `assembled:`: its moves, [wires](wires.md), the access of the screwdriver to each [screw](declare.md#screws), and [whether each state comes apart](#does-it-come-apart) |
| `held` | [parts that nothing holds](#is-every-part-held) |
| `snaps` | a `snaps` pair that the order takes apart by hand deeper than it stands, and whose `why` gives no length that big: is it meant? |
| `screws`, `thin` | the screws (thread in the hole, the tip) and walls of made bodies thinner than the limit |
| `printing` | what the printer will not print (`printing`) |
| `envelopes` | a body that sticks out of the box of its [group](sketch.md) (`GROUPS`), checked once in the first declared state; `blocked`, kind `envelope` |
| `sketch` | while a body is still a [sketch](sketch.md); `blocked`, kind `sketch` |
| a plugin | every `plugins/NAME.py` of the project (`run`) |

A project with several states is run in each, one with [`MODELS`](model3d.md#several-models) (without `--model`) in each model; a finding of several states is given once, with them. A model that does not build is one line, `not built: …`, and the rest are run.

## The answer

**The text** is ordered by what to do. The first line is the summary: `ready: 5 blocked (5 parts nothing holds), 22 at risk, 41 wait for measurements, 3 accepted`. Then `fix in the design:` (**blocked**: a part that nothing holds, a knot with no way out, a wire shorter than bought, an overlap that is not declared, a body that sticks out of the envelope of its group (`envelope`), a sketch body that is not designed yet (`sketch`), a blocked way, a part that passes another closer than the clearance or touches it on the way of assembly; report these first, each with what you will do, and never call one acceptable because it was there before), `at risk:`, one line `wait for measurements:` (the count of bodies to measure and their names, [below](#what-to-measure-first); present whenever there is a body to measure), `fixed since the last run (HH:MM):` (what the last run found and this one, having looked at it, does not: a source that was refused or left out fixes nothing), and last `not checked:`. A finding is a line `source [states]: finding → check`; it ends with `open since 29.12, 4 runs` once it has stayed open in more than the first run (kept in `.cache/journal/`, one fingerprint per fault: its source, its bodies and state, never a number). **Only a written acceptance closes a finding:** `Pair(part, to, "held"|"accepted", why)` or a `mated` depth in `why`; the accepted are only counted. A knot, a wire shorter than bought and an undeclared overlap have none of their own: change the design, declare the path or the pair, or give the overlap a `mated` pair with its depth. A line of `ways` is one fault, not one request that meets it: `[request +N]` is the request it comes from and how many more meet it; `screw s1, s2 / tray` names the screws with the same trouble. Exit 3 when something is found, 0 when not.

**`not checked`** says what the run could not look at: no screws declared, no printed body, no ways declared (`only straight moves were checked`), no `wire:` request (`wires (none declared)`), what was never run or is outdated (`not run: rest (never), …`, from [`checks`](#what-has-not-been-run)); `sizes of N bought bodies with no source (…)` ([below](#sizes-without-a-source)); `N bodies in no state, never asked about`; `N bodies left out of the question of taking apart` (excluded bodies, bodies without `Body`, wires).

**JSON** (`--json`) has `summary` (`blocked`, `blocked_by`, `at_risk`, `waiting`, `accepted`), `findings` (`source`, `states`, `what`, `check`, `severity` `blocked` or `at_risk`, `kind` of a blocked one, `since` and `runs`), `fixed` (`since`, `findings`), `keys` (one fingerprint per fault of a line: source, what, state; never a number), `not_checked`, and the rows the requests found, one per pair and request, so a program can read them:

| Key | Meaning |
|---|---|
| `requests` | rows `request`, `result` (`blocked`, `at_risk`, `unknown`), `bodies`, `at` (the path and the millimetre or angle of it; none for a state taken apart), `what`: `overlap_mm3`, or `gap_mm` and `required_mm` (`after_mm` for a seat), or `reason`, and `at` a point `[x, y, z]`, mm |
| `not_held` | rows `bodies`, `leaves` |
| `snapped` | rows `bodies`, `why`, `depth_mm`, `request`: the snaps taken by hand, the deepest of each pair |
| `declared_bases` | the `base_mm` claims of the model, nothing proves them |
| `accepted` | rows `bodies`, `accepted_mm`, `why`: the gaps an `accepted` Pair took in this run; rows `body`, `kind`, `measure`, `accepted`, `why`: the findings of one body that its [`Body(accepted=...)`](declare.md#how-two-bodies-part-anyway) took (only a count in the text) |
| `waiting` | rows `request`, `bodies`, `gap_mm`, `required_mm`, `measured_need_mm`: gaps short only for a guessed size |
| `measure_first` | [the bodies to measure](#what-to-measure-first), the most useful first |
| `no_source`, `never_installed` | names of bodies |
| `wires` | per wire: `path_mm`, `buy_mm`, `spare_mm`, `bend_mm`, `min_mm`, `apart_mm` ([wires](wires.md#the-answer-of-ready)) |
| `checks` | [what has not been run](#what-has-not-been-run) |

With `--model` a row has no `model`; of several models each has it. `--report FILE` (one model) writes the whole run of the requests, with the version of every body, for `view --show` (it marks the bad pairs of the requests, not the overlaps at rest: `overlaps` names them, `picture --problem` draws them); `--variant NAME` answers about the [edited build](model3d.md#variants-parameters-own-scenes). `clears` (in the line of an overlap): the named body moved by `mm` along `axis` frees it, so it is drawn off by that much, not a snap; a real fit overlaps on both sides and has none. No `clears` proves nothing. **A declaration does not make a depth right:** a `glued`, `slides` or `snaps` pair that overlaps where it stands is always a finding; a [`mated`](declare.md#overlaps-as-assembled-and-mated) pair is one when its `why` gives no length in mm as large as the depth (`is it meant?`). Find out with the person or by measuring, then write the length in `why` of a `mated` pair, or move the part.

## What has not been run

`--json` ends with `checks`: what the other checking commands say about the model as it is now. It changes no exit code; before printing run what matters, or tell the owner what stays unchecked.

| Key | Meaning |
|---|---|
| `passed` | run on this model, nothing found; `(read it)`: its answer has no verdict |
| `look_at` | not passed: the number of findings or the verdict; a run of a part is named with its options |
| `run` | `never`, `outdated` (model or tool changed), `only …` (a part), `not run for …` (states of a one-state command) |
| `nothing_declared` | `model3d.py` gives the command nothing to check. This is not a pass |
| `not_needed` | `model3d.py` says so: `NOT_NEEDED = {"drop": "it stands on a shelf"}` |

Any change of bodies, states, requests or other records of the scene, or an update, makes every mark `outdated`. Runs with `--variant` or `--params` do not count. The marks are in `.cache/journal/`, not committed: a fresh clone has run nothing. `journal: not_kept` or `failed`: the run could not be recorded.

## Does it come apart

For each state that holds most the tool adds a request `apart:NAME`: it takes the state apart, one body or declared `group` at a time; assembly is the order reversed. A state whose bodies, `shapes` and `mated` another holds reads `in apart:…`. A group that leaves as one step is then taken apart itself (`within`); `after` of a step names what had to be off.

**A model that is another model plus a fixture** (a robot, and the same robot posed on its station) would take the whole inner model apart again. Say `apart_in="robot"` in the request next to its `group`: the group's coming apart is judged in that model (a name of `MODELS` other than this one; anything else is refused with the nearest name). Here the group is one body: it leaves as one step, judged against the fixture, and whether something holds it is asked, but it is not taken apart itself and its bodies are not asked one by one (if it is the biggest body, as the robot is on its station, it is the base: it gets no step and is not asked what holds it; the other parts are taken off it). A request that moves only a part of the group is judged in the other model, not here (its declared path is not run on the whole group). The last line `not checked:` names it (`lift: in robot`), and the `apart:` row in `--json` has `apart_in`. A group is left whole only if every request that moves it says so. The printed bodies of the group that the other model builds as the same body (the same `Body`, volume and areas of its faces, wherever and however turned it stands) are printed there: `ready` of this model does not judge their printing and says so in one `not checked` line (`printing of part (printed in robot)`). The tool does not check that the other model takes that group apart: that is the project's to see. A service path re-declared for the posed copy is then not needed.

| Problem | What it says | What to do |
|---|---|---|
| `unknown` with `knot` | no straight way out along the axes and no declared path: what is in the way, a smallest set of pairs that lets the rest go on | make room; or declare the path, or [the pair](declare.md#how-two-bodies-part-anyway) |
| `knot` "… hold each other" | bodies that are out together and that no straight move parts | the same |
| `blocked` gaps short, touches on the way | a step passes a body closer than the clearance, or touches it: as printed the part may not go in, and a trim by hand is not the design | change the gap, measure, or the owner accepts it ([`accepted`](declare.md#how-two-bodies-part-anyway) with `gap_mm`). A pair that touches by design (a drawer on its floor, a battery in its tunnel) is declared [`slides`](declare.md#how-two-bodies-part-anyway); the text says so in the line `touch on the way`. A gap that is clear once the guessed bodies are measured is not a finding: those bodies are in the line `wait for measurements`, the rows stay in `--json` under `waiting`; a gap short even then says `(N once measured)`. A shrinkage counted over the whole length of a part can be counted from a [declared base](declare.md#a-base-for-one-pair) |

A gap that cannot be told (`unknown`: no material, a CAD error) is `at_risk` with its reason: give what it lacks.

**`ready` does not search a way of two moves** (a short shift, then out), so a knot is `unknown`, not `blocked`: run [`agent3d disassemble --state NAME`](disassemble.md), which does. If it finds the way, declare that path as a request and `ready` takes it; if the body stays, change the design.

Short gaps are one row per move (the worst pair, others in `also`); a gap a request of the project already names, as small or smaller, is not repeated. A short gap beside a never measured body that is clear once it is measured is no finding yet (see the row of short gaps above): the body goes to [`measure_first`](#what-to-measure-first). `steps`, `knots`, `stuck`, `good_to_print` are in [`disassemble --json`](disassemble.md). `good_to_print`: no knot, no short or unknown gap, nothing to measure, nothing `not_held` and nothing left out but wires (excluded bodies and bodies without `Body` are left out). Only then is the order [one to print](picture.md#the-order-of-assembly). `picture --problem apart:STATE:BODY` draws the pair that moves `BODY`.

### Is every part held

A part, declared `group` or group of `GROUPS`, that leaves the finished product by a straight way or a declared path with nothing taken off, and that nothing declared holds, is a line of `held` (a row of `not_held`: `bodies`, `leaves`), and `good_to_print` is false.

- **Holds:** geometry that locks it, a [`mated`](declare.md#overlaps-as-assembled-and-mated) pair, `glued`, `snaps`, `held`. **Does not:** `slides`, `accepted`, a flat contact.
- **Answer each row:** draw the fastening, or say it once: `Pair("lid", "box", "held", "two magnets")` (friction, weight, a cable tie, a screw not drawn); the [instruction](picture.md#the-order-of-assembly) says it at the step.
- The biggest part is not asked, nor is a state with bodies taken off. No forces: whether a magnet is strong enough is for [`drop`](drop.md).

### The moves it tries

- A straight move along each axis, of a tilted [frame](disassemble.md#a-tilted-product), and along the axis of a tilted screw that holds it (`disassemble` tries every such axis for every body). A tilted face without a tilted screw gives no direction.
- A path of your requests with several straight moves, or one move along no axis (a vector), without a turn, judged again against what stands then; the step names it in `request`. `apart:` judges such a path again with every body of its state standing at that moment, not as the verdict of its own request: where that is `clear`, `at_risk` or accepted, the body is no knot; a knot of a body that has a declared path names what blocks the path; each step along a vector is judged in a frame turned onto its nearest axis, so a path of a tilted product is declared in its own model, as `disassemble` finds it (a model never borrows the paths of another).
- In `disassemble`, the page of `view` and `picture --assembly` only: for a held body, a shift of up to 20 mm past what is in the way, then out.

A turn, three undeclared moves or a part that gives way are not found: declare the path or the pair.

## How a pair is judged

A path takes the worst of its pairs: `blocked` (overlap above `limit_mm3`), `unknown`, `at_risk` (gap below `required_mm`), `clear`. A request with several paths takes the best one. These are the results of requests; a short gap on the way of assembly is a `blocked` finding of `ready` (above).

`required_mm` is the sum over the two bodies of the accuracy of the surface (of the hole, for `hole=True`; `tol_mm` instead, if given), for a printed body also shrinkage and thermal expansion over its largest dimension (or [the declared base](declare.md#a-base-for-one-pair)), `warpage_mm` and, when `measured=False`, 1 mm, less `drawn_margin_mm` ([bodies](model3d.md#bodies)). A body without `Body` asks none. `gap_mm: 0` without overlap is touching: accept it on purpose and write that down.

**A seat the move leaves** is no shortage (straight paths, first step): a pair touching where it stands is measured again along the move, and if the gap grows as off the seat alone up to `required_mm`, it is listed in `seats`. A step no longer than 2 × `required_mm`, a later step and a turning path keep `gap_mm` 0. **What `seats` does not see:** a low rib, lip or ledge beside the seat. With r = `required_mm`, a rib beside a flat seat hides if it rises above it by up to 0.1 r within 0.2 r aside, 0.3 r within r / 2, 0.75 r within 0.85 r, or 1.5 r farther (beside a 45–58° seat: from 0.2 r to 1.85 r); a second rib can hide beside a flush ledge of 0.2 r. An overlap on the way is still `blocked`.

## What to measure first

`measure_first` names the unmeasured bodies (`measured=False`) whose allowance keeps requests from `clear`, the most useful first: give the owner this list. After measuring, correct the size, drop `measured=False` and write the accuracy (`tol_mm=0.1` for the part in hand, else the datasheet's ±; without it a bought body keeps ±0.5 mm, `pcb_fr4` 0.3).

| Field | Meaning |
|---|---|
| `helps_requests` | where measuring may remove the finding |
| `may_grow_mm` | how much larger the real part may be towards `towards_body`; with `shared_with_other` the two together |
| `also_measure` | bodies to measure too |
| `already_overlaps_in` | overlaps already at the size in the model |
| `gap_mm` | of the order of coming apart: the smallest gap that waits for this size |

`assembled:` sees only overlaps: declare the move that puts a guessed body in, or its small gap is not judged.

### Sizes without a source

`no_source` lists bought bodies that do not say where their sizes come from. **The tool cannot know whether a drawn part is like the real one.** Find the maker's drawing and write `Body(source="https://…")` or `source="calliper"`; before printing the list should be empty or known to the owner.

## What is remembered

What two bodies meet, shifts, paths and turning steps (per pair) are kept in `.cache/` beside `model3d.py`, keyed by the shapes (to 0.00001 mm) and places, not names: a later run computes only what changed. Make solids by `cad.solid` and do not move them after that (use `cad.moved`): the body keeps its old bounds and the answer is wrong. An `Instance` with `geometry=None` is computed every time. `challenge` never reads the store; delete `.cache/` to compute all anew. Drawing the model is cached by [`build()`](parts.md).

`ready` also keeps its last answers (`.cache/ready.MODEL.json`) and runs only the requests that no change leaves alone: a request that was asked otherwise, whose answer names a changed body, or whose path now stands within reach of one; a request of no path (`apart:`, `wire:`) also when any body of its state changed (`requests: 65, 58 unchanged`); a change of the scene that is no body (screws, Pairs, hinges, …) touches every request. The rest is taken from the last report, and the report is the one a full run gives. All of it is keyed by the code the checks run (the installed packages but agent3d, and the sources of the modules that `agent3d.checks` and `agent3d.printing.analysis` import): an update of a command, the screen or the guide keeps everything, an update of a check or of the CAD module computes all anew. What `thin` finds in each body and what `printing` judges of each printed part (first copy's shape, its name and body with `print_settings`, side down, the printer) is kept in the same store: a repeat of `ready` or `printing` judges no part, an edit of one body judges only it, a new printer or `print_settings` judge again.

## What it does not prove

- **Coming apart:** straight moves and declared paths; no hand, no tool, no room to hold.
- **Movement:** declared steps of one rigid group; not several hinges at once or the flexing of [wires](wires.md); of tools only a screwdriver's straight access.
- **Completeness:** only what `model3d.py` declares.
- **Accuracy:** clearances are typical, not your printer's; the accuracy of the CAD kernel is not established.
- **Curved surfaces:** gaps are understated by the accuracy of the triangles (about 0.1 mm per pair to 50 mm, up to 0.7 for splines, 5 mm for bodies of a metre): check a short gap on a curve in CAD and, if it is wide enough, have the owner accept it (`accepted` with `gap_mm`). Gaps are measured up to 20 mm: `gap_mm` 20 means "20 or more".
- **A narrow barb:** one narrower than it sticks out reports its width as the depth, not how far it sticks out.
- **Touching on the way:** an overlap thinner than that accuracy, between the poses where exact solids decide, may go unnoticed and reads `gap_mm` 0; give the bodies a `body`, so a clearance applies.
- **A body must be closed:** otherwise `unknown`.
