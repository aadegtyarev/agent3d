# disassemble: in what order it comes apart

[Guide](../project-guide.md) · [model3d.py](model3d.md)

```sh
uv run agent3d disassemble --state closed
```

How the product in this state comes apart by straight moves along the axes, [its own too where it stands tilted](#a-tilted-product). Assembly is the same order reversed. [`ready`](ready.md#does-it-come-apart) asks this by itself; this command answers about any state, every step with its gaps, and it alone also tries, for a body that is held, [a short shift and then out](ready.md#the-moves-it-tries): `ready` calls such a knot `unknown`.

- **`--body PATTERN`** (a body ID or pattern such as `'wheel*'`, a comma list, may be repeated) asks about the named bodies only: `steps` are theirs and what each waits for (those in its way, the group it leaves), in the order the whole run takes them, with the same `after` and `stuck`; `not_held` only of them; the rest of the state stands where it stands. The biggest body is not asked at first, so a direction that it blocks is not followed; when a named body ends stuck that way, the whole order is taken (on the kept answers) and the named bodies are answered from it, so a body that only moving the biggest frees is not called stuck. The check of a line of `ready` about a state taken apart is this command with the bodies of the line, so after an edit ask that, not the whole state.
- **It reuses `ready`.** The answers that `ready` keeps for this state (`.cache/apart.MODEL.json`, what the bodies meet) are read and added to, so a repeat after an edit judges only what the edit touched; the same file serves the pass without the search that gives `not_held`. The answer is the one of a run from nothing.
- `verdict` in one line: `everything comes apart`, `stuck: …`, `one body: nothing to take apart`, or with `--body` `NAMES: come out` (`bodies` lists them).
- `not_held`: [parts that nothing holds](ready.md#is-every-part-held) (`bodies`, `leaves`), as `ready` says them; declare the fastening and the row goes.
- **The biggest body stays to the end** while another can be taken: the others are taken out of it, and assembly begins with it.
- `steps` in order: what to take (`bodies`), where (`axis`, `stroke_mm`), what must be taken before (`after`). A step's `result` is `clear` or `at_risk`; with the latter `at_risk` names the bodies and the reason: the gap is below the required clearance, or the clearance is unknown (such as an unknown material). Such a pair does not count as an obstacle.
- `knots`: what holds the rest, as [`ready`](ready.md#does-it-come-apart) names it: `bodies`, `axis` with the fewest obstacles, `pairs` (who is in the way and why). They are not moves: nothing is taken "through" them in `steps`.
- A step with `together: true` takes two bodies that hold only each other in that direction: nobody declared them a group. If no axis parts them, they are a knot and stay in `stuck`.
- A step over a [`snaps` pair](declare.md#how-two-bodies-part-anyway) is `at_risk` with the reason. A step of [several moves](ready.md#the-moves-it-tries) holds `moves` as `[axis, mm]` (`axis` and `stroke_mm` are the last one) and, from your request, `request`.
- `stuck`: who remains and what is in its way in each direction, with the reason: `overlap`, `more overlap than at rest` (a `mated` pair), `no_pose_witness`, `CAD error` (could not be decided). It is either a real lock, or a move the tool does not know: a turn, a bend, sideways and then up. Only single bodies are named: what is in the way of a whole group `stuck` does not show.
- Pairs of `mated` are not named in `at_risk`: no clearance applies to them.

## A tilted product

A robot leaning on its station by 1.5° needs no declaration: the tool reads the directions from the flat faces. When at least a quarter of the bodies (and two) have their largest faces at one tilt, every body and group may also move along the six axes of that frame, with the short shift (a tilted body is shifted along the tilted axes only). Such a move is judged on a copy of the state turned back, so gaps and results are those of the straight product; `axis` and `moves` are vectors of the scene. The axes of the scene are tried first.

Not found: a tilted part or subassembly that is less than a quarter of the bodies (it moves along the axes of the scene and of [tilted screws](declare.md#screws)). Then the answer is `blocked`, not `clear`.

What to declare in the model:

- The group comes from `group` of requests without their own `scene`: declare as a request what is taken off together; or from [`GROUPS`](sketch.md), which only orders the steps (a complete group that is free leaves whole before its parts, then its parts within it, nested; one that cannot leave whole comes apart as without `GROUPS`). Once a group is out, it is taken apart the same way (its steps say `within` which group); what is one piece is a [`Pair`](ready.md#does-it-come-apart) `glued`.
- **[Wires](wires.md) made by `cad.wire`** are left out by themselves (`wires_ignored`). Anything else flexible gets [its shape in the state](model3d.md#a-bodys-shape-in-a-state) or goes into `excluded` of it, otherwise it locks its neighbours.
- **What is drawn overlapping** (a screw in its hole, a plug in its socket) is named in `mated`: otherwise the pair locks both bodies. A direction is free for such a pair only if on the whole way neither passes through the other outside what they share in place, as for a pair that [`ready`](declare.md#overlaps-as-assembled-and-mated) finds no fault with (tolerance: a layer as thick as the accuracy of the triangles). A thread opens only for its screw moving alone, as in `ready`: the screws come out first.

Solder and tightening are not modelled, and glue only as a [`glued` pair](declare.md#how-two-bodies-part-anyway): without it the answer "takes off" a glued body.

A direction found here can be moved into a request: `Operation("take off", (Step(axis, stroke_mm),))`, and [`ready`](ready.md) watches it after edits.

The order of assembly as pictures to print: [`picture --assembly`](picture.md#the-order-of-assembly).
