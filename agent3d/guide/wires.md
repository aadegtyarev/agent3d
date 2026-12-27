# Wires: is there room for the harness

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [check](check.md)

A model without wires says that everything fits although nobody left room for them. Give a wire as a few points and a thickness: the tool makes a tube of it, and from then on it is an ordinary body of the assembly. `check` also answers how tightly it bends and how long it has to be. It does not look for a route: you lay it.

```python
from agent3d import cad

cad.wire("battery_lead", [(20, 15, 12), (20, 15, 17), (40, 15, 17), (42, 15, 9)],
         ("battery", "plug"), diameter_mm=2.5)
```

Put it into `Scene.instances` next to the other bodies. The first point goes into the first body of `ends`, the last into the second.

## From a box to the answer

A box with a rib between the battery and the board, and an LED glued into the lid. The lid comes off upwards.

```python
"""A lamp: a battery, a board, an LED on the lid: uv run agent3d check"""
from agent3d import Body, Instance, Operation, Scene, State, Step, cad

PRINTED = Body(material="petg", made="printed", hole=False)
BOUGHT = Body(material="bought_generic", made="bought")


def load():
    tray = cad.box(0, 60, 0, 30, 0, 20) - cad.box(2, 58, 2, 28, 2, 21)
    tray += cad.box(32, 34, 2, 28, 2, 14)   # a rib between battery and board
    bodies = (
        cad.solid("tray", tray, PRINTED),
        cad.solid("lid", cad.box(0, 60, 0, 30, 20, 22), PRINTED),
        Instance("battery", (4, 28, 5, 25, 2, 12), body=BOUGHT),
        Instance("board", (38, 56, 5, 25, 2, 4), body=BOUGHT),
        Instance("plug", (39, 46, 12, 18, 4, 9), body=BOUGHT),
        Instance("led", (48, 52, 13, 17, 16, 20), body=BOUGHT),
    )
    wires = (
        # Over the rib: up from the battery, along, down into the plug.
        cad.wire("battery_lead", [(20, 15, 12), (20, 15, 17), (40, 15, 17), (42, 15, 9)],
                 ("battery", "plug"), diameter_mm=2.5, g_per_m=9),
        cad.wire("led_lead", [(45, 15, 9), (50, 15, 16)], ("plug", "led"), diameter_mm=1.2,
                 g_per_m=3),
    )
    scene = Scene("lamp", bodies + wires)
    closed = State("closed", installed=("tray", "lid", "battery", "board", "plug", "led"),
                   mated={("led", "lid"): "the LED is glued into the lid",
                          ("plug", "board"): "soldered"})
    requests = {"open": dict(state="closed", group=("lid", "led"), limit_mm3=0,
                             paths=[Operation("lid up", (Step("+Z", 30),))])}
    return scene, {"closed": closed}, requests
```

`uv run agent3d check` answers (shortened):

```text
problems:
  request            result   bodies        what
  wire:led_lead      blocked  led_lead      on the way of 'lid up' of open its ends get 37.3 mm
                                            apart in a straight line, the wire has 8.6 mm (a
                                            lower bound: a routed wire needs more)
  open               at_risk  lid, tray     gap_mm: 0, required_mm: 0.78
  wire:battery_lead  at_risk  battery_lead  the legs are too short for the bend: inside radius
                                            3.75 mm at (20, 15, 17); allowed 5 mm (assumed: ...)
wires:
  wire          result   path_mm  buy_mm  spare_mm  bend_mm  min_mm  apart_mm
  battery_lead  at_risk  29.6     60      0         3.75     5
  led_lead      blocked  8.6      39      0                  2.4     37.3
```

- The LED lead is as long as the gap it spans: the lid cannot be lifted. Add `slack_mm=35` to it, and find room for the loop: the extra length is not drawn.
- The battery lead rises 5 mm from the battery and turns: 2.5 mm wire does not turn that tightly. Start higher, or take a thinner wire, or give the radius your wire really has in `bend_mm`.
- `open` is the lid lying on its box, as in any [`check`](check.md).

## The wire

| Argument of `cad.wire` | Meaning |
|---|---|
| `id`, `points` | a stable ID; two or more `(x, y, z)`, corners are rounded |
| `ends` | the two bodies the ends go into; `None` for a free end |
| `diameter_mm` | over the insulation |
| `ribbon_mm`, `across` | a flat cable instead: `(width, thickness)` and the direction of the width, `"+Y"`. Every leg is at right angles to it: a ribbon does not bend sideways or twist here |
| `kind` | `"wire"` (default), `"cable"`; a ribbon is `"ffc"`: chooses the default radius |
| `bend_mm` | the smallest **inside** radius your wire allows |
| `end_mm` | how far from an end point the wire may lie inside its end body; 2 by default |
| `slack_mm` | extra length for servicing: a lid taken off, a module pulled out |
| `bought_mm` | the length of a ready cable; without it `buy_mm` says how much to cut: path, `slack_mm` and 30 mm for the ends. With it `slack_mm` is not used |
| `g_per_m` | mass per metre, for [`rest`](rest.md) |

