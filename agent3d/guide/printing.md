# printing, export 3mf, parts: right before the print

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [drawings](drawings.md)

```sh
uv run agent3d printing                       # which side down, and what will not print
uv run agent3d export 3mf --out plate.3mf     # one file with every copy, for the slicer
uv run agent3d export 3mf --out printed       # a folder, one file per part
uv run agent3d parts --out parts.csv          # what to print and what to buy
```

All three take `--state NAME`; `printing` and `export` take the bodies with `made="printed"`, or `--body PATTERN`. Nothing is sliced: the slicer does that.

**States and counts.** `--state NAME` takes the bodies installed in that state. Without it, identical copies that no state holds together are one part drawn in several places: the count is the most that one state holds, plus copies in no state, and `counted_in` names that state. Poses whose solids differ (gear teeth turned to mesh) are different parts to the tool: `note` says when no state holds all the bodies.

## The printer

Declare it once in `model3d.py`, for all models. Without it the answer says `declared: no` and uses these numbers.

```python
PRINTER = Printer(bed_mm=(220, 220, 250), nozzle_mm=0.4,
                  overhang_deg=45,   # from the vertical: 0 is a wall, 90 a ceiling
                  wall_mm=None,      # thinnest wall asked for; None: two nozzles
                  gap_mm=0.3)        # narrowest gap or hole that comes out open
```

`Printer` is imported from `agent3d`.

## What printing answers

Per part (copies together): `result` (`blocked`: does not fit the bed; `at_risk`: there is something in `problems` besides `small_overhangs`; `clear`: nothing found), and up to three `orientations`. The first is the one the findings and the export use.

| Number | Meaning |
|---|---|
| `down` | the side that goes on the bed, in the axes of the scene: `-Z`, `+X`… or the normal of a slanted flat face |
| `bed_mm2` | area on the bed |
| `overhang_mm2`, `overhang_deg` | area steeper than `overhang_deg`, and its largest angle |
| `long_bridges`, `longest_bridge_mm` | flat spans of 10 mm and more with air under them |
| `size_mm`, `height_mm` | size as printed; turned a quarter on the bed when only so it lies within it |

The tool's order: fits; stands on enough area; least overhang; fewest long bridges; most area on the bed; lowest. **The developer decides:** write the choice as `Body(..., print_down="-Z")` (a signed axis or three numbers, as this body stands in the scene); then `chosen_by` is `print_down`. A side declared on any copy holds for all its copies, turned with them; copies that declare different sides are printed apart. Layers are weakest across themselves; the tool does not judge strength against the layers.

| `problems.kind` | `value_mm` |
|---|---|
| `thin_wall` | the narrowest width of a wall, pin, leg or neck narrower than `wall_mm` |
| `narrow_gap` | the narrowest width of a gap or hole narrower than `gap_mm` |
| `overhang` | how far it reaches past what holds it where it begins |
| `small_overhangs` | those of 2.5 mm and less in one row: `count` and the largest; they do not make a part `at_risk` |
| `bridge` | flat span held on both sides or all round, 10 mm and more |
| `in_air` | size of a piece of a layer that touches nothing of the layer under it, however small |
| `small_base` | (`value_mm2`) under 20 mm², or under 0.05 × height²: a rule of thumb |
| `too_big` | the largest size |

Equal findings of a part are one row with `count`; `at` is one of them, in the scene. For the body that `next` names, `picture --cut` draws the section through that place.

**How it is found.** The solid is cut into level layers 0.25 mm apart (wider above 100 mm) in the chosen side, and the layers are offset in and out (Clipper2 through Manifold). A narrow place counts when it is 1 mm high or more; its ends, 0.5 mm from the top and the bottom, are not measured, so tips of fillets and slanted walls do not count. A slope is an overhang when it is 2.5° or more past `overhang_deg`.

**How far to trust it.** Widths are good to about 0.05 mm, on meshes within 0.02 mm of curved surfaces (0.1 mm at a metre); at a sharp knife edge the narrowest width is near 0. A part with thousands of faces takes gigabytes; when the memory ends, the command refuses and names the body.

**Not looked at:**

- a narrow place lower than 1 mm, a plate thinner than a layer lying flat;
- a free leg shorter than about two of its widths (it looks like what a corner leaves);
- a level slot or a gap between bodies one above the other narrower than `gap_mm`: it closes up in the print;
- a flat span under 10 mm, sloped or not; a diagonal fit on the bed, warping, removal of supports.

An empty `problems` is not a promise: slice and look.

## export 3mf

A file holds named meshes in millimetres, watertight, in the side `printing` puts first, copies in one row from the front left corner: arrange them on plates in the slicer. The name of the material and the colour of `Body` (or of [picture](picture.md)) are in the file. `tolerance_mm` is how far the triangles may be from the solids. `--out name.3mf` writes one file, otherwise a folder (default `<model>-3mf`) with a file per part holding all its copies. `at_risk` names the parts that `printing` does not pass.

**Not in the file** (`not_carried`): walls, infill, layer height, supports, temperatures. The standard has no place for them, set them in the slicer.

## parts

`print`: the printed parts with count, material, mass and size. Mass is `mass_g` of the body, else its volume × `fill` × density, else empty; it is not the slicer's estimate. `buy`: [screws](check.md#screws) by size, and bodies with `made="bought"`. `other`: machined bodies and bodies with no `made`. The same lists go into a CSV file for a spreadsheet (`--out`, default `<model>-parts.csv`), bodies separated by `; `.

Identical parts are counted together: the same solid moved, or turned by a move of the CAD model (`shape.moved`, `Pos`, `Rot`). Copies built apart in another turn, mirrored parts and boxes turned by their sizes are separate lines.
