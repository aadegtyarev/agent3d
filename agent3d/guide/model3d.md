# model3d.py: what a project must give

[Guide](../project-guide.md)

`load()` returns `(scene, states, requests)`. A [minimal file](../project-guide.md#a-minimal-model3dpy) runs as it is. The folder of the file goes into `sys.path`, so a model next to it is imported with an ordinary `import`. `agent3d list` shows what is declared: models, states, bodies, requests, sheets, variants, parameters, cases of loading.

## Bodies

- **All bodies, the bought ones too,** in one coordinate system, in millimetres.
- **Stable IDs.** `Instance.id` does not change between revisions: reports are compared by it. `MODEL` is the product's name without a revision number, otherwise `--since` refuses to compare.
- **The real shape.** Declare a CAD body with `cad.solid(id, shape, body)`: the bounding box and the version come from the shape. A box (`Instance` with `bounds` only) is fine where the part really is a box: a rounded battery given as a box catches on corners it does not have.
- **Making solids:** `cad.box(x0, x1, y0, y1, z0, z1)`, `cad.cylinder(diameter, z0, z1)` (on the Z axis), and any build123d operation on them: `-`, `+`, `fillet`.
- **A moved copy:** `cad.moved(instance, axis, mm, id=None)`, `axis` `"+X"` to `"-Z"` or a vector; `id` names the copy, else it keeps the ID.
- **What a body is made of:** `Body(material=..., made=...)`.

| Field of `Body` | Meaning |
|---|---|
| `made` | `printed`, `bought`, `machined` or `virtual`; another value is rejected |
| `process` | how a `printed` body is printed: `filament`, the default and the only one known. Clearances, mass by layers, `printing` and `export 3mf` are all about filament. A resin or moulded part for now: `made="machined"` with its own `tol_mm`, `size_tol_mm` (for `stack`) and `mass_g`. It is then checked for assembly; do not ask `printing` about it, the rules there are filament's |
| `material` | printed `petg`, `pla`, `abs`, `tpu`; bought `bought_generic`, `pouch_cell`, `cell_18650`, `pcb_fr4`; the full list is `agent3d/materials.json`. With an unknown material the answer is never `clear`, unless a machined part names its tolerance class |
| `it_grade`, `iso2768` | for `machined`: an ISO 286 grade, or `f`, `m`, `c` of ISO 2768; without them and without numbers of the material the pair is `unknown` |
| `size_tol_mm` | the ± of any size of this body, read by [`stack`](stack.md) only |
| `material_data` | your own numbers, shaped like an entry of the reference (below) |
| `hole` | for a printed body: `True` for contact by a hole, `False` by a surface |
| `thread` | `True` for a thread |
| `print_down` | the side of a printed body that goes on the bed: `"-Z"`, `"+X"`… or three numbers; see [printing](printing.md) |
| `power_w`, `max_c`, `sink`, `surface_cm2` | heat given off, the highest temperature allowed, where the heat goes by touching, the area of fins, for [`heat`](heat.md) only; changing them recalculates nothing else |
| `electronics` | `True` or `False`: is it one of the electronics that [the page](picture.md#the-buttons-of-views) can show alone; without it the page tells by wires, board material and `power_w`. Changing it recalculates nothing |
| `color` | `"#c8403c"`, the colour in [picture and view](picture.md); without it a palette colour that tells neighbours apart. Changing it recalculates nothing |
| `print_color` | `"#f4f4f2"`, the colour of the plastic where `color` only tells bodies apart in pictures; without it `color`. [Plates](printing.md#export-3mf) and `parts` go by it |
| `base_mm` | `{ID: (mm, why)}`: [a shorter length for shrinkage in one pair](declare.md#a-base-for-one-pair) |
| `mass_g`, `fill` | weighed or datasheet mass; without it `fill`, the share of the volume filled with material (0…1), or `print_settings`. Needed for masses only, as in [`rest`](rest.md) |
| `print_settings` | walls, solid layers and infill of a printed body, instead of `fill`: [printing](printing.md#print-settings-of-a-body) |
| `measured` | `False`: the size or position is not measured, so 1 mm (or your `unmeasured_mm`) is added to the required clearance |
| `source` | where the sizes of a bought body come from: a link to the drawing of this very model, or `"calliper"`; leave it out for sizes from memory: [`check` lists them](check.md#sizes-without-a-source). Changing it recalculates nothing |
| `drawn_margin_mm` | the part of that allowance already drawn into the model, so it is not counted twice |

`material_data` is merged with the reference by top-level key: a key you give replaces the reference's value, the others stay. So your `force` replaces the whole `force` of the reference. If neither has a number, the pair is `unknown`. The clearance reads the upper keys, strength reads `force`:

```python
material_data={"surface_mm": 0.1, "shrink_xy": 0.003, "force": {"youngs_mpa": 2000, "poisson": 0.38}}
```

A wire is a body too: [`cad.wire`](wires.md).

## States

A state speaks of every body of the scene, otherwise it is rejected:

- `installed`: what is in place;
- `absent`: what is not, and why: a lid taken off, a connector unplugged.

A body that is in place but is no obstacle (a wire that leaves with its module) is also named in `excluded`, with the reason.

Each state gets an [`assembled:` request](declare.md#overlaps-as-assembled-and-mated) by itself. Bodies that overlap on purpose are named in [`mated`](declare.md#overlaps-as-assembled-and-mated).

The states that hold most are also [taken apart](check.md#does-it-come-apart). What two bodies are to each other (glued, sliding, snapping, [held](check.md#is-every-part-held) by something not drawn) is said once in `Scene(pairs=…)`, see [pairs](declare.md#how-two-bodies-part-anyway): a glued or sliding pair touches: no clearance is asked of it, an overlap is still a finding unless it is in `mated`.

## A body's shape in a state

A soft part is drawn as printed and stands squeezed; a sprung part stands lower. `State(..., shapes={ID: solid})` gives a body the solid it is in that state, in the coordinates of the scene: another shape, or the same one elsewhere. Its `Body` stays. A few states describe a stroke; the tool neither bends anything nor computes forces.

```python
"""A cup on a soft cushion: uv run agent3d check"""
from build123d import Pos

from agent3d import Body, Operation, Scene, State, Step, cad


def load():
    petg = Body(material="petg", made="printed")
    frame = (cad.box(-12, 12, -8, 8, -2, 0) + cad.box(-12, -11, -8, 8, 0, 20)
             + cad.box(11, 12, -8, 8, 0, 20))
    cup = cad.box(-8, 8, -8, 8, 10, 14)
    cushion = cad.box(-8, 8, -8, 8, 0, 10)          # as printed
    buckled = cad.box(-9.8, 9.8, -8, 8, 0, 4)       # after 6 mm of fall: lower and wider
    parts = (cad.solid("frame", frame, petg), cad.solid("cup", cup, petg),
             cad.solid("cushion", cushion, Body(material="tpu", made="printed")))
    names = tuple(part.id for part in parts)
    states = {"rest": State("rest", names),
              "fallen": State("fallen", names,
                              shapes={"cushion": buckled, "cup": Pos(0, 0, -6) * cup})}
    # assembled:fallen finds what the buckled cushion runs into; a short move tells the gaps.
    room = dict(state="fallen", group=("cup", "cushion"), limit_mm3=0,
                paths=[Operation("up", (Step("+Z", 5),))])
    return Scene("cup", parts), states, {"fallen:room": room}
```

- **Looked at in the state:** `check` (moves, `assembled:`, also in the request's own `scene`; `screw:` in the state the screw is driven in; `wire:` checks the ends in every state that holds the wire and shapes an end body), [`challenge`](challenge.md), [`disassemble`](disassemble.md), [`rest`](rest.md), [`heat`](heat.md), [`stack`](stack.md), [`sight`](sight.md), [`drop`](drop.md), [`export mujoco`](export.md), and [`picture`](picture.md) and `view` with `--state` (without it, when there are several states, every body is drawn as drawn).
- **As drawn:** [`printing`, `parts`, `export 3mf`](printing.md) and [`drawings`](drawings.md): that is how it is made. [`strength`](strength.md) computes the drawn body too and names it in `shapes_not_used`.
- `assembled:` judges overlaps only, not clearances. For the gaps of a buckled state add a short move request in it, as `fallen:room`. Nothing is checked between two states.
- A [variant](#variants-parameters-own-scenes) that edits the body edits its shapes too (`grow_mm` needs a box). A wire and a screw cannot have shapes. A body installed nowhere in the state cannot either.
- A request whose own `scene` draws a body differently from the main scene cannot use a state that gives that body a shape: it is refused. Give the request a state of its own.
- The mass of a body without `mass_g` follows the volume of the state's shape: give `mass_g` to a soft part.

## Requests

A request is `dict(state, group, paths, limit_mm3)`: a state, the group that moves together, its paths, and the overlap volume that is not yet an obstacle (usually 0 or 1).

- **Servicing:** paths in order of preference, one free path is enough.
- **A connector:** one request with six paths and `every_path=True`; the answer lists the free sides in `free_paths`.
- **Without `every_path`** the search stops at the first clear path. A request is `clear` if one side is free: read `free_paths`.

A path is an `Operation(name, steps)`.

- `Step("+Z", 30)` is a straight move of 30 mm.
- `mode="shift"` only repositions the group. The shift itself is not checked, its end is checked by the next step, so a path cannot end with a shift.
- A step with `angle_deg` [turns](declare.md#paths-with-turning).

## Screws

Declare each screw once, as a [`Screw` record](declare.md#screws) in `Scene.screws`.

## The printer

`PRINTER = Printer(...)` in `model3d.py`, once for all models: [printing](printing.md#the-printer).

`NOT_NEEDED = {"drop": "why"}`: the checks the product does not need, so that `check` stops [reminding of them](check.md#what-has-not-been-checked).

## Loads

`joints`, `loads` and `limits` of `Scene` are for [strength](strength.md#declaring-loads), which shows a whole file.

## Tolerance chains

`Scene(chains=(Chain(...),))` and, on a body, `size_tol_mm`, the ± of any of its sizes: [stack](stack.md). Neither changes what other commands answer.

## Fields of view

`Scene(drop=Drop(...))`, for what may be dropped: [drop](drop.md). `Scene(sights=(Sight(...),))`, for cameras and range sensors: [sight](sight.md). It changes nothing other commands answer.

## Heat

`Scene(heat=Enclosure(...))`, `State.power_w` and the heat fields of bodies: [heat](heat.md).

## Names

**Names of module-level functions and constants are unique across the whole project:** `LID_WALL` and `TRAY_WALL`, not `WALL` in every file. The [cache](parts.md#the-cache-of-parts) finds a part's dependencies by name, so an edit of another `WALL` would rebuild this part for nothing. A part never goes stale because of such a match.

## Variants, parameters, own scenes

**What-if variants** are lists of edits, run with `--variant name`:

```python
VARIANTS = {"board_thicker": [dict(instance="board", axis="+Z", grow_mm=3.0)],
            "board_moved": [dict(instance="board", axis="-X", move_mm=2.0)]}
```

- An edit names a body, a signed axis and either `grow_mm` or `move_mm`.
- `move_mm` moves any body; `grow_mm` only a body that is exactly a box.
- One edit per body in a variant. A [screw](declare.md#screws) cannot be edited.
- The answer is about the edited build; [`check`](check.md#variants) also says what differs from the ordinary one.

**Sizes as parameters.** `assemble(params)` returns the same `(scene, states, requests)` as `load()`; `PARAMETERS = {name: description}` is what `list` shows. It is run with [`--params`](cli.md#another-build---params):

- `params` is the JSON object of `--params`, only what was given: the project holds the defaults, and `load()` is normally `return assemble({})`.
- Refuse an unknown name or a bad value with `ValueError`: its text becomes the answer (code 2).
- `Scene.model` does not change with the parameters, or reports are not compared.

```python
PARAMETERS = {"wall": "thickness of the walls, mm"}


def assemble(params):
    unknown = set(params) - set(PARAMETERS)
    if unknown:
        raise ValueError(f"unknown parameters: {sorted(unknown)}")
    wall = float(params.get("wall", 2.0))
```

**A request's own scene:** `scene` in the request, made of bodies with the same IDs.

**Sheets of pictures:** [`SHEETS`](picture.md#sheets-of-several-views).

## Several models

Variants of a product or concepts live in one `model3d.py`: instead of `load()`, a dictionary `MODELS` of functions without arguments, each returning `(scene, states, requests)`. `load()` together with `MODELS` is an error. The file runs as it is:

```python
"""Two enclosures: uv run agent3d check"""
from functools import partial

from agent3d import Body, Instance, Scene, State

PETG = Body(material="petg", made="printed", hole=False)


def assemble(name, board_x):
    parts = (Instance("wall", (0, 2, 0, 20, 0, 10), body=PETG),
             Instance("board", (board_x, board_x + 10, 0, 20, 0, 2), body=PETG))
    return (Scene(f"box-{name}", parts),
            {"closed": State("closed", installed=("wall", "board"))}, {})


MODELS = {
    "wide": partial(assemble, "wide", 5),
    "tight": partial(assemble, "tight", 1),   # the board goes into the wall
}
```

```sh
uv run agent3d check --report reports       # all models in turn
uv run agent3d check --since reports        # after an edit
uv run agent3d check --model tight          # one model, the whole answer
uv run agent3d check --model tight --request assembled:closed
```

Many models of one kind: `MODELS = {n: partial(assemble, {"concept": n}) for n in CONCEPTS}`. **Not a `lambda` in a loop:** `{n: lambda: assemble(n) for n in CONCEPTS}` reads the variable when called, so every name would check the last model; two entries with one function are rejected (code 2).

- **Functions of `MODELS` do not change module variables:** the models are built in one process, and the change would reach the next ones.
- A name in `MODELS` is the name of a report file, so names that differ only in case are rejected. Each model has its own `Scene.model`, which does not change between revisions.
- **`--model NAME`** is in all commands. Without it only `check` and `strength` take all models; the other commands, and `--request`, `--case`, `--body` and `--variant` of these two, are refused (code 2) with the names in `models`. `list` without `--model` names the models.
- **`--params` does not work with `MODELS`** (code 2): add the other build as a model.
- **`--timeout`** is per model, not for the whole run.

**The answer over all models:**

- `summary` (counts over all), one table `problems` with a `model` column, `failed` (models that did not build; also in `problems` with `failed`), a table `models` (model, number of bodies, counts by verdict);
- `changes` of all models with a `model` column (with `--report` or `--since`), `report` (the folder of reports), and `notes`: what not every model has (`never_installed`, `recalculated_all`, `no_earlier_report`, `old_report`);
- the evidence is in the model's report, or in the answer with `--model` and `--request`.

**Reports:** `--report FOLDER` writes `NAME.json` per model, `--since FOLDER` reads them. The answer and report of one model name it in `model_name`. A new model has no report in the `--since` folder: it is computed whole, with `no_earlier_report` in `notes`. With `--model` it is a file, `--model tight --report reports/tight.json`, or the folder: a path that is one or does not end in `.json` means `reports/tight.json` in it (`--report` makes the folder; `--since` without that file computes the model whole).

**A model that did not build** does not stop the others: it is in `failed` and in `problems` with the reason, and the exit code is 2. Its report of the previous run in the `--report` folder is renamed to `NAME.json.old` (`old_report` in `notes`), so that it does not pass for a fresh one.
