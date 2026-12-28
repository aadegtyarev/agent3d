# printing, export 3mf, parts: right before the print

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [drawings](drawings.md)

```sh
uv run agent3d printing                       # which side down, and what will not print
uv run agent3d export 3mf --out printed       # a folder: a file per plate, material and colour
uv run agent3d export 3mf --out plate.3mf     # one file with every copy in a row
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

`Printer` is imported from `agent3d`. A Bambu Lab P2S with the 0.4 nozzle, by Bambu's own profile: `Printer(bed_mm=(256, 256, 256))`. The profile excludes no part of the bed; its `wrapping_exclude_area` (X 153–216, Y 235–256, at the back) is kept free only when "clumping detection" is on in the slicer, which the standard process profile leaves off. Plates do not avoid it: with the detection on, move a part that lies there.

## Print settings of a body

Instead of `fill`, say how a printed body is sliced, once, on the body. The mass comes from it and `export 3mf` hands it to the slicer; do not set it again there by hand.

```python
PETG = Body("petg", "printed", print_down="-Z",
            print_settings=PrintSettings(walls=3, infill=0.25))
```

| `PrintSettings` | Default | Meaning |
|---|---|---|
| `walls` | 2 | lines round the outline |
| `top`, `bottom` | 5, 4 | solid layers |
| `infill` | 0.15 | share of material inside, 0…1 |
| `pattern` | `"gyroid"` | `grid`, `gyroid`, `cubic`, `triangles`, `rectilinear`, `concentric` |
| `line_mm`, `layer_mm` | 0.45, 0.2 | width of a line, height of a layer; for another nozzle than 0.4 give both. Against a declared nozzle, `printing` and `export` refuse a layer above it and a line outside 0.8…2 of it |

`PrintSettings` is imported from `agent3d`. `fill` and `print_settings` on one body are refused.

**Mass from them** is counted by layers in the side `print_down`: walls, solid layers on top and bottom, infill in the rest; small patches, anchors and bridges roughly. Every body with `print_settings` needs its `print_down`, else its mass is unknown; `export 3mf` lays it that side. It is an estimate, `mass_estimate` in the answer says how far off. Bambu Studio's grams also follow the flow ratio of its filament profile (0.95 for Generic PETG, 0.98 for PLA), so they are a few per cent below the mass here. Supports, skirt, brim and purge are not in it. A weighed `mass_g` overrides it. Settings that leave nothing to print are refused.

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

**PrusaSlicer and Bambu Studio are supported** by one file: nothing to choose. Another slicer opens the meshes, but knows nothing of walls, infill and layer height: set them there by hand and tell the person so.

Named meshes in millimetres, watertight, in the side `printing` puts first; the name of the material and the colour of the plastic (`Body.print_color`, else the colour in [picture](picture.md)) are in the file. `tolerance_mm` is how far the triangles may be from the solids. `at_risk` names the parts that `printing` does not pass. `--body PATTERN` takes one part or a few.

**Plates.** `--out` a folder (default `<model>-3mf`) gets a file per plate, each of one `material` and colour of the plastic (`Body.print_color`, else `color`) (`petg-1.3mf`, `tpu-ff0000-1.3mf`): the parts lie on the bed of `Printer` without overlap, 5 mm apart, and `plates` says how many files there are. All bodies of a plate carry one colour, so that a slicer asks for one filament. They are packed by their boxes and not turned on the bed, so the slicer may manage with fewer. A part too large for the bed has a plate of its own; `at_risk` names it. The next export into the folder removes its own plates first; a folder with any other 3MF file (also a plate that a slicer has saved again) is refused.

**One file.** `--out name.3mf` holds everything asked for, copies in one row from the front left corner: arrange them on plates in the slicer.

**Settings** (`carried`). The 3MF standard has no place for walls or infill. The `print_settings` of the bodies go into each slicer's own file inside, per object: `Metadata/Slic3r_PE_model.config` for PrusaSlicer, `Metadata/model_settings.config` for Bambu Studio (`rectilinear` is its `zig-zag`). Printer, filament and process profiles are not in the file: they stay what the person chose. In such a file every copy is an object of its own, because a slicer may give settings to only one copy of a shared object. `without_settings` names the bodies that have none.

**Not in the file** (`not_carried`): supports, temperatures, speeds, the height of the first layer; without `print_settings` also walls, infill and layer height. Set them in the slicer.

**In the window of Bambu Studio** open the file as a project (File → Open, or drop it on an empty one); "Import" drops the settings. It may say that the file is not from Bambu Lab and loads geometry and colour only, or ask to match the colour to a filament: by its source the settings are kept all the same. The window has not been tried.

## Slicing with Bambu Studio in a console

No window is needed (Bambu Studio 2.9). Its profiles inherit from each other and the command line does not follow that: **a profile file given as it is slices for another printer and plastic, with exit code 0**. So make three whole files once:

```sh
bambu-studio --appimage-extract 'resources/profiles/BBL/*' >/dev/null   # or take resources/ of an install
python3 - <<'EOF'
import json
from pathlib import Path

