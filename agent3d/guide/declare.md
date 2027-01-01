# Screws, turns and pairs: what `model3d.py` declares for `ready`

[Guide](../project-guide.md) · [ready](ready.md)

## How two bodies part anyway

Said once, in the scene: `Scene(…, pairs=(Pair("ski", "body", "glued", "PTFE tape"),))`, `Pair` from `agent3d.scene`.

| Kind | Meaning |
|---|---|
| `glued` | the first is glued or moulded into the second: one body, with all that is glued to either |
| `slides` | they touch by design (a rail, a ball in its cup, a tyre on its hub) |
| `snaps` | one gives way (a catch) |
| `held` | something not drawn keeps them together; ways and gaps are judged as without it |
| `accepted` | a gap below the required one that you keep: `Pair("lid", "rail", "accepted", "tried on a print", gap_mm=0.2)` |

- `glued` and `slides` mean **touch**: no clearance is asked, but an overlap, at rest or growing on a move, is a finding unless the pair is also in `State.mated`; so is an overlap at rest of a `snaps` pair. A meant press fit goes into `State.mated` with its depth in mm (`"0.3 mm press fit"`), also when the pair is declared `glued`, `slides` or `snaps`: `mated` wins, the overlap is accepted at rest by that depth, and on the way apart the pair is judged as `mated` (a `snaps` pair only lets the order part it by hand). Their touch is accepted anywhere between the two, not only where it was meant.
- `snaps` counts only for the order of disassembly, which may then drive one into the other; requests judge the pair as before. Name only the pair meant. Whether a cantilever snap holds is judged by the plugin `snapfit` from the `params` of the pair ([below](#params-for-plugins), [strength](strength.md#a-snap-fit)).
- `accepted` moves a gap of the two no smaller than `gap_mm` (to two places) from `problems` to `accepted`. A smaller gap, an overlap or an unknown stays a finding. Do not accept in a comment of the model: the tool cannot read it.
- **A finding of one body** is accepted on its `Body`: `Body(..., accepted={"thin": (0.55, "a hook, computed")})`, the kind of the finding and (the worst measure accepted, why). Kinds: `thin` (mm, the wall `thin` and `ready` show), `lost_wall`, `narrow_gap` and `small_base` (mm, mm2: worse below), `bridge`, `overhang`, `in_air` and `too_big` (mm: worse above), the names `printing` gives. The finding stays accepted, counted only under `accepted`, while the measure is no worse (to the places the line shows); a worse one is shown again with the value named: `thin: hook: wall 0.45 mm (accepted 0.55) over ...`. A kind not in the list is refused with the nearest, and so is an empty `why`. Only the owner accepts, in writing: write it after they said so, never to quiet a line.
- `State.mated` is for what is so in one state only. A screw and its `through` are asked no gap ([`screw:`](#screws) looks at the hole).

### Params for plugins

`Pair(part, to, kind, why, params={"inward": "-X", "load": 2})`: what a plugin that judges pairs of this `kind` reads (numbers, strings, tuples of them; anything else is refused when the model is read). The checks of the tool ignore it. A plugin with `KIND` and `check_pair(model, pair, known)` is asked for each such pair in each state where both bodies stand, by `ready` (answers kept, a repeat asks nothing), `quick` (the pairs an edit touched) and `agent3d run NAME [PART TO] [--key=value ...]`, which tries other params without editing the model. Write one in `plugins/NAME.py`; the contract is in `agent3d run --help`. It may read only the pair, its two bodies, the bodies in `known["near"]`, the state and `known`: its kept answers do not see anything else. A plugin with `check(model)` reads what it likes and runs at every `ready`; for speed, judge pairs with `check_pair`. `params["state"]` (a name or a tuple of declared states; another name is refused) limits a pair to those states. A `KIND` that is no kind of a pair is refused; a kind that no pair of the project has is said under `not checked`. Without it a pair is judged in each state where both bodies stand, and a plugin may leave `known["out"]` (the way the part leaves) to the tool. The time limit of `--timeout` per pair is soft: it cannot interrupt one long call inside the CAD kernel, so on a big mesh a pair may run past it.

## Overlaps as assembled, and mated

For each state `assembled:NAME` looks for installed bodies that overlap where they stand (touching is no error; `excluded` take no part). A state used only by requests with their own `scene` is not checked, and one that does not name all bodies is `unknown`.

A meant overlap (a plug in its socket, a press fit) is named with the reason: `State("closed", installed=("board", "plug"), mated={("plug", "board"): "2 mm of the plug in the socket"})`. A [`Screw`](#screws) does this for its thread; a thread drawn by hand needs it. A sharp rise of the volume means more than the thread went in. A squeezed soft part is better given its [shape in the state](model3d.md#a-bodys-shape-in-a-state).

On a straight path a `mated` pair has no clearance and is judged by how its overlap changes (turning paths know no `mated`: the overlap blocks):

| What the move does | Verdict |
|---|---|
| they only come apart | no finding, listed in `mated` |
| one drags through the other outside what they share at rest, never sharing more than at rest | `at_risk`: `new_mm3` at `offset_mm`; fine for a soft lip, not for a rigid hook |
| the overlap grows | `blocked` |

A growth shorter than 0.25 mm of travel may read `at_risk`; a contact longer than 500 mm that does not come apart is `unknown`. A plug drawn in a block without a hole is `at_risk`, never `clear`.

## Paths with turning

A step with an angle and an axis: a lid on a hinge, a group tilting onto a stand.

```python
Step(angle_deg=60, about=(0, 0, 12), turn_axis="+Y")           # a turn only
Step("-X", 15, angle_deg=2.6, about=(0, 0, 0), turn_axis="+Y")  # a move and a turn together
```

- The axis goes through `about` along `turn_axis` (signed or a vector), right-hand rule. `about` is in model coordinates **where the axis is at the start of this step**: give a hinge inside a part that has moved its new place. `axis` may be a vector, with a turn or in a straight step: declare as it is the way that `disassemble` found for a tilted product, such as `Step((0, 0.6018, -0.7986), 7)`.
- The whole arc is checked. An overlap deeper than 0.01 mm is not missed; below 0.000001 mm³ it is not counted. `witnesses` give `angle_deg`, `offset_mm` where an overlap begins (its volume there is small).
- `gaps` lists pairs closer than 5 mm, `gap_mm` a lower bound over the arc, usually within 0.05 mm (`note` if the limit of poses was hit; curved bodies sliding together: about 0.1 mm lower); for boxes that do not meet on a straight step of such a path it is the distance of the boxes. Touching is `at_risk` with a `body`.
- `unknown` "the triangles overlap and the solids do not": not `clear`, check in CAD. `unknown` "more than 4000 poses" (a wheel rolling on a floor): draw what slides as its own body and `excluded` only it (excluding removes a whole body from all checks), or two requests, one with the floor excluded, one with the wheel absent.
- `challenge` does not challenge turning paths; `disassemble` knows straight moves only; how it lies at another hinge angle is for [`rest`](rest.md) with `--params`.

## Screws

```python
from agent3d import Screw

Scene(MODEL, instances, screws=(
    Screw("lid_1", thread_mm=3, length_mm=10, head_mm=(5.5, 3),
          at=(12, 8, 30), axis="-Z",        # centre of the seat under the head, and where the screw goes
          through={"lid": 2.5}, into="box",  # what it passes (thicknesses from the head) and where the thread is
          tool_mm=(6, 80), state="closed"),  # diameter and free length for the screwdriver
))
```

`axis` is `"+Z"`, `"-X"` … or a vector computed from what tilts the face (`axis=tuple(-face.normal_at())`), never rounded. Tilted screws also give `disassemble` and `apart:` their directions.

The record makes: **a body** with the ID (your `shape`: axis Z, seat plane at z = 0, shank down, as [bd_warehouse](parts.md#fasteners-and-bearings) builds it; `head_mm` is needed with it too); **its place in states** (installed where `into` and all `through` are, unless the state names it in `absent`, which a state with the screw out must do); **a `mated` pair** with `into`; **a request `screw:ID`** in `state`; and, with loads, [joints](strength.md#joined-bodies) along the screw unless the project joined that pair there.

`screw:ID` checks access (a cylinder from the seat outwards: the larger of head and tool across, head plus the larger of `tool_mm[1]` and `length_mm` long, no clearance added; what is in it is named beside `tool:ID`) and seating. `blocked` with a reason when the head does not rest on the first of `through`, the thicknesses disagree with the model, the thread does not reach `into` (farther than 0.1 mm from the shank) or `into`/`through` has no hole (0.75 of the thread across, over the whole length). A hole too narrow in `through` is found by `assembled:`. It looks at one state only.

- **Into a heat-set insert:** `screws` says `clearance or insert` for a hole the thread cannot cut. Draw the insert (bd_warehouse, or a tube) as a body with `Body(made="bought", thread=True)` and give it as `into`; the screw then goes into that body, not into the print.
- **Countersunk:** pass `shape`; in bd_warehouse z = 0 is the top of the head and the length includes it, so count `at` and `through` from there, `head_mm` height being the cone's. Your `shape` must not go beyond `head_mm`, `thread_mm` and `length_mm`.
- **Moving:** the thread holds, so a screwed part, or a lid moved with its screws, is `blocked`; only a screw moving alone leaves its thread, along its axis, and its head still locks what is under it. The same holds for a threaded body of your own (`Body(thread=True)`) named in `mated`. To take a part off, name its screws in `absent`.
- A variant may not edit the screw; when a variant or own `scene` moves parts the screw stays. `screws` belong to the main scene only.

## A base for one pair

Shrinkage and expansion are counted over a body's largest dimension. When something beside the gap holds the parts in place (a rib, a slide, a screw), say the shorter length on either body:

```python
Body("petg", "printed", base_mm={"cup_strip": (32, "the strip holds the rear in place, 32 mm long")})
```

It holds for every gap between the two, in every state and along the whole way, also after the part has left what held it: if that is not true, do not declare it. It is your claim, nothing proves it, so `ready` and `disassemble` repeat it in `declared_bases`. Copies need their own names in `base_mm`; a name the scene does not have is an error.

