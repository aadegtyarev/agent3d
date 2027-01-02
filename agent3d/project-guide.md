# agent3d in a 3D project

For the developer of a product and their agent: an enclosure, a robot, any assembly of parts. One file, `model3d.py`, lies next to the model and describes its bodies, states and operations. One command, `agent3d`, answers questions about it: JSON for programs, the same as text for people.

agent3d answers only about what `model3d.py` declares, and every answer says what it does not prove. A picture checks nothing, paths are declared moves of rigid bodies, clearances are typical values and not your printer's, strength is a linear elastic calculation. The limits are on each command's page.

## How it works

```mermaid
flowchart TD
    M["model3d.py of the project<br/>bodies, states, requests, cases of loading<br/>solids by build123d"] --> R["reading the project<br/>parts made by build() cached in .cache/"]
    R --> L["Look: list, picture (PyVista),<br/>view (three-cad-viewer)"]
    R --> C["Check: sight, stack, disassemble, rest, drop<br/>(build123d solids, Manifold)"]
    R --> S["Calculate: strength (NGSolve),<br/>heat (ht, fluids),<br/>route (dijkstra3d)"]
    R --> P["Before printing:<br/>ready, challenge, drawings, printing,<br/>parts, export 3mf<br/>(build123d, Manifold, lib3mf)"]
    L --> A["answer: JSON or text,<br/>PNG, HTML, SVG, report files"]
    C --> A
    S --> A
    P --> A
    A --> O["the owner decides<br/>what to change"]
    O -->|edit the model| M
```

## Where to begin

**Before the first sketch, interview the owner** as [Take the initiative](guide/initiative.md) says (one question at a time, with your recommendation), and skip what is already clear:

1. What is it and what is it for?
2. Where does it stand or move?
3. The size limits?
4. What goes inside: bought parts, a KiCad board, batteries?
5. What matters most (strength, looks, a quick print, quiet), and the numbers behind it: the power of warm parts, the loads, the height of a drop?
6. The plastics at hand?
7. Photos or a hand sketch?

A number the owner does not know goes into the open questions; never guess it. Then write the brief in two or three lines: what, where, limits, inside, what matters most, the checks it implies (such as "a drop from 0.5 m", "the board below 80 °C") and the open questions. Show it to the owner before the sketch. The checks of the brief become declarations in `model3d.py` ([loads, heat, drop](guide/model3d.md)), and the brief is kept in the project, as `BRIEF.md` next to `model3d.py`, so that the next session reads it.

**A new product or a change of layout starts as a sketch in the model:** boxes at their places, each `Body(..., sketch=True)`, checked like any model, never a separate drawing script ([Start with a sketch](guide/sketch.md)). When the owner agrees to the layout, the boxes are replaced one at a time, and each part has two entries; the owner chooses:

- **From the look.** Draw the shell: shape, proportions, colour. Then place the bought parts inside.
- **From the inside.** Place the bought parts as boxes of their sizes (a [KiCad board](guide/kicad.md) comes whole), then draw the shape around them.

Both lead here (a sketch body is checked by the same steps, on its envelope; the parts that replace it keep its envelope as a `GROUPS` entry with a box, [sketch](guide/sketch.md)):

