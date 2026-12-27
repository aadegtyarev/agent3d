# stack: do the deviations add up

[Guide](../project-guide.md) · [model3d.py](model3d.md)

`check` compares two bodies at their drawn sizes. Every printed or bought part is a little larger or smaller, and several parts that stand one on another add their deviations: the lid does not close, the battery rattles, the shaft jams. `stack` answers about such a chain.

```sh
uv run agent3d stack                          # every declared chain
uv run agent3d stack --chain 'lid*' --json
```

**You name the loop.** A chain is the gap between two bodies and the bodies that decide where those two are, in order. The tool finds the flat faces where neighbours meet, measures each body between them and adds up. It does not look for the loop itself: a wrong guess reads as a pass.

## From a box to the answer

A printed box with bosses for a board, a pouch cell on the board, a flat lid on the rim. Does the lid close over the cell, and does the cell rattle?

```python
"""A box with a board and a cell: uv run agent3d stack"""
from agent3d import Body, Chain, Instance, Scene, State, cad

PRINTED = Body(material="petg", made="printed", hole=False)


def load():
    box = cad.box(0, 60, 0, 40, 0, 20) - cad.box(2, 58, 2, 38, 2, 21)
    for x in (2, 52):
        for y in (2, 32):
            box += cad.box(x, x + 6, y, y + 6, 2, 5)   # a boss under the board
    parts = (
        cad.solid("box", box, PRINTED),
        Instance("board", (2, 58, 2, 38, 5, 6.6), body=Body(material="pcb_fr4", made="bought")),
        Instance("cell", (10, 50, 8, 32, 6.6, 16.6),
                 body=Body(material="pouch_cell", made="bought")),
        cad.solid("lid", cad.box(0, 60, 0, 40, 20, 22), PRINTED),
    )
    lid_closes = Chain("lid closes over the cell", ("cell", "board", "box", "lid"),
                       axis="+Z", at_least_mm=0.5, at_most_mm=4.0)
    scene = Scene("cell-box", parts, chains=(lid_closes,))
    return scene, {"closed": State("closed", installed=("cell", "board", "box", "lid"))}, {}
```

The loop reads: the cell lies on the board, the board on the bosses of the box, the lid on the rim of the box, and the gap is between the lid and the cell. `axis="+Z"` says the gap is above the first body, the cell. `uv run agent3d stack` answers (shortened):

```text
result: at_risk
why: worst case only: up to 4.34, above at_most_mm 4
assumed: cell, board, box
gap: side: +Z of cell, from_face: cell at Z=16.6, to_face: lid at Z=20
gap_mm: 3.4        centre_mm: 3.34
worst_case_mm: 2.34, 4.34
rss_mm: 2.724, 3.956
links:
  body   length_mm  tol_mm  source                 span           share
  cell   -10        0.5     pouch_cell, reference  Z 16.6 to 6.6  66%
  board  -1.6       0.3     pcb_fr4, reference     Z 6.6 to 5     24%
  box    15         0.2     printed, assumed       Z 5 to 20      11%
measure_first: cell
```

The lid is no link: it is entered and left on its underside, so its thickness does not matter. The middle of the range is inside the limits, the worst case is not. Measure the cell first: add `measured_mm={"cell": 10.2}` to the chain and run again.

## Declaring a chain

| Field of `Chain` | Meaning |
|---|---|
| `name`, `loop` | the IDs of the bodies of the loop in order, each meeting the next; the gap is between the last and the first; an ID is written once |
| `axis` | a signed axis: `"+Z"` asks about the side of the first body that looks up, `"-Z"` down |
| `at_least_mm` | less than this and it jams or does not close |
| `at_most_mm` | more than this and it rattles; give one limit or both |
| `measured_mm` | ID → the measured length of its link |
| `state` | the state whose bodies are in place; left out: the only one, or `--state`, which may not name another |