def whole(kind, name):
    files = {json.loads(p.read_bytes()).get("name"): p
             for p in Path("squashfs-root/resources/profiles/BBL", kind).rglob("*.json")}
    def load(name):
        own, out = json.loads(files[name].read_bytes()), {}
        for base in [own.get("inherits"), *own.get("include", [])]:
            if base:
                out.update(load(base))
        return {**out, **own}
    out = load(name)
    out.pop("include", None)
    Path(f"{kind}.json").write_text(json.dumps(out))

whole("machine", "Bambu Lab P2S 0.4 nozzle")
whole("process", "0.20mm Standard @BBL P2S")
whole("filament", "Generic PETG @BBL P2S")   # the plastic of the plate
EOF
```

Then, per plate:

```sh
mkdir -p sliced/petg-1   # the slicer makes one level only
bambu-studio --load-settings "machine.json;process.json" --load-filaments filament.json \
  --curr-bed-type "Textured PEI Plate" --arrange 0 --slice 0 \
  --export-3mf petg-1.gcode.3mf --outputdir sliced/petg-1 printed/petg-1.3mf
```

- Filaments of the P2S: `Generic PLA @BBL P2S`, `Bambu PLA Basic @BBL P2S`, `Generic PETG @BBL P2S`, `Bambu PETG Basic @BBL P2S 0.4 nozzle`, `Generic TPU @BBL P2S`, `Bambu TPU 95A @BBL P2S`. The process profile gives what a body does not say (supports, speeds, the first layer); its `print_settings` win over the profile.
- The bed type is the build plate on the printer; without it the slicer takes a cool plate. `bambu-studio --arrange 0` keeps the layout of the file.
- Exit code 0: sliced. 195: the filament does not suit the bed type; 204: a part is outside the bed (a one-file export in a row often is); 253: no such input file; 254: wrong arguments.
- `sliced/petg-1/result.json`: `return_code`, `error_string`, and per plate `warning_message` (floating regions or cantilevers that want support: **the exit code is 0 all the same, read it**), `total_predication` (seconds), `filaments[].total_used_g`. `Metadata/slice_info.config` inside the sliced file has the time, the grams and `support_used`.
- Without a display there is no picture of the plate: no thumbnails in the sliced file, and `bambu-studio --export-png` writes nothing.
- These commands send nothing anywhere. Nothing sliced this way has been printed, and whether the printer takes the file as it is has not been checked.

## parts

`print`: the printed parts with count, material, mass, size and, where declared, `print_settings`. Mass is as [`rest`](rest.md) takes it, else empty; it is not the slicer's estimate. `buy`: [screws](check.md#screws) by size, and bodies with `made="bought"`. `other`: machined bodies and bodies with no `made`. The same lists go into a CSV file for a spreadsheet (`--out`, default `<model>-parts.csv`), bodies separated by `; `.

Identical parts are counted together: the same solid moved, or turned by a move of the CAD model (`shape.moved`, `Pos`, `Rot`). Copies built apart in another turn, mirrored parts and boxes turned by their sizes are separate lines.
