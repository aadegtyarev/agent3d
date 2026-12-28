# rest: how it lies on a floor

[Guide](../project-guide.md) · [model3d.py](model3d.md)

```sh
uv run agent3d rest --state assembled
```

Where the thing comes to lie after a fall and whether it stands up by itself: the bodies installed in the state are one rigid whole on a flat floor.

## Masses

The mass of a body is `Body.mass_g`, otherwise density of the material × volume × `Body.fill`, or the plastic of its [`print_settings`](printing.md#print-settings-of-a-body) (then `mass_estimate` says how far to trust it; `drop`, `export mujoco`, `parts` and `heat` take the same mass).

| Body | What it needs |
|---|---|
| `machined` | `fill` is 1 by default |
| `printed` without `mass_g` | `print_settings`, or `fill` |
| `bought` | `mass_g` |
| a `Screw` without its own `body` | nothing: it counts as steel (7.85 g/cm³ over the drawn volume), and the answer names such bodies in `assumed_steel` |

- Densities are known for `petg`, `pla`, `abs`, `tpu`; set your own with `material_data={"force": {"density_g_cm3": …}}`. This `force` replaces the reference's one whole: repeat the rest in it for strength.
- While the mass of even one body is unknown, the answer is `unknown`, and `without_mass` names the bodies and why; `bodies` then lists the known ones, without shares and without a total.
- Add [wires](wires.md) with `g_per_m`, other things not in the model as bodies with `mass_g`; `made="virtual"` is left out.
- A weighed screw: `Screw(..., body=Body(material="bought_generic", made="bought", thread=True, mass_g=0.5))`.

## The answer

With `result: "found"`, `mass_g` and `com_mm` are the mass and the centre of mass, `by_material_g` the mass of each material (`undeclared`: a body without one).

`bodies`, heaviest first, is where they come from, a row per body: `mass_g`, `share_pct` of the total, `com_mm` (the centroid of its volume) and `mass_from` (`mass_g`, `volume × fill`, `print_settings` or `assumed steel`). The text shows the 20 heaviest, `--json` all.

`positions` are all the stable positions, from the lowest centre of mass:

| Field | Meaning |
|---|---|
| `position` | number of the position |
| `down` | where "down" points in the model's axes |
| `com_height_mm` | height of the centre of mass above the floor |
| `touches` | bodies on the floor |
| `barrier_mm` | how much the centre of mass must rise to get over the easiest edge |
| `tilt_deg` | by how many degrees the body must be tilted from the position to the top of that pass |
| `next` | number of the position it rolls down to from there |
| `free_deg` | the body rolls in this position (wheel, cylinder, sphere): the height does not change within `accuracy_mm`; the largest turn from `down` for which this holds |

`barrier_mm`, `tilt_deg` and `next` are `null` if there is one position.

- `accuracy_mm` is the accuracy of the triangles: positions with a smaller barrier are not listed, and barriers are known to about this error.
- `from` says where the body comes to when let go with each axis down: `-Z` as drawn, `+Z` upside down. These are only six examples; from a pose where the body balances on an edge or a corner the choice of direction is arbitrary.

A body without a drive stands up from any pose only if `positions` holds one position and it is the standing one. "Does not stand up by itself" is not "cannot stand up": motors may lift it, and freely turning wheels change the barriers.

## A push

```sh
uv run agent3d rest --push 0,-40,60,+Y --friction 0.4
```

Does the thing tip or slide when a button or a screen is pressed, a knob turned, a plug pushed in. `--push X,Y,Z,DIR` is a force at this point, going `+X`…`-Z` or along `DX,DY,DZ`, on the thing as drawn, standing on its lowest points (`-Z` down). `--push=-3,0,5,+X` when X is negative. The answer adds `push`:

| Field | Meaning |
|---|---|
| `tips_at_n` | the force at which it starts to tip, N; `null`: this push tips it over no edge |
| `over` | the edge it tips over: `edge_xy_mm`, its two ends on the floor, and `side`, the way it faces |
| `friction`, `slides_at_n` | only with `--friction`, your number for these feet on that floor (there is no default): the force at which it slides; `null`: it never does |
| `first` | with `--friction`: `tips`, `slides`, `lifts` or `neither` |
| `lifts_at_n` | the force pulls up and lifts the thing off the floor whole, before it tips over an edge, N |
| `tips_before_sliding_above_friction` | without `--friction`: it tips before it slides on a floor with more friction than this |
| `stands` | `false`, with `why`: it does not stand as drawn, or touches the floor in a point or a line |

The point is on the product: farther than 5 mm from every body it is refused. The vertical part of a tilted force counts: pressing down holds, pulling up lifts; a vertical force slides nothing. A push off the middle may turn the thing in place before it slides: that is not looked at.

## What it does not prove

The calculation is slow tipping without a push or momentum: a hard flat floor, no slipping (but see [a push](#a-push)), wheels locked, motors not counted. A fall with speed may throw it over a barrier; soft tyres and domes give way.
