# printing, export 3mf, parts, slice: right before the print

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [drawings](drawings.md)

```sh
uv run agent3d printing                       # which side down, and what will not print
uv run agent3d export 3mf --out printed       # a folder: a file per plate, material and colour
uv run agent3d export 3mf --out plate.3mf     # one file with every copy in a row
uv run agent3d parts --out parts.csv          # what to print and what to buy
uv run agent3d slice                          # files for the printer, with PrusaSlicer or Bambu Studio
```

All three take `--state NAME`; `printing` and `export` take the bodies with `made="printed"`, or `--body PATTERN`. Only `slice` slices; the others leave it to the slicer.

**States and counts.** `--state NAME` takes the bodies installed in that state. Without it, identical copies that no state holds together are one part drawn in several places: the count is the most that one state holds, plus copies in no state, and `counted_in` names that state. Poses whose solids differ (gear teeth turned to mesh) are different parts to the tool: `note` says when no state holds all the bodies.

## The printer

Declare it once in `model3d.py`, for all models. Without it the answer says `declared: no` and uses these numbers.

```python
PRINTER = Printer(bed_mm=(220, 220, 250), nozzle_mm=0.4,
                  overhang_deg=45,   # from the vertical: 0 is a wall, 90 a ceiling
                  wall_mm=None,      # thinnest wall asked for; None: two nozzles
                  gap_mm=0.3)        # narrowest gap or hole that comes out open
                  # profile, filaments, process: for slice, below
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
| `supports` | `None` | slicer supports under this body: `"tree"` or `"normal"`; `None`: none (see below) |
| `line_mm`, `layer_mm` | 0.45, 0.2 | width of a line, height of a layer; for another nozzle than 0.4 give both. Against a declared nozzle, `printing` and `export` refuse a layer above it and a line outside 0.8…2 of it |

**Supports.** With `supports` set, `export 3mf` writes the slicer's per-object keys (Bambu Studio `enable_support`, `support_type` tree(auto) or normal(auto); PrusaSlicer `support_material` with `support_material_auto`, style organic or grid), so `slice` supports that body and only it. `printing` still lists its `overhang`, `small_overhangs`, `bridge` and `in_air` rows, but in `on_supports`, not in `problems`: they do not make the body `at_risk` and `ready` gives no line for them. Everything else (`lost_wall`, `thin_wall`, `narrow_gap`, `small_base`, `too_big`) stays in `problems`: supports do not mend it. Supports are asked for under every overhang steeper than the printer's `overhang_deg` (the slicer's own threshold is set to it) and under bridges. PrusaSlicer's organic supports spread up to 7 mm past the outline: when any body of the run has `supports`, `slice` keeps 8 mm more room round every plate of the run (not only the plate of that body); Bambu Studio needs none.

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
| `lost_wall` | a wall, pin or neck narrower than the body's `line_mm`: it is **not printed** (measured with Bambu Studio's standard process; its "detect thin walls", off there, prints it; PrusaSlicer with the Ender-3 and MK4S profiles prints walls down to 0.3 mm: there look at the sliced file), whatever `wall_mm` says. Bodies with `print_settings` only |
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

**Not in the file** (`not_carried`): supports (except of a body with `supports`), temperatures, speeds, the height of the first layer; without `print_settings` also walls, infill and layer height. Set them in the slicer.

**In the window of Bambu Studio** open the file as a project (File → Open, or drop it on an empty one); "Import" drops the settings. It may say that the file is not from Bambu Lab and loads geometry and colour only, or ask to match the colour to a filament: by its source the settings are kept all the same. The window has not been tried.

## slice: from a console

```sh
uv run agent3d slice --out sliced     # sliced/petg-1.gcode.3mf or .gcode or .bgcode, one file per plate
```

The plates of `export 3mf` (they stay in `sliced/plates/`), sliced by the installed Bambu Studio 2.9 or PrusaSlicer 2.9, without a window; nothing is sent to a network or a printer. It takes `--state` and `--body`. Declare once, by the names the slicer has:

```python
PRINTER = Printer(bed_mm=(256, 256, 256), profile="Bambu Lab P2S 0.4 nozzle",
                  filaments={"petg": "Generic PETG @BBL P2S", "tpu": "Generic TPU @BBL P2S"},
                  process=None,   # None: the default of the printer's profile
                  slicer=None)    # None: the installed program that has the profile
