# kicad: a board from KiCad in the model

[Guide](../project-guide.md) · [model3d.py](model3d.md)

One call turns a `.kicad_pcb` into bodies, and every command works with them: does the board fit the housing, do the connectors meet their cut-outs, the holes their posts, how warm it gets. The board is only read, never changed; no housing is drawn. KiCad 6 or newer wrote the file (an older one is refused: open it and save it); KiCad itself need not be installed.

## In model3d.py

```py
from agent3d import kicad

main = kicad.read_board("main", "board.kicad_pcb", models=["3d"])

def load():
    scene = Scene(MODEL, (*main.instances, tray), pairs=main.pairs)
    closed = State("closed", installed=(*main.ids, "tray"), mated=main.mated)
    return scene, {"closed": closed}, {}
```

A project that runs as it is: `examples/kicad-board` in the tool's repository.

The lower left corner of the outline's box, seen from above as in KiCad, is x = 0, y = 0; the underside of the board is z = 0. `at=Location(...)` of build123d moves the board into the housing. `main.size` is (x, y, thickness), `main.holes` are `((x, y, z), diameter)` on the underside: build the posts from them.

| Body | What it is |
|---|---|
| `main` | the board: outline with cut-outs and islands in them, unplated holes and plated ones from `min_hole_mm` (2 mm); vias are ignored |
| `main.J1` | a component of its own: from 3 mm above its side or 8 mm long (`large=(height, side)`), or named in `own` or `bodies`; its real solids, leads through the board too |
| `main.top`, `main.bottom` | the other components of a side: each a box of its model from the board's face; one with leads past the other face keeps its real solids |

A small component that hangs below its face beside the board or in a hole of it (a mid-mount socket) is a body of its own.

`main.merged` says which references are in the merged bodies. Components marked "do not populate" are left out (`main.not_fitted`), and so are footprints with no pad to solder and no model: logos, mounting holes (`main.skipped`).

| Argument | |
|---|---|
| `models` | folders with 3D models, found by file name (STEP, VRML as a box); relative to model3d.py |
| `library=True` | download what is nowhere else from [KiCad's library](#kicads-library) |
| `own=("J*",)` | references that are bodies of their own |
| `heights={"C3": 11, "FID*": 0}` | the height over the courtyard instead of a model; 0: nothing there |
| `bodies={"U1": {"power_w": 1, "max_c": 85}}` | fields of [`Body`](model3d.md#bodies); also `"board"`, `"top"`, `"bottom"` |
| `mass_g=25` | the weighed board with its parts, shared by volume: [`rest`](rest.md) needs masses |

**A component without a model is not in the model at all:** stderr and `main.missing` name it with the reason (not found, not readable, a download that failed); give its height in `heights` from the datasheet. A component of which one of several models is lost is drawn by the others and named there too. Refused by name: an entry of `own`, `heights` or `bodies` for a part that is not populated; of `own` or `bodies` for one of height 0 or with nothing to solder and no model; of `bodies` for one without a model (its power would be lost). `main.misplaced` names a model that lies over 1 mm outside its footprint: look at it.

**Clearances.** A board's sizes are drawings, not measurements (`measured=False`, `source` the file): 1 mm is added to every required clearance. A post in a hole touches by design: `Pair("main", "tray", "slides", "on the posts")`. The overlaps among the board's own bodies are in `main.mated`: put it into every state.

A part drawn by [`build()`](parts.md) that calls `read_board` is built every time; one that uses numbers of `main` is cached as usual.

## What is on the board

```sh
uv run agent3d board --pcb board.kicad_pcb --models 3d          # a line per component
uv run agent3d board --pcb board.kicad_pcb --models 3d --json   # everything, with places and nets
```

No `model3d.py` is needed. Each component: reference, value, its other fields as they are (projects name the part number differently), footprint, side, place, size and height or why there is no model, the net of every pad. Text only counts the small resistors and capacitors that have their models.

## Heat of a board

agent3d computes no power and looks nothing up: the mode of work and the currents are not in the file. The way to `power_w`:

1. Take the list of `agent3d board`; find what can heat: regulators, chargers, power switches, radio modules, motor drivers, diodes and resistors in the power path.
2. Read their datasheets. Ask the person for the currents and the mode.
3. A linear regulator: (Vin − Vout) · I. A switching one: Pout · (1 / efficiency − 1). A switch or a resistor: I² · R.
4. Write `bodies={"U1": {"power_w": …, "max_c": …}}` with the source and the assumed current in a comment. What is not known stays unknown, not zero: [`heat`](heat.md) lists it in `no_power`, with the references in `no_power_within`; `power_w` on `"board"` does not cover the components that are not drawn.

## KiCad's library

A model path under `${KICAD8_3DMODEL_DIR}` and the like is looked for in `models`, then in an installed KiCad, then, only with `library=True` (`--library`), in [kicad-packages3D](https://gitlab.com/kicad/libraries/kicad-packages3D) on the net. Downloads are kept in `kicad-library/` beside model3d.py and not asked for again; a file the library does not have leaves a `.absent` mark there; any other failed download is tried again by the next run. Commit the folder and the check needs no net. The models are [CC-BY-SA 4.0 with an exception](https://www.kicad.org/libraries/license/) for designs that use them: passing the folder on is under that licence.

## What it does not do

- Models embedded in the board file (`kicad-embed://`) are not read: give the file in `models` or a height.
- A VRML model is the box of its points; one whose transforms move its parts is not read.
- Copper, solder and the leads of a footprint without a model are not drawn. Variants of KiCad 10 are not read: the default one is.
