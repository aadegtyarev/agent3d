# drop: is there enough soft travel before anything hard

[Guide](../project-guide.md) · [model3d.py](model3d.md)

A thing that is dropped survives when something soft squashes before something hard meets the floor. `drop` asks this of every direction of the fall, not of the ones you thought of.

```sh
uv run agent3d drop
uv run agent3d drop --state assembled --json
```

## From a model to the answer

A block in a hollow TPU shell, 10 mm from the outer face to the block, 3 mm of it the wall.

```python
"""A block in a soft shell: uv run agent3d drop"""
from agent3d import Body, Drop, Scene, Soft, State, cad
from agent3d.scene import Pair


def load():
    core = cad.box(-20, 20, -20, 20, -20, 20)
    shell = cad.box(-30, 30, -30, 30, -30, 30) - cad.box(-27, 27, -27, 27, -27, 27)
    parts = (cad.solid("core", core, Body(mass_g=200)),
             cad.solid("shell", shell, Body("tpu", "printed", fill=1)))
    fall = Drop(height_mm=700, travel_mm=7, soft=(Soft(("shell",), wall_mm=3),),
                limit_g=150, efficiency=0.7)
    scene = Scene("block", parts, drop=fall,
                  pairs=(Pair("core", "shell", "glued", "the core is cast in"),))
    return scene, {"built": State("built", installed=("core", "shell"))}, {}
```

`uv run agent3d drop` answers `enough`: the least travel is 7 mm, on the faces, and (700 + 7) / (0.7 × 7) = 144 g is under 150.

## The travel

The floor is a flat plane and the thing falls without turning. It first meets the outermost point in that direction; soft bodies give way; **the first hard point to reach the plane ends the travel**. Every installed body that is not named in `soft` is hard: screws, wires and `excluded` bodies too; `made="virtual"` is left out.

The least travel over **all** directions is found exactly (with `wall_mm` see [walls](#walls)), on the triangles (curved surfaces count against you by up to `curved_mm`): it is at a face of the convex hull of the assembly, or at the edge of the 45° cone of a sprung group (sampled every 0.02°, off by less than 0.1 mm on a metre-wide thing). So a design that is exactly at the number on a curved surface reads `short` by up to `curved_mm`.

## Declaring a fall

`Scene(drop=Drop(...))`:

| Field of `Drop` | Meaning |
|---|---|
| `height_mm` | height of the fall |
| `travel_mm` | the soft travel you ask for, in every direction |
| `soft` | the `Soft`s; a body is named once |
| `limit_g` | the largest g allowed; left out: only the travel is judged |
| `efficiency` | without `force`: peak g is taken as `(height_mm + travel) / (efficiency × travel)`, such as 0.7 for a buckling lattice. It is your assumption: check it on a press |
| `state` | the state whose bodies are in place; left out: the only one, or `--state` |

| Field of `Soft` | Meaning |
|---|---|
| `bodies` | IDs. Without `axis` each is squashed by itself; with `axis` they move together |
| `force` | ((mm, N), …): force against how far it has given, straight between the points, from (0, 0) unless a point at 0 mm says otherwise (a preload). Of **one** body; of the whole group with `axis`. The one curve is used from whichever side the body is hit |
| `travel_mm` | how far it gives, from where the floor first meets it; then it is hard. Left out: the last mm of `force` |
| `wall_mm` | of a squashed body: the thickness that never squeezes away, such as the wall of a hollow shell. A hard body is reached that much sooner wherever the flattened wall may come between it and the floor; walls add up. See [walls](#walls) |
| `axis` | of rigid bodies on a spring or a cushion: the way they move when they give, "+Z" or a vector |

**Say how far each soft body gives**: `travel_mm`, `force`, or `wall_mm` alone (a hollow shell that collapses until its wall); a `Soft` with none of them is refused. With `wall_mm` alone the rest of its own thickness counts as travel.

Travels in series do not add up: of a tyre on a sprung hub the first one used up ends the fall.

**A sprung group** (a ball in a cup on a cushion) gives only when the floor pushes within 45° of its axis; friction in the guide is neglected. At an angle a between the push and the axis, giving s along the axis lets the floor come s·cos a nearer and takes s of the travel; the force on the floor is F(s) / cos a. Beyond 45° the group is hard. After `travel_mm` it is hard. Whether it hits something while it moves is for `check`.

## Walls

Squashing moves a soft body straight towards the thing, along the direction of the fall. So the wall of X counts for a hard Y in the directions where some point of X, moved so, meets Y. This is asked of their **boxes** along the axes (of a sprung Y: swept over its travel; of X: over the travel of every sprung group, as the tool does not know what carries it), so it errs on the safe side: with boxes that overlap, as of a shell and what it holds, the wall counts in every direction. A row names the walls it counted (`walls_mm`): if one of them plainly cannot get there, its box is wider than the body (a button, a hook), so draw that piece as a body of its own. Boxes that only touch do not count where the wall would be beside or behind.

The least travel stays proven on the faces of the hull. The travel jumps where the wall starts to count, on the edges of the cone of the two boxes; these are sampled every 0.05°, so there it may be said too large by up to 0.0005 of the size of the thing (0.1 mm on 200 mm).

## The g

| `g_from` | The number |
|---|---|
| `force curves` | every soft body the floor reaches has `force`, and every body has a mass: the plane goes on by d until the springs have taken m·g·(H + d), each from the moment it is reached; `g` is the largest total force on the floor / (m·g) |
| `assumed efficiency 0.7` | `g` = (H + travel) / (efficiency × travel), with `g_at_least` beside it |
| `travel alone` | only `g_at_least` = (H + travel) / travel: no soft thing can do better. No `g` |
| `bare hard contact` | travel below 0.05 mm |

`bottoms_out: true`: the travel ends before the energy is used up, so it lands hard and no g is given. A curve makes a body give only as far as its last point.

The g is of one mass that stops at once: no rate effects of TPU, no parts that lag on their own supports. Weigh and press before you trust it.

## The answer

| Field | Meaning |
|---|---|
| `result` | `short`: some direction has less than `travel_mm`, bottoms out or is over `limit_g` (by the bound, the curves or `efficiency`). `unknown`: the travel is enough but `limit_g` is given and no `g` could be computed (`why`, `not_known`). Else `enough` |
| `least_travel_mm` | over all directions |
| `short_pct` | share of directions that are short, on a grid of 20000 (about 1.5° apart) |
| `worst` | rows, the worst first: up to 10 places at least 30° apart, and every stable position of [`rest`](rest.md) (needs the masses), marked by `position` |
| `soft_absent` | bodies named in `soft` that are not in this answer: virtual or not installed |
| `shallow` | every hard body that ends the travel too soon in some direction, with its least travel: the list of parts to move inwards |

A row: `side` and `down` (the way to the floor in the axes of the model), `travel_mm`, `first_soft` (none: bare hard contact), `ends_on`, `walls_mm` and `at_mm` (the hard body, or the soft one whose travel is used up, and its point, as drawn), `g` or `g_at_least`, `g_from`; `note` when it is short by no more than `curved_mm`.

The g with force curves is computed on the hull faces, the grid, the six axes and the rests: a direction between them may be somewhat worse. A landing on two soft bodies at once is such a case; the axes cover the drawn pose.

## What it does not prove

Only a flat hard floor and a fall without turning. **A table edge, a step or a pebble reaches deeper** between the soft parts than a floor does: the depth of the layer there is not checked. Not a second hit after a bounce or a tip-over, not the strength of any part, not a soft body bulging sideways or pressing on what is behind it.