```

**Which program.** The one that has a printer profile of this name; when both have it, or none, the run is refused: say `slicer="bambu-studio"` or `"prusaslicer"`. A `profile` that ends with `.ini` is PrusaSlicer's. The answer says `slicer`.

**PrusaSlicer by a vendor's profile**, with the names its window shows (the vendors' files are in `resources/profiles` or `share/PrusaSlicer/profiles` of the installation): `Printer(bed_mm=(225, 225, 250), profile="Creality Ender-3 (0.4 mm nozzle)", filaments={"petg": "Generic PETG @CREALITY"})`.

**PrusaSlicer by an exported configuration**, for a printer it has no profile of, or your own settings: in its window File → Export → Export config, put the file beside `model3d.py` and declare `Printer(bed_mm=..., profile="old.ini", filaments={"petg": "..."})`. A filament is the name that file has, or an exported `.ini` of another filament: such a file carries a whole printer too, and only its filament's settings are taken. A config bundle is refused, and so is a `post_process` script. `complete_objects` is turned off (`note` says so): parts a few mm apart, printed one by one, are hit by the head.

**Two printers.** Instead of `PRINTER`: `PRINTERS = {"p2s": Printer(...), "old": Printer(...)}`. `printing`, `export 3mf` and `slice` take `--printer NAME`, without it the first; `slice` writes to `<model>-sliced-NAME`, the name also without `--printer`. `ready` lists the printers with no `slice` yet.

The Creality Ender-3 profile of PrusaSlicer is of a 225 × 225 × 250 bed: for a printer with a 220 bed export your own `.ini`.

A name the program has not is refused with the nearest ones; so are a material without a filament, a `bed_mm` or `nozzle_mm` other than the profile's and a part larger than the bed. Only a rectangular bed is packed. A brim and a skirt get room around the parts, and a file that prints anything outside the bed (a raft, supports) is refused. Where the profile excludes a corner of the bed (`bed_exclude_area`: P1S, X1C), the plates of `slice` start to the right of it; where the bed does not begin at 0, the plates of `slice` follow it; `export 3mf` knows of neither. A body's `print_settings` win over the process, which gives the rest (supports of a body that sets none, speeds, the first layer). The build plate of Bambu Studio is the default of the printer's model (P2S: textured PEI). The programs are `bambu-studio` and `prusa-slicer` on `PATH`, or `AGENT3D_BAMBU_STUDIO` and `AGENT3D_PRUSA_SLICER`; an AppImage of Bambu Studio is unpacked once into `~/.cache/agent3d` (about 500 MB). PrusaSlicer makes `.gcode`, or `.bgcode` where the profile says binary.

Per plate: `file`, `time_min`, `grams` (the slicer's), `estimated_g` (ours, when every body has `print_settings`; left out when a body sets `supports`: our mass does not count them), `layers`, `warning`. `result` is `at_risk` when the slicer warns (floating regions, long bridges) or `printing` does not pass a part of the plate, and `problems` names the plate and the body; the exit code is 0, as with `printing`. The slicer's warning names the body only, so each warned body in `problems` also has `places`: what `printing` finds for it (overhangs, bridges, parts in the air, with the point in model coordinates), in the same side down that the file has, or "printing finds no unsupported place: look in the slicer's preview" when it finds none. Bambu Studio names one warning per plate: after a change, slice again. Every file is checked to be for the declared printer, bed, process and filament, to hold every body and to reach the height of the tallest one, but for 1 mm (a slicer may leave out what is narrower than a line without a word), else it is refused; a shorter body that lost its top shows only as `lost_wall`. A `.bgcode` is checked by slicing the same as text first. So do not slice by hand with Bambu's profile files as they lie: that gives a file for another printer with exit code 0. The next run removes its own files from the folder first, also when it is then refused.

**Not verified until a real print:** that the printer takes the file. For Bambu the command line leaves the printer's model id empty (`slice` writes it as the window does); there is no picture of the plate in it, as that needs a display, and the program leaves `first_layer_time` in it 0.

## A test print for the printer's numbers

[`examples/printer-test`](../../examples/printer-test/model3d.py) is one part, about 33 minutes and 10 g of PETG on a P2S: slits for `gap_mm`, walls for `wall_mm`, tongues for `overhang_deg`, a bridge, holes of M2, M2.5 and M3. Its docstring says what to look at; write what you find into `PRINTER`. For more on the same: the FDM test of [Kickstarter and Autodesk](https://github.com/kickstarter/kickstarter-autodesk-3d/tree/master/FDM-protocol).

## parts

`print`: the printed parts with count, material, mass, size and, where declared, `print_settings`. A body that a `Pair(…, "glued", why)` glues into another has `glued`: `glued to body: why`, or, where the identical parts of a line are glued to different things or not all, each by itself (`l glued to hub_l (tape); r glued to hub_r (glue); free not glued`) (a CSV column `glued` only when there is one). Mass is as [`rest`](rest.md) takes it, else empty; it is not the slicer's estimate. `buy`: [screws](declare.md#screws) by size, and bodies with `made="bought"`. `other`: machined bodies and bodies with no `made`. The same lists go into a CSV file for a spreadsheet (`--out`, default `<model>-parts.csv`), bodies separated by `; `.

Identical parts are counted together: the same solid moved, or turned by a move of the CAD model (`shape.moved`, `Pos`, `Rot`). Copies built apart in another turn, mirrored parts and boxes turned by their sizes are separate lines.
