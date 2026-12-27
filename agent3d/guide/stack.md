# stack: do the deviations add up

[Guide](../project-guide.md) · [model3d.py](model3d.md)

`check` compares two bodies at their drawn sizes. Every printed or bought part is a little larger or smaller, and several parts that stand one on another add their deviations: the lid does not close, the battery rattles, the shaft jams. `stack` answers about such a chain.

```sh
uv run agent3d stack                          # every declared chain
uv run agent3d stack --chain 'lid*' --json
```

## Declaring a chain

Name the two ends, the axis and the limits of the gap between them:

```python
from agent3d import Chain, Scene

Scene("sensor-box", instances, chains=(
    Chain("lid closes", between=("battery", "lid"), axis="Z",
          at_least_mm=0.2, at_most_mm=1.0),
))
```

| Field of `Chain` | Meaning |
|---|---|
| `between` | the IDs of the two bodies whose gap is asked about, in any order |
| `axis` | `"X"`, `"Y"` or `"Z"` (a sign is allowed and changes nothing) |
| `at_least_mm` | less than this and it jams or does not close |
| `at_most_mm` | more than this and it rattles; give one limit or both |
| `through` | the IDs of the bodies of the loop between the ends, when it is not one |
| `measured_mm` | ID → the measured length of its link |
| `state` | the state whose bodies are in place; left out: the only one, or `--state` |

## How the loop is found

Two bodies **touch along the axis** when flat faces of them that look at each other lie in one plane (within 0.01 mm) and overlap. The loop is the way from one end to the other over bodies that touch: a lid rests on the rim of a box, a board on its floor, a battery on the board. Each body on the way is a **link**: the distance along the axis from the face where the way enters it to the face where it leaves. The links add up to the gap, so `gap_mm` is the gap in the model; `length_mm` is signed: what the link adds to the gap or takes from it. A body entered and left on one plane (a flat lid on a rim) is no link: its thickness does not matter.

- **The gap** is between the two faces of the ends that look at each other. Faces that touch count only when no open gap is there.
- **An end that touches nothing** (a shaft drawn in the middle of its play) is pushed away from the gap until it meets the other end: the gap is then the whole play, and `seated` says how far it was pushed. Only the other end is used for this: a floating body is not dropped onto a third one.
- **No loop** is `unknown`, with what each end touches: draw the body that holds the part (a post, a ledge, a boss), or bring the faces together.
- **Several loops** are `unknown`: the lid stands on the rim and on a post. Name the bodies between the ends with `through=("post", "box")`. Loops of the same lengths of the same bodies are one.
- Screws and bodies of `excluded` are no links.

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

`measured=False` adds `unmeasured_mm` (1 mm) to all but the first two, as in `check`. A print that is not `compensated` also comes out smaller by `shrink_xy` of the material: this moves `centre_mm` and not the spread.

**The printed number is not your printer's.** Published studies put desktop FDM at ±0.1 to ±0.3 mm (Byczuk and others, [euspen ICE26126, 2026](https://www.euspen.eu/knowledge-base/ICE26126.pdf), which also measured a systematic −0.12 mm on uncompensated outer sizes); a service bureau guarantees only [±0.5 %, at least ±0.5 mm](https://www.hubs.com/knowledge-base/dimensional-accuracy-3d-printed-parts/). Print a part, measure it, set `size_tol_mm` or `measured_mm`.

## The answer

`summary`, `problems` (chains that are not `within_limit`, with `why`), then `chains`: `gap_mm` as drawn, `centre_mm` (with shrinkage and measured sizes), `worst_case_mm` and `rss_mm` as (lowest, highest), the `links` in order with `length_mm`, `tol_mm`, `source` and `share`, and `measure_first`: the unmeasured link with the widest tolerance, the one to measure or tighten.

| `result` | Meaning |
|---|---|
| `within_limit` | the limits hold even with every part at its worst (worst case) |
| `at_risk` | the worst case crosses a limit, the root sum square does not: possible, not probable |
| `exceeded` | the root sum square crosses a limit: expect it in some of the builds |
| `unknown` | no loop, several loops, or a tolerance that is not known |

**Worst case** is the sum of the ±. **RSS** is the square root of the sum of their squares: it holds when the deviations are independent, centred on `centre_mm` and normal, with ± as three standard deviations, and then 99.7 % of builds fall inside. Copies of one print come from one printer and share their errors: then only the worst case covers them. `share` is the share of a link in the sum of squares.

`next` draws a section through the gap. Exit code 0 means answered: read `result`.

## What it does not see

Tilt and flatness, bent walls, elephant foot, a part that sits crooked or sideways, the fit of diameters and other curved faces, the give of soft parts, screws pulled tight. The drawn sizes themselves are yours: the tool does not judge them.