A state need not name a wire: it is installed where both its end bodies are. The wire is bought, of an unnamed material: the required clearance is 0.5 mm.

**An end body is a connector, a module, a board: not a printed wall.** What lies within `end_mm` of the point is not judged against that body, so a wall named in `ends` lets the wire through it without a hole. Draw the connector as a body of its own and put the point on its face.

Do not move a wire with `cad.moved` or a [variant](model3d.md#variants-parameters-own-scenes): its points would stay. Change the points and call `cad.wire` again.

## Default bend radius

Inside radius, in thicknesses, for a wire that stays put. It is an assumption, the answer says so. The defaults are tight: they stop what cannot be done, not what is bad practice. Give `bend_mm` from the datasheet of yours, and a larger one for a wire that flexes in use. For loose cores in a bundle give the diameter of one core, not of the bundle.

| `kind` | Radius | Source |
|---|---|---|
| `wire` | 2 × diameter | one careful bend: [Lapp H05V-K](https://products.lappgroup.com/artno=4510001PDF) (PVC) gives 2 × for cautious bending and 4 × for normal use; [Multicomp SiAF](https://www.farnell.com/datasheets/2922073.pdf) (silicone) 4 × fixed. Some makers are stricter: [Alpha Wire 3055](https://www.alphawire.com/disteAPI/SpecPDF/DownloadProductSpecPdf?productPartNumber=3055) asks 10 × |
| `cable` | 5 × diameter | [SAB USB 2.0 cable](https://www.sab-cable.com/products/automation-cables-and-wires/usb-20-s.html), 5 × for fixed laying |
| `ffc` | 10 × thickness | a rule of thumb, not a maker's figure: [wireharnessassembly.com](https://www.wireharnessassembly.com/news/flexible-flat-cables-ffc) |

## The answer of check

- **Room** is judged as for any body: `assembled:` finds overlaps where things stand (touching is fine, so wires in one channel may lie against each other), paths also ask for the clearance.
- **At its ends** the wire may overlap its end body within `end_mm` of the end point. The same body met anywhere else is a finding, and so is any other body.
- **`wire:ID`** is a request the tool adds for each wire. `blocked`: an end is more than 0.5 mm from its body; the path or a move needs more than the wire has. `unknown`: no state that is [checked as assembled](check.md#overlaps-as-assembled-and-mated) holds the wire together with both its ends (absent, an end absent, excluded), so its room was never judged. `at_risk`: a corner tighter than allowed, with its place. A corner whose legs are too short is drawn with a radius that fits (0: a sharp corner) and named.
- **`wires`** lists for each: `path_mm`, the length of the path; `buy_mm`, the bought length or what to cut; `spare_mm`, the length beyond the path, **which is not drawn: room for it is not checked**; `bend_mm`, the tightest corner, against `min_mm`, the smallest radius allowed; `apart_mm`, the farthest the ends get on the moves. With `--request`: `allowed_by` and the moves one by one (`moved`).
- [`picture --problem wire:ID`](picture.md) draws the wire of a finding with the places marked.
- **A moved end.** A request that moves one end body (a lid with an LED) does not treat the wire as an obstacle and names it in `wires_not_seen`. The straight distance between the ends at the farthest moment of the way (the ends of the steps, every degree of a turn), over all the paths of the request, is compared with the length the wire has (`bought_mm`, else path and slack). It is a lower bound: `clear` does not say that the loop finds room. **Declare the closed state too**: the pinch under the closed lid is found there by `assembled:`. A wire with both ends in the group moves with it.

## Other commands

- [`disassemble`](disassemble.md) ignores wires and names them in `wires_ignored`.
- [`rest`](rest.md) counts their mass; without `g_per_m` it answers `unknown`.
- [`parts`](printing.md#parts) lists them in `buy` with the length to buy or cut.
- [`picture` and `view`](picture.md) draw them.
- [`export mujoco`](export.md) and [`heat`](heat.md) leave them out and name them in `wires_left_out`; the export also gives their mass (`wires_left_out_g`), which its `mass_g` is without. [`stack`](stack.md) does not take them as links. [`challenge`](challenge.md) does not doubt `wire:` answers.
- A body moved away from an end (a [variant](model3d.md#variants-parameters-own-scenes)) is found by `wire:ID`.

## What it does not see

No route is searched and nothing sags: the wire is stiff and stays where you drew it, without clips. Not checked: a wire crossing itself; the length for a request with its own `scene`; a moving end snagging the wire. Connector plugs are not part of a wire: draw them as bodies. A cable of several cores is one tube. Twisting, wear on edges, current and heating are not looked at.
