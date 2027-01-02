# picture and view: showing the model

[Guide](../project-guide.md) · [model3d.py](model3d.md)

**A picture checks nothing:** a thin overlap or a gap is not visible on it. Judge by [`overlaps`](ready.md#what-it-runs) and [`ready`](ready.md).

```sh
uv run agent3d picture                                        # isometric view
uv run agent3d picture --out back.png --from 25,140           # elevation and azimuth of the camera, degrees
uv run agent3d picture --out cut.png --cut Y=20 --from front  # a section by the plane Y = 20
uv run agent3d picture --out inside.png --hide 'lid*' --hide plug   # without these bodies
uv run agent3d picture --out board.png --body board --body 'tr*'    # only these
```

- **Which bodies.** `--state STATE`: those installed in it; without it the only state of the project, and all bodies when there are several.
- **From where.** `--from`: `front` (from −Y), `back`, `left` (from −X), `right`, `top`, `bottom`, `iso` (default) or `"elevation,azimuth"`; the azimuth counts from +X towards +Y. Write a negative elevation with `=`: `--from=-30,45`. The projection is parallel.
- **A section.** `--cut X=…`, `Y=…` or `Z=…`: the half on the camera's side is removed, the cut faces are painted in a dark shade of the body. `cut_seen` of the answer says from where one looks and which half is kept: `seen from -Y, kept y > 0`.
- **A problem.** For a request with a finding (`blocked`, `at_risk`, `unknown`): `uv run agent3d picture --problem REQUEST`. It runs the request and shows its worst pair, the one `ready` names first in `requests`, in the pose of the path where it was found, or, if a gap has no such pose, where the pair is closest: the two bodies red and blue, the others transparent, the common volume yellow and labelled; without an overlap the gap of the answer is labelled. The other pairs are in `problem.other_pairs`. A request without findings has nothing to show (code 2). Without `--out` the file name is made of the model and the request.
- **The answer** names the file (`--out` without an extension gets `.png`), the drawn bodies with their colours, `hidden` (not taken) and `cut_away` (cut off whole). The picture lists the bodies while there are at most 16. Nothing to draw (`--body`, `--hide`) is a refusal, as in `view`.

No window or screen is needed (server, SSH). On Linux without them VTK needs the system's `libEGL` or `libOSMesa`; without both the answer is a refusal that names them (code 2).

Colours: `Body(color="#rrggbb")`. Do not add bodies for the picture only: every body of the model goes into the checks and into printing.

`picture --problem apart:state:BODY` draws the pair of an `apart:` answer that moves `BODY`.

## Several views and sheets

```sh
uv run agent3d picture --from front --from left --from top   # one picture: a grid of views, each named
uv run agent3d picture --sheet face                          # the sheet face of SHEETS in model3d.py
uv run agent3d picture --sheet '*' --out pictures            # all sheets into a folder
```

With `--sheet`, `--out` ending in `.png` is the file of one sheet (refused with several sheets), anything else is a folder whose files are named after the sheets; without `--out` they are named after the sheets in the current folder. Two sheets whose names would give one file are rejected.

With repeated `--from` the model, state, section and set of bodies are common; such pictures and sheets carry no list of bodies and no axes, what is drawn is in the answer.

## Sheets of several views

Labelled views to show to the owner are described in `model3d.py` by the dictionary `SHEETS`; you need no PyVista scripts of your own:

```python
from agent3d import Label, Panel, Segment, Sheet

SHEETS = {"face": Sheet(title="Face: camera and sensor", columns=2, panels=[
    Panel("front", view="front", marks=(Label("lid", "lid"),)),
    Panel("section through the camera", view="left", cut="X=0",
          marks=(Segment((0, 0, 10), (0, 20, 25), "+63°", "#d64541"), Label("spot", (0, 20, 0)))),
    Panel("lid off", hide="lid*"),
    Panel("paw in two positions", overlay=("stowed", "down"),
          marks=(Segment((-60, 0, 0), (60, 0, 0), "floor"),)),
])}
```

- **A panel** is one view. `view`, `cut`, `state`, `bodies`, `hide` mean the same as `--from`, `--cut`, `--state`, `--body`, `--hide`; `model` is a model of `MODELS` (or `--model`), `params` as `--params`. A panel's own `model` and `params` beat `--model` and `--params`. A panel with nothing is an ordinary picture. `caption` is its title, a line break `\n` is kept.
- **`frame=((x0, x1), (y0, y1), (z0, z1))`** is a close-up: this box of the model fills the panel.
- **Marks**, with points in model coordinates, mm. `Label(text, where)` is a note at the side with an arrow to a body (ID) or a point; the arrow goes to the visible part of a body, and for a fully hidden one to its middle, ending in a **hollow dot**; such labels are named in the panel's `hidden_labels` and in `notes`. A label or segment wholly outside the panel (with `frame`) is a refusal. Long text wraps; labels with no room are named in `crowded_labels`. `Segment(a, b, text, colour)` is a line seen through everything: a sensor ray, the floor line, a threshold. Rays and spots are computed by the project: it knows its sensor.
- **Overlaid poses:** `overlay` is a list of states (strings) or parameters (dictionaries, added to the panel's `params`). A body with the same geometry in all of them is drawn once, solid; the others are translucent in each of their positions. A label on a moving body points to the first position of the list where it is visible; mark another position with a point.
- **A model is built once,** however many panels show it.
- **The answer** is the file and, per panel, model, state, bodies, view, section, cut off (`cut_away`) and translucent (`see_through`). A mark on a body that is not in the panel, a wrong point, view or section is a refusal with the names of the sheet and panel (`sheet`, `panel`). The file name is the sheet's name.

`agent3d list` names the sheets in `sheets`.

## The order of assembly

```sh
uv run agent3d ready                                          # once the changes are done, once more after the fixes
uv run agent3d picture --assembly --state closed --out assembly.pdf
```

A4 pages of a PDF: the order that [`ready`](ready.md#does-it-come-apart) and [`view`](#view-in-3d) have, reversed, from the same kept answers only: an order that is not kept is refused (code 2) with the command that checks it (`next`) and its estimate (`estimate`), never searched here (run `disassemble` first, with the same `--state`: a state that holds less than the others keeps its order too). First what stands at the start, then one picture per step: what already stands is pale, what is added is orange, drawn off its place with an arrow for every move; identical screws or printed parts put in one after another the same way are one step. A group that comes apart itself is put together first, aside, in pictures of its own, and goes in as one. `glued` pairs are listed over the first page with their reasons, and so are the wires, to be laid by hand, with the step after which both ends are in place and the step before which the wire must lie, when a later one closes over it; a step over a `snaps` pair says so. The place of what goes in is outlined, but not of a set of several different bodies. The title and the default file name carry the model, `--variant` and `--params`, the title also the date and time of the run.

- **Only of a good model:** the order must be `good_to_print` and the last full [`ready`](ready.md#what-has-not-been-run) of this very version of the model (of its `--variant` and `--params`) must have passed. Else this is refused (code 2) with what is unsettled, the `ready` missing, outdated or not passed, and the commands that ask. A state of one body is refused: nothing to assemble. `--draft` draws it anyway, every page marked DRAFT, the held bodies and the open points at the end. `picture` itself records nothing.
- The view is chosen for each step among six oblique ones, its caption says when it turns, and what hides the place is see-through (`see_through`). Names that do not fit a caption are listed in full at the end. A body or a place too small to see is said on its picture and in `notes`.
- This is one order of several, and solder and tightening are not known to the tool: read the pages before you give them to whoever assembles.

## A stress map

```sh
uv run agent3d strength --report strength.json --fields stress.npz   # make the files
uv run agent3d picture --fields stress.npz --case steady       # one case on the bodies
```

The bodies of the case are coloured by the largest principal stress: the top of the scale is the limit of the case (with [a limit per body](strength.md#declaring-loads) each body is drawn as a share of its own), magenta is above it, grey is a body without a field. Tension only: compression reads 0. The peak of each body is a numbered dot, its numbers and mesh size are written under the picture. `--case` may be left out when the file holds one case; `--state`, `--body`, `--hide` and `--from` work as usual, `--cut`, `--problem`, `--sheet` and a second `--from` are refused. What the map is worth is [what strength is worth](strength.md#the-stress-fields): **at the edges of joints, contacts, loads and sharp corners it may read 2 to 5 times too low.**

## View in 3D

```sh
uv run agent3d view --out model.html                  # open the file in a browser, on a phone too
uv run agent3d ready --report ready.json
uv run agent3d view --fields stress.npz --show strength.json --show ready.json --out model.html
```

One page with no network or server: turn, zoom (mouse or fingers), cut by three planes, hide bodies in the list. The library's own toolbar is hidden; a quiet column of round buttons at the top right takes its place: **View** (each tap goes to the next of isometric, top, bottom, front, back, left, right, and names it), **Cut** (the three planes of the library's Clip tab), **Parts** (the list of bodies with an eye each; on a narrow screen a second tap of Cut or Parts closes the panel, on a wide one the panel stands beside the model) and **Axes** (axes and grid) and **Take apart** (the fifth, arrows out from a centre; its panel stands at the bottom only while it is open, and a second tap or × closes it and puts the bodies back) and **Measure** (the sixth, a ruler: tap two points, edges or faces of the model, by mouse or finger, and a small panel at the bottom gives the distance and dx, dy, dz in mm, measured in the page by the library's distance tool; a second tap of the button or × turns it off and clears the marks; while it is on, a tap does not pick a body). The library's own button that pulls all bodies apart is not there. On a narrow screen (or with a finger) the targets of the list and the bottom buttons are at least 44 px; the page is dark when the browser asks for a dark scheme. `--state` and `--params` work as for the picture. The page only shows finished answers; it judges nothing.

The page opens with the model alone. One quiet line of small chips at the bottom (one line, it scrolls sideways and never wraps) holds the views and, when there are findings, the Findings chip; each panel opens above it, one at a time.

### The buttons of views

A chip of that line shows a group of bodies in one tap; the chosen one has an accent outline. A button that would change nothing is not there, and a project with nothing but **All** has no such chips.

| Button | What is shown |
|---|---|
| **All** | every body of the page, those switched off in the list too |
| **See-through** | every body, the housing faded: a tap takes what is behind it, and the faded body only where nothing is behind |
| **No housing** | without the housing |
| **Electronics** | only the electronics |

- **Housing** is every `printed` and `machined` body.
- **Electronics** is what `Body(electronics=True)` says; without that field: the wires of [`cad.wire`](wires.md) and, of the bodies not printed or machined, those of a [KiCad board](kicad.md), of `material="pcb_fr4"` and those with `power_w` above 0. So a part that takes no power or has none given (a camera, a connector, a button) needs `electronics=True`, and a heater that is not electronics `electronics=False`. The housing stays in the view, see-through. The page says how many `bought` bodies it leaves out without being told what they are, and to mark them with `electronics=True`; `electronics=False` on screws and bearings takes them out of that count. Nothing is guessed from names.

The buttons set the eyes of the list, so taking apart never brings a hidden body back. Marks of findings stay.

**Take apart** is one slider over the order in which the state comes apart, as [`ready`](ready.md#does-it-come-apart) found it (its title says whether it is good to print). `view` only reads the answers that `disassemble` kept for this version of the model (`ready` keeps what it searched itself, which is not always all) and never searches: a state whose order is not kept has a panel that says so, with the command that checks it and its time (`the order of closed is not checked: agent3d disassemble --state closed, about 2 min`; `--estimate` of that command says the same), and the answer has it in `order_not_checked`; the page is written at once. The line under the slider names the move (no directions: the tool does not know which side of a product is its front), a part that is out goes on past its checked way until it is clear of the rest and of the way of every part taken later, so what leaves first ends furthest (an exploded view), and the view backs off to show it all unless you have turned or zoomed it. A group that comes off as one is taken apart once it is out: tap a part of it and the group goes out first, then the part. "Back" and "Forward" go by one move, "Assemble all" puts everything back.

- **A tap on a body**, while this panel is open (else it only names the body), selects it and shows it out, the way it went: first only what it waits for (a group it belongs to comes off whole, then the body leaves it, and the title names the group), then the body; "Back" and the slider go through those moves. What is out stays out, and steps further away when it would stand in the way of a part taken later. A tap beside the model gives the slider back to the whole: to the right the rest comes apart, to the left what is out goes back.
- **A tap on a body that is out**: the slider stands at its right end, and dragged left puts it back. What it waits for and was put back meanwhile comes off first.
- **A body that does not come off** says what is in the way, and those bodies turn red. One that leaves only together with another says with which; one the state excludes says it is left out.
- **Other moves**, folded: the paths of your requests (from `--show` of a `ready` report), each with its verdict and a slider of its own.

The slider knows only the moves of the order: see [what it does not try](ready.md#the-moves-it-tries).

**Findings (N)** holds the layers and the findings, N of them waiting for a decision (no number: none is listed, which without a report of `--show` says nothing): a finding that several states share is listed once, the bodies still to be measured are counted in one line; red is `blocked`, amber `at_risk` or `unknown`, and the gaps a [`Pair(…, "accepted", …)`](declare.md#how-two-bodies-part-anyway) keeps are grey, folded and not counted. There are hundreds at times, so the list is one line per body (its name, how many findings, the worst result), the worst first; the bodies with a finding are tinted on the model, red for `blocked` and amber for the rest that waits. A tap on a line flies to the body and opens its findings one level down, with a numbered dot for each at its place; a tap on one of those marks its place and lights its two bodies. A finding of no single body is in the line "not of one body". What the options add:

| Option | What appears |
|---|---|
| `--fields stress.npz` | a switch: material colours, or the stress and the displacement of each case, with its scale and peak; `--case` takes only some cases |
| `--show ready.json` | the findings of a `ready --report` as numbered marks and a list (a click brings the camera there), and the paths of the requests under "Other moves" |
| `--show strength.json` | the pairs of a `strength --report` that are not `within_limit` as marks at their places; under a stress or displacement layer only those of its case |
| `--show steps.json` | the order of `disassemble --json > steps.json` as another order to choose for the slider |
| `--show heat.json` | from `heat --json > heat.json`: a temperature layer per way of cooling and the bodies not within their limit as marks, see [below](#temperatures) |

`--show` may be repeated. A mark of a path finding is where the two bodies meet in the pose of the finding, not where they stand. Marks are shown while the findings are open and nothing is apart. A mark stays when its body is hidden or cut away, and on a cut the faces are in the body colour: the map is on the surface only.

### Temperatures

```sh
uv run agent3d heat --json                            # save its output as heat.json
uv run agent3d view --show heat.json --out model.html
```

Each option of [`heat`](heat.md) is a layer: **the high end of the range at typical load, one value for the whole body, not a map inside it.** The scale runs from the lowest room temperature to the highest value of all options, so the options compare by colour. A body without a row in `temperatures_c` is grey "no temperature", a wall too. The marks are the `problems` of the answer (as built), in the middle of their bodies.

**What is older than the model** is said in the answer (`notes`) and on the page. A stress field whose question changed is not shown (a picture of it is refused); findings and paths of an older report are shown and marked "older than the model": the slider then moves as `model3d.py` says now, the verdict is of then. After an update of the tool everything counts as older. A `disassemble` or `heat` answer keeps no version, so make it again after an edit. Paths of a request with a `scene` of its own are not shown.

Inside are [three-cad-viewer](https://github.com/bernhard-42/three-cad-viewer) (MIT) and the triangles of the bodies: about 2 MB plus the model; each case of a stress map adds about as much as its mesh (for two parts of 15 000 surface triangles each, about 1 MB per case).
