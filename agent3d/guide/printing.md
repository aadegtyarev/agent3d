# printing, export 3mf, parts: right before the print

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [drawings](drawings.md)

```sh
uv run agent3d printing                       # which side down, and what will not print
uv run agent3d export 3mf --out plate.3mf     # one file with every copy, for the slicer
uv run agent3d export 3mf --out printed       # a folder, one file per part
uv run agent3d parts --out parts.csv          # what to print and what to buy
```

All take the bodies with `made="printed"`; `printing` and `export` also take `--body PATTERN` instead. Nothing is sliced: the slicer does that.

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

Per part (copies together): `result` (`blocked`: does not fit the bed; `at_risk`: there is something in `problems`; `clear`: nothing found), and up to three `orientations` with their numbers. The first is the one the findings and the export use.

| Number | Meaning |
|---|---|
| `down` | the side that goes on the bed, in the axes of the scene: `-Z`, `+X`… or the normal of a slanted flat face |
| `bed_mm2` | area on the bed |
| `overhang_mm2`, `overhang_deg` | area steeper than `overhang_deg`, and its largest angle |
| `long_bridges`, `longest_bridge_mm` | spans of 10 mm and more with air under them |
| `size_mm`, `height_mm` | size as printed |

The tool's order: fits; stands on enough area; least overhang; fewest long bridges; most area on the bed; lowest. **The developer decides:** write the choice as `Body(..., print_down="-Z")` (a signed axis or three numbers); then `chosen_by` is `print_down`. Layers are weakest across themselves; the tool does not judge strength against the layers.

| `problems.kind` | `value_mm` |
|---|---|
| `thin_wall` | width of a wall or pin narrower than `wall_mm` |
| `narrow_gap` | width of a gap or hole narrower than `gap_mm` |
| `overhang` | how far a layer reaches past the layer 1 mm below |
| `bridge` | span held on both sides or all round, 10 mm and more |
| `in_air` | size of something that starts with nothing under it |
| `small_base` | (`value_mm2`) under 20 mm², or under 0.05 × height²: a rule of thumb |
| `too_big` | the largest size |

Equal findings of a part are one row with `count`; `at` is one of them, in the scene. For the body that `next` names, `picture --cut` draws the section through that place.

**How it is found.** The solid is cut into level layers 0.25 mm apart (wider above 100 mm) in the chosen side, and the layers are offset in and out (Clipper2 through Manifold). A narrow place counts only when it is 1 mm high or more, so tips of fillets, chamfers and balls do not. An overhang counts from about 0.5 mm past the allowed angle at 1 mm of height.

**How far to trust it.** Widths are good to about 0.05 mm, on meshes within 0.02 mm of curved surfaces (0.1 mm at a metre). An overhang of 2–3 mm (the top of a horizontal hole, a gear tooth over a hub) is real and most printers manage it: look at `value_mm`. A knife edge sharper than about 20° is reported as a thin wall. Not seen: a narrow place lower than 1 mm, a plate thinner than a layer lying flat, a diagonal fit on the bed, warping, removal of supports. An empty `problems` is not a promise: slice and look.

## export 3mf

A file holds named meshes in millimetres, watertight, each copy laid on the bed in rows from the front left corner, in the side `printing` puts first. The name of the material and the colour of `Body` (or of [picture](picture.md)) are in the file. `tolerance_mm` is how far the triangles may be from the solids. `--out name.3mf` writes one file, otherwise a folder (default `<model>-3mf`) with a file per part holding all its copies; `more_than_one_plate` names the files whose copies run past the bed: let the slicer arrange them.

**Not in the file** (`not_carried`): walls, infill, layer height, supports, temperatures. The standard has no place for them, set them in the slicer.

## parts

`print`: the printed parts with count, material, mass and size. Mass is `mass_g` of the body, else its volume × `fill` × density, else empty; it is not the slicer's estimate. `buy`: [screws](check.md#screws) by size, and bodies with `made="bought"`. `other`: machined bodies and bodies with no `made`. The same lists go into a CSV file (`--out`, default `<model>-parts.csv`).

Identical parts are counted together: the same solid moved, or turned by a move of the CAD model (`shape.moved`, `Pos`, `Rot`). Copies built apart in another turn, mirrored parts and boxes turned by their sizes are separate lines.
