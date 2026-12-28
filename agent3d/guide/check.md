# check: can it be assembled and serviced

[Guide](../project-guide.md) · [model3d.py](model3d.md)

```sh
uv run agent3d check --report checks.json   # a full run
uv run agent3d check --since checks.json    # after an edit: only the requests it touched
```

- **After every edit of the model** run `check` again: a full run [costs little more than what changed](#what-is-remembered). `--since` is not needed for speed; it still leaves out the requests an edit does not touch (`carried_over`), and runs all of them after an update of the tool, which it says in `recalculated_all`.
- **Before publishing and printing** do a run of all [stages](#stages) with `--report`. If there was a report already, the differences are in `changes`.
- `check` uses as many processes as there are cores, at most 8; `--workers` sets another number.
- Before an expensive print add [challenge](challenge.md).

## Stages

`--stage` says how far the design is; left out, everything is checked. One option, not a list of checks to skip; single requests are chosen by `--request`.

| Run | What it looks at |
|---|---|
| `check --stage look` | only what overlaps where it stands (`assembled:`) |
| `check --stage layout` | also the requests of the project (moves), wires, screws |
| `check` | also [whether it comes apart](#does-it-come-apart) |

The answer of a stage names it in `stage` and what it left out in `not_checked`: a pass of an early stage is not a pass. Before printing always run without `--stage`.

## What has not been checked

A full `check` (no `--stage`, `--request`, `--variant` or `--params`) ends with `checks`: what the other checking commands say **about the model as it is now**. It forbids nothing and changes no exit code; read it before printing and run what matters, or tell the owner what stays unchecked.

| Key | Meaning |
|---|---|
| `passed` | run on this model, nothing found. `rest (read it)`: it answered, and its answer has no verdict |
| `look_at` | run on this model and not passed: the number of `problems`, or the verdict (`short`, `unknown`). A run of a part that found something is named with its options |
| `run` | `never`; `outdated`: the model or the tool has changed since; `only …`: only a part was run (`--request`, `--state`, `--body`, `--case`, `--chain`, `--sight`, `--mesh-mm`); `not run for …`: a command that takes one state (`heat`, `drop`, `rest`, `sight`, `stack`) has no run yet for these states |
| `nothing_declared` | `model3d.py` gives the command nothing: no printed body, loads, `heat`, `drop`, `sights`, `chains`, or nothing for `challenge` to compare. This is not a pass |
| `not_needed` | `model3d.py` says so, with the reason; a result of this model is shown instead |

Say once what the product does not need:

```python
NOT_NEEDED = {"drop": "it stands on a shelf", "strength": "nothing bears a load"}
```

Any change of the bodies (shape, material, mass, print settings, colour), states, requests, loads, `PRINTER` or other records of the scene makes every mark outdated, as does an update of the tool or of an installed package. The tool does not guess which answers an edit touches: `--since` does that for `check` itself. A run with `--variant` or `--params` is of another build and does not count.

The marks are in `.cache/journal/` beside `model3d.py`, a file per model and command; of two runs of one command at once one is kept. `.cache/` is not committed: a fresh clone, or a deleted cache, has run nothing. An answer that could not be recorded says `journal: not_kept` (the folder cannot be written) or `failed`.

## Does it come apart

For the states that hold most the tool adds a request `apart:state name` by itself: it takes the state apart, one body or declared `group` at a time, as [`disassemble`](disassemble.md) does. Assembly is the same order reversed. A state is not asked only when another holds all its bodies with the same `shapes` and `mated` between them and excludes none of them: in `results` it reads `in apart:…`, the request that answers. What leaves as one step (a declared `group`) is then taken apart itself, by the same moves; those steps name it in `within`, and `after` of every step names all that had to be off first. It is a `problem` like any other:

| Problem | What it says | What to do |
|---|---|---|
| `blocked` with `knot` | no straight way out along the axes found. Named is not everything that waits behind, but a smallest set of pairs which, once solved, lets the rest go on | make room, or change what catches; or say [how the two part](#how-two-bodies-part-anyway) |
| `blocked`, `knot` "… hold each other" | bodies that are out of the product together and no move parts them | the same; or a [pair](#how-two-bodies-part-anyway) |
| `at_risk`, `unknown` | a step of the order meets a gap below the required one, or one that cannot be told: the bodies, the step (`take out +X`), `gap_mm` and `required_mm` | change the gap, measure the part, or accept it (below) |

Short gaps are one row per move: the worst pair, the other neighbours by name in `also`; the report and `--request apart:…` keep every pair. A gap that a request of the project already names on the same pair and axis, as small or smaller, is not said twice; nor is a row that two states share. A short gap above 0 beside a body that was never measured is no problem of the design yet: the body goes to [`measure_first`](#what-to-measure-first), `not_good_to_print` says how many wait, and `good_to_print` stays false. `picture --problem apart:state:BODY` draws the pair that moves `BODY`. The details (`--request apart:…`, or the report) hold `steps`, `knots`, `stuck` and `good_to_print`: true only with no knot, no short or unknown gap, nothing left to measure and nothing left out but wires. Left out are excluded bodies, bodies without `Body` (their clearance is not judged) and wires: the answer lists them in `left_out`. A wire alone does not hold the order back: it is laid by hand, and its own checks are [`wire:`](wires.md). Only then is the order one to print: [`picture --assembly`](picture.md#the-order-of-assembly).

### Is every part held

The same question finds a forgotten fastening: a part, or a declared `group`, that leaves the finished product with nothing taken off first, and that nothing declared holds. Each is a row of `not_held` (`bodies`, `leaves`: the free ways), not a problem: the model may simply not say what holds it, and `good_to_print` stays false until it does.

- **Holds:** what geometry locks (a screwed-down lid cannot lift past the heads), a [`mated`](#overlaps-as-assembled-and-mated) pair (a thread, an interference fit), `glued` (one body), `snaps` and `held`. **Does not:** `slides`, `accepted`, a flat contact.
- **Answer each row:** draw the fastening, or say it once: `Pair("lid", "box", "held", "two magnets")`: friction, its weight, a cable tie, a screw that is not drawn. It holds both of the two, and the [instruction](picture.md#the-order-of-assembly) says it at the step: "held by: two magnets".
- The biggest part (by its box) is what the others are held to: it is not asked. A group is not asked when its biggest part is already named, and a state with bodies taken off is not asked at all. Only straight ways and the declared paths, no forces and no shaking: whether the magnet is strong enough is for [`drop`](drop.md) and a simulator.

### The moves it tries

- A straight move along each axis, out of the product.
- **A path of your requests** that has several straight moves (`sweep` steps, no turn): a body that leaves a lip by 3 mm up and then back is declared as `service:…` and the order takes it. It is judged again, against what stands at that moment, its last move lengthened until it is out; the answer of the request counts for nothing here. The step names it in `request`.
- For a body that is held (not the biggest): a shift of up to 20 mm, just past what stands in a straight way, and then that way out. Such a step holds `moves`, as a path does.

A turn, three moves you did not declare, or a part that gives way are not found: the knot stays although it can be assembled. Declare the path, or the pair.

### How two bodies part anyway

What two bodies are to each other belongs to the product, so it is said once, in the scene: `Scene(…, pairs=(Pair("ski", "body", "glued", "PTFE tape"),))`, `Pair` from `agent3d.scene`.

| Kind | Meaning |
|---|---|
| `glued` | the first is glued or moulded into the second: the two are one body, and so is all that is glued to either. A knob glued to a screw turns it |
| `slides` | they touch by design (a rail, a ledge, a ball in its cup, a tyre on its hub) |
| `snaps` | one gives way (a catch, a flexing part) |
| `held` | something not drawn keeps the two together ([is every part held](#is-every-part-held)); ways and gaps are judged as without it |
| `accepted` | a gap below the required one that you keep: `Pair("lid", "rail", "accepted", "a sliding fit, tried on a print", gap_mm=0.2)` |

`glued` and `slides` say the two **touch**: no clearance is asked between them, and a move that drives one into the other is a finding, listed otherwise in the `mated` of a request. An overlap where they stand is a finding as for any pair, unless the pair is also in `State.mated`, the word for an overlap meant by design: so a later edit that draws the lid into its rail is named. Touching anywhere between the two is accepted, not only on the rail that was meant.

`snaps` is only for the order of disassembly, which then takes any move that parts the two, an overlap on the way included: name only the pair that is meant. Your requests judge it as before. Every snap the order uses is listed in `snapped` with `depth_mm`, the narrowest width, across the move, of what the two would share: how far one must give. Whether it can is yours to judge.

`accepted` changes no judgement but one: a short gap of these two, in any request, no smaller than `gap_mm` (to two places) is listed in `accepted` with the reason, not in `problems`, and counts as settled. A smaller gap, any overlap, and an undecided pair are findings as before. Accept what was looked at, with the number the answer showed; do not accept in a comment of the model, which the tool cannot read.

`State.mated` stays for what is so in one state only. A screw and the parts of its `through` are not asked for a gap: the hole is the screw's own and [`screw:`](#screws) looks at it.

The answers of the pairs, of the shifts and of the paths are kept in `.cache/` beside `model3d.py`, one file per model, by the shape and place of the bodies they read, so a later run judges only what changed (a folder that cannot be written keeps nothing). The first run of a product with many bodies takes noticeably longer.

## What is remembered

`check` also keeps in `.cache/meets.sqlite` beside `model3d.py` what two bodies meet: along a move, where they stand, the narrowest place and the distance. The key is the shapes and places of the two bodies, the move and the version of the tool and of the installed packages, not names or requests: after an edit of one part only the pairs that part is in are computed, with `--since` or without, and an edit taken back costs nothing. A remembered answer is the computed one; an error is never remembered. A solid without a version (an `Instance` with `geometry=None`) is computed every time, so build solids by `cad.solid`, and do not change a solid in place after that. An entry not asked for 30 days is dropped. A store that is broken, locked or cannot be written is computed without. [`challenge`](challenge.md) never reads it. Delete `.cache/` to compute everything anew.

Drawing the model is not part of this: it takes what `model3d.py` takes, and [`build()`](model3d.md) caches its parts.

## How a pair is judged

```mermaid
flowchart TD
    P["a moving body and an obstacle, along one path"] --> O{"confirmed overlap<br/>above limit_mm3?"}
    O -->|yes| B["blocked"]
    O -->|cannot be decided| U["unknown"]
    O -->|no| G{"gap below required_mm,<br/>seats left aside?"}
    G -->|yes| R["at_risk"]
    G -->|no| C["clear"]
```

A path takes the worst of its pairs: `blocked`, then `unknown`, then `at_risk`, then `clear`. A request with several paths takes the best path, and each path is in `paths`. What the verdicts ask of you: [reading an answer](../project-guide.md#reading-an-answer).

The required clearance depends on [what the bodies are made of](model3d.md#bodies): `required_mm` is the sum over the two bodies of the accuracy of the surface (of the hole, for `hole=True`; `tol_mm` instead, if given), for a printed body also shrinkage and thermal expansion over its largest dimension (or [the declared base of the pair](#a-base-for-one-pair)), `warpage_mm` and, when `measured=False`, 1 mm, less `drawn_margin_mm`.

- **A body without `Body`** has no required clearance: `clear` then judges only overlap, and `clearance_not_evaluated` counts such pairs.
- **`at_risk` with `gap_mm: 0`** is touching: the bodies meet without an overlap, such as a part that slides along its support. Accept it on purpose and write that down.
- **A seat the move leaves** is not a shortage (straight paths, before anything has moved). A pair that touches where it stands, with no volume shared (none within `limit_mm3` either), is measured again over the rest of the step after ½, 1, 1½ and 2 × `required_mm` of travel. Off a seat alone the gap grows in proportion to the travel, at the rate of its first moment: the exact distance after `required_mm` / 20, and the four gaps where they show more. So each gap must be `required_mm` or at least 0.9 of its part of the travel, and the last one `required_mm`; a lip or a rib beside the seat holds the gap back. All hold: no finding, the pair is listed in `seats` with `gap_mm` and `after_mm`. Else `at_risk`, and `gap_mm` and `after_mm` say the smallest gap that fell short and after how far. A step no longer than 2 × `required_mm`, a later step of the path and a path with turning keep `gap_mm` 0.
- **What `seats` does not see** (from a scan of ribs; r = `required_mm`). One rib beside a flat seat is not seen if it rises above it no more than 0.1 r and stands up to 0.2 r aside, 0.3 r up to r / 2, 0.75 r up to 0.85 r, or 1.5 r farther. Beside a seat slanted 45–58°, counted above its upper edge: 0.2 r up to 0.1 r aside, 0.5 r up to 0.25 r, 0.9 r up to r / 2, 1.2 r up to 0.7 r, or 1.85 r farther. Ribs on two sides of a flat seat, each 0.05 r aside or more, hid nothing that each did not hide alone; but a flush ledge of 0.2 r or lower hides the first moment, and a second rib beside it can then go unseen (beside a 0.2 r ledge: a rib 0.55 r aside, 0.8 r high). None of this is a shortage in the answer; an overlap on the way is still `blocked`.

## A base for one pair

Shrinkage and thermal expansion are counted over the largest dimension of a body, wherever the gap is: a short place of contact on a long part asks for a gap that may show. The tool cannot tell by itself over what length they act on a gap. When you can, because something beside the gap holds the two parts in place (a rib, a slide, a screw), say so on either body:

```python
Body("petg", "printed", base_mm={"cup_strip": (32, "the strip holds the rear in place, 32 mm long")})
```

For that pair the two bodies count shrinkage and expansion over no more than 32 mm; the rest of `required_mm` stays. It holds for every gap between the two, in every state and along the whole way, also after the part has left what held it: if that is not true, do not declare it. It is your claim and nothing proves it: a base shorter than the truth gives `clear` to a gap that closes in the print. So every answer of `check` and `disassemble` repeats it in `declared_bases`, and `position_why` of a row says which length was taken. Copies need their own names in `base_mm`; a name the scene does not have is an error.

## The answer

The answer is short: `summary`, then `problems`, one row per bad pair of the requests that are not `clear`.

| Field | Meaning |
|---|---|
| `request` | the request |
| `result` | the verdict of this pair; the verdict of a request is the worst of its rows |
| `bodies` | the two bodies |
| `at` | the path where the pair was found (`assembled:` has none), and at which millimetre of it, when the pose is known |
| `what` | `overlap_mm3`, or `gap_mm` and `required_mm` (and `after_mm`, for a seat), or `reason`. A row of an overlap (also `more overlap than at rest`) has `what.at`: a point `[x, y, z]` inside the common solid, mm, in the coordinates of the model, with the bodies where the pair was found; `witnesses` carry it as `at`. A row of a short gap on a straight move or a path of straight moves has `what.at` too: a point in the middle of the narrowest place between the obstacle and the space the moving body passes, anywhere along the move (turning paths say none) |

[`not_held`](#is-every-part-held) (only if there are any): the parts that nothing holds.

`never_installed` (only if there are any) names the bodies that no state holds: nothing was checked against them, whatever `summary` says.

Then `checked`, `carried_over`, `changes` (if there was something to compare with), `measure_first` and `results` (name → verdict, for programs; the text gives only the count).

**All the evidence** (the terms of the required clearance, the steps, all paths) is only about requests named in `--request` (a name or a pattern): it is in `details`, bad ones first (`paths` only when there are several). The tool suggests this command in `next`. The `--report` file has everything.

- One function picks the bad pairs for `problems` and for the picture: overlaps first (by volume), then the undecided, then the gaps from the smallest; a threaded pair is not among them.
- `witnesses`, `risks`, `unresolved`, `paths` and the fields below come from `details` (`--request`) and from the report.
- In text, empty values are left out and numbers have up to 4 significant digits (more when a gap would otherwise look equal to the required one); JSON has them as they are.
- `clearance_not_evaluated`: the number of pairs where one body has no `Body`: no clearance was applied, only geometry judged.
- `threaded`: threaded pairs, counted neither as free nor as an obstacle.
- `seats`: pairs that only touched at the start and are clear once the move has left them; only when there are any.
- `mated`: pairs of [`mated`](#overlaps-as-assembled-and-mated) that a path takes apart, with `rest_mm3`, the overlap where they stand; only when there are any.

## Variants

`check --variant NAME` answers about the edited build, like every command: `summary`, `problems`, `results`, `measure_first` are of that build, and `variant` names it at the top. `changes` is against the ordinary build (`compared_with_variant`: `default build`). The `--report` file holds the edited build and says which variant; `--since` carries nothing out of such a report into any run. How to declare variants: [model3d](model3d.md#variants-parameters-own-scenes).

## Overlaps as assembled, and mated

**Overlaps of the assembled product** are checked by themselves: for each state the tool adds a request `assembled:state name`. It looks for pairs of installed bodies that overlap where they stand. Touching is not an error: parts of an assembly are meant to touch.

Bodies that overlap on purpose (a plug in its socket, a press fit) are named in `mated` with the reason:

```python
State("closed", installed=("board", "plug"), mated={("plug", "board"): "the plug is in its socket"})
```

A thread drawn into its hole is an overlap too: name the screw and the part in `mated` (a [`Screw`](#screws) record does this itself). The answer shows the overlap volume of each such pair in `mated`: a sharp rise means that more than the thread went into the part.

A part that stands in another shape than drawn (a squeezed soft one) is better given its [shape in the state](model3d.md#a-bodys-shape-in-a-state) than a `mated` pair or `excluded`.

Bodies of `excluded` take no part in this check. A state used only by requests with their own `scene` is not checked, and the `assembled:` request of a state that does not name all bodies is `unknown`.

**On a straight path** no clearance applies to a `mated` pair, and it is judged by how its overlap changes (turning paths know no `mated`: the overlap blocks them):

| What the move does | Verdict of the pair |
|---|---|
| neither body passes through the other outside what they share at rest: they only come apart (tolerance: a layer as thick as the accuracy of the triangles) | no finding, listed in `mated` |
| it does, but in no pose do they share more than at rest (poses at most 0.25 mm apart, tolerance 1 %) | `at_risk`: one body drags through the material of the other. `new_mm3` is the most it takes outside the overlap at rest in one pose, at `offset_mm`: look there. Fine for a soft lip, not for a rigid part, such as a hook in the way |
| the overlap grows | `blocked`, with the largest `overlap_mm3`, its place and `rest_mm3` |

A pair that shares nothing where it stands is judged as any other pair, seats and clearance included. A pair that does gets no clearance anywhere on its two bodies (counted in `clearance_not_evaluated`). A plug drawn inside a block without a hole shares no more in any pose, so it is `at_risk`, never `clear`. A growth that lasts less than 0.25 mm of travel may be said as `at_risk`. A contact longer than 500 mm is not looked at pose by pose: `unknown`, unless the pair comes apart.

## Paths with turning

A group tilts as it drives onto a stand; a paw on a hinge passes through slots in the bottom. A step gets an angle and an axis:

```python
Step(angle_deg=60, about=(0, 0, 12), turn_axis="+Y")           # a turn only
Step("-X", 15, angle_deg=2.6, about=(0, 0, 0), turn_axis="+Y")  # a move and a turn together
```

- **The axis of the turn** goes through the point `about` along `turn_axis`, a signed axis or any vector `(x, y, z)`. The angle follows the right-hand rule, may be negative and above 360.
- **`about` is in model coordinates, where the axis is at the start of this step.** During a move the axis travels with the group. Give a hinge inside an enclosure that has already moved or turned its new place.
- Move and turn go evenly and together. With a turn, `axis` may also be a vector: `Step((-1, 0, 0.2), 15, angle_deg=…)` is a climb up a slope. A straight step needs no angle and may be in the same path.
- **The whole arc is checked,** not separate poses: a step is split until the largest possible displacement of points between poses is below the gap. Below 0.01 mm of displacement the exact solids in the pose decide: an overlap deeper than 0.01 mm is not missed. An overlap below 0.000001 mm³ is not counted, such as the very tip of a thin needle.
- **`unknown` "the triangles overlap and the solids do not"**: the CAD kernel did not confirm the overlap the triangles show. This is not `clear`: check the pair in CAD or simplify the body.
- **An overlap** is in `witnesses`: `angle_deg` and `offset_mm` are how far the group has turned and moved from the start of the step where the overlap **begins** (to 0.1°). `overlap_mm3` is the volume in that very pose, and it is small: the bodies have only entered each other. The angle of the first touch of a paw on the floor is `angle_deg` of the row with the floor: draw the floor as a body and read this request (`check --request NAME`).
- **Gaps** are in `gaps` (only for paths with turning): all pairs that come closer than 5 mm, tightest first, with the place (`step`, `angle_deg`, `offset_mm`), for `clear` too. `gap_mm` is a lower bound over the whole arc, usually within 0.05 mm of the true minimum (if the search hit the limit of poses, `note` says by how much it may be low); for curved bodies sliding past each other within the accuracy of the triangles it is lower by that accuracy (about 0.1 mm for small parts). For straight steps of such a path `gap_mm` is as for ordinary moves, without a place on the step; for a pair whose boxes do not meet it is the distance between the boxes, which may be much less than the gap of the bodies.
- **Touching** (`note: touches within …`) is `gap_mm` 0 without overlap: a wheel on the floor, a shaft in a bush without play. As with moves, with a `body` it is `at_risk`, without one `clear`. If an overlap not above `limit_mm3` was seen, `note` names its volume.
- **A hinge** (a lid on pins, a paw on a shaft) is checked with any gap, zero too: give the pin's axis in `about` and `turn_axis`, the angle is the travel of the hinge.
- **`unknown` "more than 4000 poses"**: a contact creeps along a long path and every pose would have to be computed, such as a wheel rolling on a floor body. `excluded` removes **the whole body from all checks**: with the floor or a seat go the wall and the stop on it. So:
  - draw what slides by design as a separate body and exclude only that, keeping walls and stops;
  - or make two requests: in the state of the first the floor is `excluded` (the wheel is checked against everything else), in the state of the second the wheel is `absent` and not in `group` (everything else is checked against the floor). Only the wheel–floor pair stays unchecked.
- **The required clearance** follows the same rules as for moves; sizes for shrinkage are taken from the body as it stands in the model.
- `picture --problem` puts the bodies into the found pose. [`challenge`](challenge.md) **does not challenge** such paths and names them in `not_challenged` and `not_checked.turning`; [`disassemble`](disassemble.md) knows straight moves only.
- How the thing **lies** at another hinge angle is for [`rest`](rest.md): make the angle a parameter of `assemble()` and pass `--params`.

## Screws

A screw is described once, as a record in `Scene.screws`:

```python
from agent3d import Screw

Scene(MODEL, instances, screws=(
    Screw("lid_1", thread_mm=3, length_mm=10, head_mm=(5.5, 3),
          at=(12, 8, 30), axis="-Z",        # centre of the seat under the head, and where the screw goes
          through={"lid": 2.5}, into="box",  # what it passes (thicknesses from the head) and where the thread is
          tool_mm=(6, 80), state="closed"),  # diameter and free length for the screwdriver
))
```

`axis` is `"+Z"`, `"-X"` and the like, or any vector, not necessarily one long. Compute it from what tilts the face, `axis=(0, sin(radians(15)), -cos(radians(15)))`, or take it from the face, `axis=tuple(-face.normal_at())`: never round it, a screw a fraction of a degree off its seat is `blocked` with next to no volume. The answers name such a direction by its vector. In [`disassemble`](disassemble.md) and `apart:` every body may also move along the directions of the tilted screws, both ways, as well as along the axes: what is put into a tilted face comes out the way its screws do. A tilted face without a tilted screw gets no such direction.

From the record the tool itself makes:

- **A body** with the screw's ID: head and shank at the full thread diameter, bought, with a thread. Give your own shape in `shape` (axis Z, the plane under the head at z = 0, the shank down, as [bd_warehouse](parts.md#fasteners-and-bearings) builds it) and your own material in `body`. `head_mm` is needed with your own shape too: screwdriver access is computed from it.
- **A place in the states.** Where a state says nothing about the screw, it is installed if `into` and all `through` are, otherwise absent. A state where the screw is already out names it in `absent`: without that it holds the lid.
- **A `mated` pair** with `into`.
- **A request `screw:ID`**: can the screwdriver reach in the state `state`, and does the screw sit right. For access a cylinder from the seat outwards is checked: diameter the larger of head and tool, length the head plus the larger of `tool_mm[1]` and `length_mm` (the screw must get out over its own length). Touching is no obstacle and no required clearance is added: put it into `tool_mm`. What stands in the way is named in the answer beside the body `tool:ID`, that space. `tool_mm[0]` is the shank or bit that enters the slot, not the handle. The request shows in `agent3d list`.
- **Joints for strength**, if loads are declared: a rigid [`Joint`](strength.md#joined-bodies) between neighbours along the screw, where they meet, with the radius of the head. If the project joined this pair at the same place itself (within the radius of the head, or without `at`), its joint is used.

It looks at one state only, the one in which the screw is driven, with the [shapes](model3d.md#a-bodys-shape-in-a-state) of that state.

The same request calls the seating `blocked`, with the reason in `witnesses`, when:

- the head does not rest on the first part of `through` (or the seat is not where stated);
- the thicknesses of `through` do not agree with the model: at the declared depth under the seat the part is not there;
- the thread does not reach `into` or holds nothing (farther than 0.1 mm from the shank);
- `into` or `through` has no hole for the shank (0.75 of the thread diameter is checked over the whole length).

A hole that is too narrow in `through` is found by `assembled:`.

- **A countersunk screw.** In `bd_warehouse` z = 0 is the **top** plane of the head and the length includes the head: count `at` and the thicknesses of `through` from that plane, where it ends up when the cone of the head lies in the countersink (in a countersink wider than the head the screw sits below the surface; with more than 0.2 mm along the axis the answer says the head does not rest). The tool's standard shape has no countersunk head, so pass `shape`. The height in `head_mm` is then the height of the cone. Your shape must not go beyond `head_mm`, `thread_mm` and `length_mm`.
- **Moving with screws.** The thread holds: a screwed-on part, or a lid moved together with its screws, is `blocked` by the overlap. Only a screw that moves alone (`group` is just the screw) comes out of its thread along its axis, judged as a [`mated`](#overlaps-as-assembled-and-mated) pair; its head still locks what it holds down. A screw turns out: `into` across the end of the screw (an end that stands out of a nut drawn with its tapping hole) is no finding. Everything the screw itself passes of `into` beyond the overlap at rest still is: its head under a roof of the same body. The same holds for a threaded body of your own (`Body(thread=True)`) named in `mated`. A part leaves with its screws in a state that names them in `absent`. [`disassemble`](disassemble.md) goes by the same rule.
- **Variants and own scenes.** A variant that edits the screw itself is rejected. When a variant or an own `scene` moves parts, the screw stays where the record says, and `screw:ID` tells if it no longer sits. `screws` are declared only in the main scene: an own scene with another set is rejected.

## What to measure first

`measure_first` names the unmeasured bodies (`measured=False`) whose allowance keeps requests from `clear`, the most useful first. Give the owner this list, not all unmeasured bodies.

**After measuring** correct the size in the model, drop `measured=False` and say how exact the number is: `tol_mm=0.1` for the very part in your hand, the datasheet's ± if another of the same kind may be fitted. Without `tol_mm` a bought body keeps the default ±0.5 mm (`pcb_fr4` 0.3), so two measured neighbours still ask for 1 mm between them.

| Field | Meaning |
|---|---|
| `helps_requests` | requests where measuring this body may remove the finding; they may have other reasons too |
| `may_grow_mm` | how much larger than the model the real part may be towards `towards_body` and still pass. With `shared_with_other: true` it is for two: this body and `towards_body` together may be that much larger, not each |
| `also_measure` | bodies without whose measurement some pairs cannot be decided |
| `already_overlaps_in` | requests where the body overlaps already at the size in the model |
| `gap_mm` | only for the order of [coming apart](#does-it-come-apart): the smallest gap there that waits for this size, towards `towards_body` |
| `also_write_tol_mm` | with it: measuring is not enough, write `tol_mm` too (see After measuring) |

A body that is not in the list may still need measuring: `assembled:` sees only overlaps, so a gap of 0.2 mm beside a body of a guessed size is `clear` there. Declare the move that puts the body in, and the gap is judged with the allowance.

### Sizes without a source

`no_source` lists the bought bodies that do not say where their sizes come from (threads and wires aside). **The tool cannot know whether a drawn part is like the real one:** a hole pitch from memory passes every check, and the board does not fit. Look for the maker's drawing of each before you lay out, and write it down: `Body(source="https://…/drawing.pdf")` or `source="calliper"`. The list is no verdict and leaves `summary` as it is; before printing it should be empty, or the owner should know what is on it.

## What it does not prove

- **Coming apart** is judged for [straight moves](#does-it-come-apart) only; no hand, no tool, no room to hold the part.
- **Movement** is paths of declared steps: moves and [turns](#paths-with-turning) of the whole group as one rigid body. Several hinges at once, the order of the whole assembly (except the straight moves of [`disassemble`](disassemble.md)), a hand and the flexing of [wires](wires.md) are not checked; of tools only the straight access of a screwdriver to [screws](#screws).
- **Completeness:** only what `model3d.py` declares is checked.
- **Accuracy:** the clearances are typical, not your printer's; the accuracy of the CAD kernel is not established.
- **Gaps** of bodies with curved surfaces are understated by the accuracy of the triangles, which grows with size. For spheres and cylinders up to 50 mm it is about 0.1 mm per pair, for splines and flattened bodies of that size up to 0.7 mm, for such bodies about a metre in size up to 5 mm. An extra `at_risk` of large curved bodies may come from this: check the distance in CAD. Gaps are measured up to 20 mm: `gap_mm` 20 means "20 or more".
- **Touching on the way.** If bodies come closer than that accuracy, exact solids decide in a few poses of the path. An overlap thinner than the accuracy between these poses may go unnoticed, and the answer shows `gap_mm` 0. To keep such an answer from being `clear`, give the bodies a `body`: then a required clearance applies and it is `at_risk`.
- **A body must be closed.** An inside-out body and a surface without volume give `unknown`.
