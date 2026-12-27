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

## What it does not prove

The calculation is slow tipping without a push or momentum: a hard flat floor, no slipping, wheels locked, motors not counted. A fall with speed may throw it over a barrier; soft tyres and domes give way.