1. **Show.** [`agent3d picture` or `agent3d view`](guide/picture.md): the owner looks at the shape while changing it still costs nothing. Ask [`agent3d overlaps`](guide/ready.md#what-it-runs) for what overlaps, and [`agent3d rest`](guide/rest.md) for mass and balance.
2. **Lay out.** Shell and contents together: `agent3d overlaps`, `agent3d fit` (does a plug or a card pass), `agent3d sweep` (what a body pushed along a way meets first). Lay the [wires](guide/wires.md) too ([`agent3d route`](guide/route.md) proposes a way), or nobody has left room for them.
3. **It does not fit: find a compromise.** Show the owner a picture of the place that is in the way (`agent3d picture --problem REQUEST`) and two or three ways out, each with its price: move parts, take another one, enlarge the enclosure by so many millimetres, change the shape here. The owner chooses. Then step 1 again.
4. **Detail.** Real walls, fixings, screws. After every edit ask the question of what changed, each takes seconds: `overlaps`, `screws`, `thin`, `fit`, `sweep`, `near`, `section`, `holes`; `origin` names the line that made the face at the point of a finding ([editing](guide/editing.md#the-edit-cycle)). A part that does not come out: [`agent3d disassemble`](guide/disassemble.md). Loaded: [`agent3d strength`](guide/strength.md) (one body: `agent3d run fem`). A camera or sensors: [`agent3d sight`](guide/sight.md). Parts that stand one on another: [`agent3d stack`](guide/stack.md). Warm electronics: [`agent3d heat`](guide/heat.md). Can fall: [`agent3d rest`](guide/rest.md) and [`agent3d drop`](guide/drop.md).
5. **Before printing**, once the changes are done: [`agent3d ready`](guide/ready.md) (minutes on a large model; it prints only what it finds and what it did not check, and covers the ways, whether every part comes out and is held, screws, thin walls, printing and the plugins in `plugins/`); it checks [only what `model3d.py` declares](guide/ready.md#what-it-runs); then [fix its lines and run it once more](guide/ready.md); what it still finds goes to the owner as a list. Then [`agent3d challenge`](guide/challenge.md); measure the bodies that `ready` names in `wait for measurements` and find drawings for those without a source of their size, and let another agent compare the bought parts of the model with their drawings: the tool cannot; [`agent3d printing`](guide/printing.md) (which side down, what will not print), then `agent3d export 3mf` for the slicer and `agent3d parts` for what to buy; [`agent3d drawings`](guide/drawings.md) gives sheets to compare the print with.
6. **Hand over**, if an engineer finishes the model in a CAD: [`agent3d export step`](guide/export.md#after-the-hand-over). From then on the CAD file is the source of the shape and agent3d only checks it.

How to lay out a model, edit it and brief a sub-agent: [editing](guide/editing.md). A large model: split it into a [package by node](guide/editing.md#layout); an edit then reads one module, not the whole.

The agent leads: it checks by itself, asks only what the person decides and offers the next step in time. What to offer when: [Take the initiative](guide/initiative.md).

Do not change the outer look silently to make the layout work: that is the owner's decision. Skip the steps you do not need: a stand needs no calculation of falling.

## Install

Only Linux on x86-64 is supported (ordinary computers and servers), not ARM such as a Raspberry Pi. You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. The repository is private while in development: ask its owner for access.

1. No `pyproject.toml` in the project: run `uv init --bare` in its root.
2. Add the tool. The CAD kernel, the solver and the renderer come with it; there are no extras.

   ```sh
   uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"
   ```

3. Add `.cache/` to the project's `.gitignore`.
4. Create `model3d.py` like the one below, run `uv run agent3d list` and ask a question (`uv run agent3d overlaps`); when the changes are done, `uv run agent3d ready`.
5. Run `uv run agent3d rules --write`: it puts [the rules for agents](#the-block-for-a-projects-agentsmd) into the project's `AGENTS.md`.

To update: `uv lock --upgrade-package agent3d && uv sync`, then read [Updates](guide/updates.md) (a new project does not). A local copy instead of GitHub: `uv add --dev --editable /path/to/agent3d`.

## A minimal model3d.py

The product exists as one STEP file per body, all in the coordinates of the assembly, in `bodies/`. One STEP file of the whole assembly: take its solids by the names they have there, `named = {solid.label: solid for solid in import_step(path).leaves}`, and `cad.solid("lid", named["Lid"], body)`; copies share a name: tell them apart by place. For a new design make the solids by build123d functions through [`build()`](guide/parts.md) instead. Declare: **bodies** (what each is made of; `measured=False` if not from a sample), **screws** (`Screw` records, `at` and `axis` from the holes of the CAD), **states** (each body installed or absent), **ways** (a request per part that goes in or out), and what holds what without screws (`Pair`).

```python
"""Assembly checks of this project: uv run agent3d ready"""
from pathlib import Path

from build123d import import_step

from agent3d import Body, Operation, Pair, Scene, Screw, State, Step, cad

MODEL = "sensor-box"
PRINTED = Body(material="petg", made="printed", hole=False)
BODIES = {"tray": PRINTED, "lid": PRINTED,
          "board": Body(material="pcb_fr4", made="bought", measured=False)}


def load():
    folder = Path(__file__).parent / "bodies"
    parts = tuple(cad.solid(name, import_step(folder / f"{name}.step"), body)
                  for name, body in BODIES.items())
    screws = tuple(Screw(name, thread_mm=3, length_mm=10, head_mm=(5.5, 3), at=at, axis="-Z",
                         through={"lid": 2}, into="tray", tool_mm=(6, 80), state="closed")
                   for name, at in (("lid_1", (8, 8, 22)), ("lid_2", (52, 32, 22))))
    scene = Scene(MODEL, parts, screws=screws,
                  pairs=(Pair("board", "tray", "held", "double-sided tape"),))
    # A state speaks of every body; a screw is in place where it says nothing.
    out = {"lid_1": "unscrewed", "lid_2": "unscrewed"}
    everything = ("tray", "board", "lid")
    states = {"closed": State("closed", everything),
              "unscrewed": State("unscrewed", everything, absent=out),
              "open": State("open", ("tray", "board"), absent={**out, "lid": "taken off"})}
    up = Step("+Z", 30)
    requests = {
        "lid off": dict(state="unscrewed", group=("lid",), limit_mm3=0,
                        paths=[Operation("up", (up,))]),
        # One free path is enough; a way of several moves is one Operation.
        "board out": dict(state="open", group=("board",), limit_mm3=0,
                          paths=[Operation("up", (up,)),
                                 Operation("aside, then up", (Step("+X", 2), up))]),
    }
    return scene, states, requests
```

```sh
uv run agent3d list                      # what is declared
uv run agent3d quick                     # after each edit: what changed, seconds
uv run agent3d ready                     # once all the edits are done: everything, minutes
```

## Commands

| Command | The question it answers | Page |
|---|---|---|
| `agent3d list` | What does the project hold? | [model3d](guide/model3d.md) |
| `agent3d board` | What is on a KiCad board? | [kicad](guide/kicad.md) |
| `agent3d picture` | What does the model look like, cut, or where is the problem? | [picture](guide/picture.md) |
| `agent3d view` | A page where a person turns, cuts and takes the model apart, with stress maps and findings | [picture](guide/picture.md#view-in-3d) |
| `agent3d init` | A `model3d.py` for a folder of STEP files | `agent3d init --help` |
| `agent3d quick` | What did the last edits break? The quick questions on the bodies that changed since the last `ready`, and what is left for it | [cli](guide/cli.md#cost-of-a-command) |
| `agent3d ps` | Which heavy runs hold this machine, from which folder | [cli](guide/cli.md#cost-of-a-command) |
| `agent3d overlaps`, `sweep`, `near`, `section`, `holes`, `screws`, `thin`, `fit` | A short question about the bodies where they stand or move, seconds | `agent3d COMMAND --help` |
| `agent3d origin` (BODY X Y Z) | Which line of the code made the face at the point of a finding? | [editing](guide/editing.md#the-edit-cycle) |
| `agent3d ready` | Is it fit to print? Only the findings, and what was not checked: ways, whether it comes apart and is held, screws, walls, printing, plugins | [ready](guide/ready.md), [screws, turns, pairs](guide/declare.md) |
| `agent3d run` | Plugins: the tool's (`stress`, `fem`, `skin_heat`, `snapfit`, tested) and the project's (`plugins/NAME.py`: `check(model, *args)`, or `KIND` and `check_pair` for the pairs you declare with `params`) | `agent3d run --help` |
| `agent3d sight` | Is a field of view free, and where does its spot lie on the floor? | [sight](guide/sight.md) |
| `agent3d drop` | Is there enough soft travel before anything hard, whichever way it falls? | [drop](guide/drop.md) |
| `agent3d stack` | Do the deviations of a named loop of parts add up to a jam or a rattle? | [stack](guide/stack.md) |
| `agent3d disassemble` | In what order does it come apart? | [disassemble](guide/disassemble.md) |
| `agent3d rest` | How does it lie on a floor after a fall? | [rest](guide/rest.md) |
| `agent3d strength` | Do the parts hold the load? | [strength](guide/strength.md) |
| `agent3d heat` | How warm is it inside, and does a hot part hold? | [heat](guide/heat.md) |
| `agent3d route` | Where could a wire run, and what holes would it need? | [route](guide/route.md) |
| `agent3d challenge` | Do `clear` and `at_risk` survive a second calculation? | [challenge](guide/challenge.md) |
| `agent3d drawings` | What should a printed part measure? | [drawings](guide/drawings.md) |
| `agent3d export mujoco` | The model for the MuJoCo simulator: bodies, masses, shapes, hinges | [export](guide/export.md) |
| `agent3d printing` | Which side down, and what will not print? | [printing](guide/printing.md) |
| `agent3d export step` | The exact solids, to finish by hand in another CAD | [export](guide/export.md#export-step) |
| `agent3d export 3mf` | The file for PrusaSlicer and Bambu Studio | [printing](guide/printing.md#export-3mf) |
| `agent3d slice` | Files ready for the printer, sliced by PrusaSlicer or Bambu Studio, from a console | [printing](guide/printing.md#slice-from-a-console) |
| `agent3d parts` | What to print and what to buy? | [printing](guide/printing.md#parts) |

`agent3d` alone prints where to start, `agent3d COMMAND --help` gives examples. The options shared by the commands: [command line](guide/cli.md). The file the commands read: [model3d.py](guide/model3d.md), [parts and the cache](guide/parts.md), [wires](guide/wires.md), [a KiCad board](guide/kicad.md).

## Reading an answer

| `result` | Meaning | What to do |
|---|---|---|
| `blocked` | a confirmed overlap: bodies and volume in `requests` of `ready --json`, the pose where it is found | change the design or the order of assembly |
| `unknown` | it cannot be decided: `reason`, or a part that does not leave straight (`ready` does not search a way of two moves: `agent3d disassemble`) | give what is missing or check another way; this is not "free" |
| `at_risk` | no overlap, but the gap is below the required clearance: `gap_mm` and `required_mm` | widen the gap, measure the part, or accept it on purpose and write that down |
| `clear` | on this path no gap is below the required clearance | nothing |

`strength` has its own [verdicts](guide/strength.md#verdicts).

| Exit code | Meaning |
|---|---|
| 0 | answered; this does not mean "everything is free", read `result` |
| 1 | no such model, request, state, body or variant |
| 2 | an error in the command or in `model3d.py`, or a library did not load (usually an unsupported platform); the reason is in `reason`. `strength` over [all models](guide/model3d.md#several-models): at least one is in `failed` |
| 3 | `ready`: something found; [challenge](guide/challenge.md): `verdict` is `not_confirmed` or `nothing_challenged` |
| 2, `status: stuck` | one item (a pair, a path, a part) did not finish in 10 minutes: its worker was killed, `reason` names it; the rest is answered and kept, so a new run computes only it. Most often a face thinner than 0.05 mm left where a cut met an old edge. A process silent for 30 minutes ends with where it stood (exit 1). No run of agent3d waits without an end |
| 130, 143, 129 | stopped by Ctrl-C, SIGTERM or SIGHUP: `reason` says what it was doing; what was done is kept. A run killed without a word (out of memory, SIGKILL) is named by the next heavy run on its stderr, with its last step |

**The answer is wrong, a rule is in the way or a run is too slow:** do not work around it in `model3d.py`; collect the data and report it, an issue or a pull request, as [feedback](guide/feedback.md) says.

## The block for a project's AGENTS.md

The rules that every agent working on the model follows are one text, [rules.md](rules.md), shipped with the tool. `uv run agent3d rules --write` puts them into the project's `AGENTS.md` (the nearest `AGENTS.md`, else `CLAUDE.md`, up to the root of the repository), between markers that name the version, in place of an older block; the rest of the file stays. `quick` and `ready` end with a line when the block is missing or older than the tool. Do not copy the rules by hand or edit them inside the markers: the next `--write` replaces them. The project's own rules go outside the block.