- **The faces.** Two neighbours meet where flat faces of them that look at each other overlap. A drawn clearance up to 0.5 mm is closed, as gravity or a screw would, and listed in `moved`; a wider one is `unknown` with the distance.
- **A housing of one body** is both the floor and the roof: write it once, at the end. `Chain("roof", ("board", "standoff", "box"), "+Z", ...)` measures from the board up to the roof, with `"-Z"` down to the floor. A cell that lies on the floor itself: `("cell", "box")`.
- **Several supports of one height** (four standoffs): name any one of them.
- **Meeting before the flat faces do** (a rib dug into a part, a domed LED, a round rib) is `unknown`: the link would be measured on the wrong face. Name the pair that really meets, or change the model.
- Screws and bodies of `excluded` are no links.
- **A board with tall parts** is one body with one ±: a component whose height has its own tolerance is better drawn as a body of its own, or covered by `size_tol_mm`.

`gap` names the side and both faces with their coordinates: read it first, it says what was measured. `span` of a link is where on the axis it begins and ends; `measured_mm` further than three tolerances from that length is refused, so it is not a different size of the part (the outside height of a box for its inside depth).

## Tolerances

The ± of one link, the first of these that is there:

| Source | ± mm |
|---|---|
| `measured_mm` of the chain | 0.05, the error of a calliper (assumed) |
| `Body(size_tol_mm=…)`: a datasheet, or what your printer holds | yours |
| `made="printed"` | 0.2 (assumed) |
| `made="bought"` | `tol_mm` of the material in `materials.json` (`pouch_cell` 0.5, `pcb_fr4` 0.3), else 0.5 (assumed) |
| `made="machined"` | `it_grade` or `iso2768` for the length of the link; without them `unknown` |
| `made="virtual"` | 0 |
| no `Body`, or no `made` | `unknown` |

`measured=False` adds `unmeasured_mm` (1 mm) to all but the first two, as in `check`. A print that is not `compensated` also comes out smaller by `shrink_xy` of the material: this moves `centre_mm` and not the spread. **On Z this is rough:** the same number is applied, though the height of a print depends more on the first layer and the layer height than on shrinkage.

**The printed number is not your printer's.** Published studies put desktop FDM at ±0.1 to ±0.3 mm (Byczuk and others, [euspen ICE26126, 2026](https://www.euspen.eu/knowledge-base/ICE26126.pdf), which also measured a systematic −0.12 mm on uncompensated outer sizes); a service bureau guarantees only [±0.5 %, at least ±0.5 mm](https://www.hubs.com/knowledge-base/dimensional-accuracy-3d-printed-parts/). Print a part, measure it, set `size_tol_mm` or `measured_mm`.

## The answer

`summary`, `problems` (chains that are not `within_limit`, with `why`), then `chains`: `gap`, `gap_mm` as drawn with the clearances closed, `centre_mm` (with shrinkage and measured sizes), `worst_case_mm` and `rss_mm` as (lowest, highest), `assumed` (the links whose ± is nobody's measurement; a `within_limit` with it holds only as far as the assumption), the `links` in order with `length_mm`, `tol_mm`, `source`, `span` and `share`, `moved`, and `measure_first`: the unmeasured link with the widest tolerance, the one to measure or tighten.

| `result` | Meaning |
|---|---|
| `within_limit` | the limits hold even with every part at its worst (worst case) |
| `at_risk` | the middle is within the limits, a range is not: `why` begins with `RSS` (expect it in some of the builds) or `worst case only` (possible, not probable) |
| `exceeded` | the middle of the range itself is outside a limit: expect it in every second build or more |
| `unknown` | the loop does not close as declared, or a tolerance is not known |

**Worst case** is the sum of the ±. **RSS** is the square root of the sum of their squares: it holds when the deviations are independent, centred on `centre_mm` and normal, with ± as three standard deviations, and then 99.7 % of builds fall inside. Copies of one print come from one printer and share their errors: then only the worst case covers them. `share` is the share of a link in the sum of squares.

`next` draws a section through the gap. Exit code 0 means answered: read `result`.

## What it does not see

**Whether you named the right loop.** A loop that skips the body which really holds a part (foam instead of the rim, the box instead of the glued lid) is answered as written. Also: a body the loop does not name that reaches into the gap, tilt and flatness, bent walls, elephant foot, a part that sits crooked or sideways, the fit of diameters and other curved faces, the give of soft parts, screws pulled tight. The drawn sizes themselves are yours: the tool does not judge them.
