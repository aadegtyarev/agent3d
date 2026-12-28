# sight: is the field of view free, and where does it see the floor

[Guide](../project-guide.md) · [model3d.py](model3d.md)

A camera or a range sensor behind a housing may see its own face, and a cliff sensor may see the table edge too late. `sight` answers both from the model.

```sh
uv run agent3d sight                          # every declared field
uv run agent3d sight --sight 'cliff*' --json
uv run agent3d picture --sight 'cliff*'       # the fields drawn see-through
```

## From a model to the answer

A cart on two wheels with a sensor on its nose that looks down and ahead.

```python
"""A cart with a cliff sensor: uv run agent3d sight"""
from agent3d import Instance, Scene, Sight, State, cad


def wheel(y):
    return cad.cad.Pos(0, y, 30) * cad.cad.Rot(90, 0, 0) * cad.cad.Cylinder(30, 10)


def load():
    parts = (
        cad.solid("deck", cad.box(-40, 40, -30, 30, 45, 50)),
        cad.solid("wheel_l", wheel(40)),
        cad.solid("wheel_r", wheel(-40)),
        Instance("sensor", (40, 43, -6, 6, 45, 55)),
    )
    cliff = Sight("cliff", at=(43.5, 0, 46), axis=(1, 0, -1.5), cone_deg=25, reach_mm=200,
                  ignore=("sensor",), floor_mm=0, wheels=("wheel_l", "wheel_r"), forward="+X")
    scene = Scene("cart", parts, sights=(cliff,))
    return scene, {"built": State("built", installed=tuple(p.id for p in parts))}, {}
```

`uv run agent3d sight` answers `clear`: nothing within 200 mm along the cone; a `spot` on the floor; `edge`, the millimetres left at a table edge.

## Declaring a field

| Field of `Sight` | Meaning |
|---|---|
| `name` | every name once |
| `at` | the eye (x, y, z), where the rays start: the lens or the chip, not the board behind it. On the face of a body it sees out of it, not into it |
| `axis` | where it looks: a signed axis or a vector, as `Step.turn_axis` |
| `cone_deg` | the full angle of a cone, below 180 |
| `fov_deg` | instead of `cone_deg`: (horizontal, vertical) full angles of a pyramid (a flat lens: each below 180) or of a fisheye frame |
| `up` | which way is up in the picture, default `"+Z"`. A pyramid needs it across the axis. A cone has no top: with `up` along the axis, `toward_deg` counts from the first of +X, +Y, +Z that is most across the axis (+X for a sensor looking straight down) |
| `lens` | of `fov_deg`: `"flat"` (default) or `"fisheye"` |
| `reach_mm` | how far the field must be free, measured along every ray |
| `ignore` | IDs that do not count: the sensor itself and its own window. An ignored body hides everything it covers, so never a whole housing: cut the opening in the model. `ignored_for_nothing` names one that no ray meets |
| `state` | the state whose bodies are in place; left out: the only one, or `--state`, which may not name another |
| `floor_mm` | the height Z of the floor in model coordinates; left out: no spot |
| `wheels` | IDs of the bodies that touch the floor and must not reach a table edge first |
| `forward` | the direction of travel, a horizontal signed axis or vector; needed with `wheels` |
| `edge_deg` | angles between the direction of travel and the normal of the edge, default (0, 45, 60), each below 90 |

**The pyramid** is the flat one of an ordinary lens: at distance 1 along the axis the picture is 2·tan(h/2) wide and 2·tan(v/2) high, h and v being the two angles of `fov_deg`. A datasheet's diagonal angle is not one of them.

**A fisheye** (`lens="fisheye"`) is equidistant: the angle off the axis is proportional to the distance from the centre of the picture; `h` and `v` are the full angles along its middle lines, and the corners lie `hypot(h, v) / 2` off the axis, which is below 180. With only the diagonal D of a datasheet and a 4:3 picture: `fov_deg=(0.8 * D, 0.6 * D)`, so 160° gives (128, 96). Real lenses differ from this law by some degrees. A round picture is a cone.

## The answer

`summary`, `problems`, then `sights`. Every installed body counts, screws, wires and `excluded` bodies too: they are all opaque.

| `result` | Meaning |
|---|---|
| `clear` | no ray met a body within `reach_mm` |
| `blocked` | some body did, or the eye is inside one (`inside`, and in `bodies` of its `problems` row) |
| `unknown` | `up` lies along the axis, or a body has no triangles and no other blocks: `why` |

`step_deg` is the widest angle between neighbouring rays; the edges of the field are rays themselves. A body narrower than `missed_below_mm` (the diagonal of a cell of the grid) at `reach_mm` may pass between them, **and a thin wire right across the whole field can be missed** too. Curved surfaces are triangles, up to `curved_mm` off.

`bodies`, nearest first, one row per body in the way, also one hidden behind another:

- `share_pct`: the share of the field it covers, by solid angle.
- `nearest_mm`: its nearest point that a ray met.
- `cut_deg` of a pyramid or a fisheye frame: for `left`, `right`, `up`, `down`, how far that edge alone would have to move inwards for the body to leave the field. The small ones are the way it cuts in; a value equal to the whole angle means that edge does not help.
- `cut_deg` of a cone: how far the half angle would have to shrink; `toward_deg` is where it reaches deepest, clockwise from up as seen from the eye (90: right). No `toward_deg`: all round.

The cuts are less than one `step_deg` short of the truth at most for a body with a straight edge.

## The spot

With `floor_mm`, `spot` is the field cut by the floor, without regard to bodies: `x_mm`, `y_mm` (lowest, highest), `nearest_ground_mm` and `farthest_ground_mm` from the point under the eye, and where the axis meets it: `centre_mm`, `axis_mm` (along the axis), `ground_mm`. `open: true`: the field goes on beyond `reach_mm` (a horizon, or a far floor), and the spot is cut there (`cut_at_mm`). `no_spot` says why there is none, `no_edge` why there is no `edge` (a wheel that does not stand on the floor). `shadowed_pct` and `shadowed_by` are the share of the rays to the spot (equal angles, not equal floor area) that bodies stop on the way.

## The table edge

With `wheels`, `edge` answers: the sensor loses the floor; how far can the robot still travel before the first wheel is at the edge? The edge is straight, the robot drives straight. `edge_deg` is the angle from the direction of travel to the normal of the edge (towards the drop): 0 head on; positive when the drop is ahead and to the left, so the left side arrives first. Both signs are listed.

- `first_mm`: from the moment the first part of the spot is over the edge.
- `all_mm`: from the moment all of it is.
- Negative: too late, the wheel is there first.

A wheel touches the floor with its lowest points in the pose drawn, and the one that gets to the edge first counts (the corners of the box around them, so never too late): of a wide flat wheel at an angle its outer corner. A ribbed tyre touches with the rib that is down. Each sensor answers for itself; with two, the robot's margin at an angle is that of the one that sees first.

**Not known to the tool:** how much of the spot must be over the edge for the sensor to react, its delay, and the braking distance. Take them off the margin yourself. The numbers are of the whole outline: a shadow is not taken out.

`picture --sight PATTERN` draws the fields to the floor or `reach_mm`, at most the size of the model, one view at a time.
