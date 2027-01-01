# route: a way for a wire

[Guide](../project-guide.md) · [wires](wires.md) · [model3d.py](model3d.md) · [ready](ready.md)

Name the two places the wire joins and its thickness; the tool proposes the points of the wire and the holes through printed walls. **It proposes and does not check, and changes nothing in the model.** You decide, move a point if you like, write the wire and the holes into `model3d.py` and run [`ready`](ready.md).

```bash
uv run agent3d route --project examples/warm-box --end board@80,35,11,+X --end battery@90,35,11,-X --diameter-mm 2
uv run agent3d route --project examples/warm-box --end board@80,35,11,+X --end=130,40,20 --diameter-mm 2 --out way.png
```

An end is `body@x,y,z`, the place of the connector, with the way the wire leaves it if it has one: `display@31.2,3.8,9,-X` (`+X`, `-X`, `+Y`, `-Y`, `+Z`, `-Z`). The point lies within 0.5 mm of the body, as [`cad.wire`](wires.md#the-wire) wants it; the tool does not guess it, and a body alone is refused. `x,y,z` without a body is a free end (`--end=-3,0,5` when it begins with a minus). `--through x,y,z` (repeated, in order) is a point to pass. `--bought-mm` (above 0) is the length of the cable you bought: a way longer than that is not proposed (`none`, with the shortest path found and its length; the tool also tries a way through a printed wall as if it were nearly free, for a shorter one). `--name` is the ID of the new wire. `--state`: the bodies that are in the way. Two ends at one place, and a free end or a point farther from the product than its size, are refused; bodies the state excludes are not in the way and are listed in `excluded_not_in_the_way`. `--out` draws the wire, the bodies of its ends and the drilled ones, see-through.

## The answer

| Field | Meaning |
|---|---|
| `result` | `found`; `too_tight`: a way with a corner bent tighter than [allowed](wires.md#default-bend-radius): move that point, give the ends more room or take a thinner wire; `none`: nothing proposed |
| `tight_corners` | each such corner: `at`, `radius_mm` it has, `min_mm` allowed |
| `why` | of `none`: what fails and where, or that no way was found at a grid of so many mm. Give a point to pass with `--through` |
| `wire` | the [`cad.wire`](wires.md#the-wire) line to paste |
| `length_mm` | of the path |
| `room_mm` | the least gap between the wire and a body, its ends' contact aside, up to 5. It may be under 0.5: `ready` judges overlaps where things stand |
| `leaves_the_product_at` | the first point where the path runs outside the product |
| `holes` | the body, the centre, the axis, the diameter (the wire and 0.5 mm round it), the thickness of the wall there, `through the outside` when a mouth is outside the product, and `cut`: what to take out of the body, `wall -= cad.drill(…)`, in the coordinates of the product: a part drawn once and placed, or used twice, needs the cut in its own |

A hole is proposed only where it hits no bought body or screw and no edge of the wall, screw hole or other hole is nearer to it than the wall is thick. Whether it weakens the part is not judged: run [`strength`](strength.md).

## How it looks for the way

Bought bodies, wires already in the model and what has no `Body` are walked round. A printed body (`made="printed"`) may be drilled: a millimetre through it counts as `--wall-cost` millimetres of free way (20 by default, so a 2 mm wall is crossed when going round is some 40 mm longer, or impossible); 0: no holes. A millimetre outside the product counts as 3. A wall is crossed straight along X, Y or Z, at its thinnest side.

The bodies that the [requests](declare.md) of the state move (`group`, `paths`) are avoided in the volumes they sweep: boxes round the poses next to each other (every 10 degrees of a turn, every two body sizes of a stroke), so somewhat more than the body sweeps and with no gaps; they are listed as `keeps_out_of_the_swept`; a request that moves an end body of the wire is not used (the wire goes with it). When a way exists only through such a volume, the answer is `none` and says so. The volumes of `Soft` bodies in a fall are not counted.

Several wires: one after another; put each into the model before asking for the next, so it is in the way.

## Limits

- One way of many, not the best one: one search, straightened once and judged once. What fails is not searched round: give `--through`. No bundles, no choice of all wires together, no sagging, no clips, no connector housings.
- The search walks a grid of cubes a quarter of the wire across, coarser for a large product, and keeps a step farther off the bodies than the wire needs: a narrow slot may be missed. What is proposed is judged on the solids, as `ready` judges a wire where it stands.
- Gaps and lengths on the moves of the requests are not looked at: `ready` does that, and may ask for `slack_mm`.
- Holes in walls that are not at right angles to X, Y or Z are not proposed.
- Ends a few millimetres apart or not facing each other often give `too_tight`.
