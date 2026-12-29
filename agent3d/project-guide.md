# agent3d in a 3D project

For the developer of a product and their agent: an enclosure, a robot, any assembly of parts. One file, `model3d.py`, lies next to the model and describes its bodies, states and operations. One command, `agent3d`, answers questions about it: JSON for programs, the same as text for people.

agent3d answers only about what `model3d.py` declares, and every answer says what it does not prove. A picture checks nothing, paths are declared moves of rigid bodies, clearances are typical values and not your printer's, strength is a linear elastic calculation. The limits are on each command's page.

## How it works

```mermaid
flowchart TD
    M["model3d.py of the project<br/>bodies, states, requests, cases of loading<br/>solids by build123d"] --> R["reading the project<br/>parts made by build() cached in .cache/"]
    R --> L["Look: list, picture (PyVista),<br/>view (three-cad-viewer)"]
    R --> C["Check: check, sight, stack, disassemble, rest, drop<br/>(build123d solids, Manifold)"]
    R --> S["Calculate: strength (NGSolve),<br/>heat (ht, fluids),<br/>route (dijkstra3d)"]
    R --> P["Before printing:<br/>challenge, drawings, printing,<br/>parts, export 3mf<br/>(build123d, Manifold, lib3mf)"]
    L --> A["answer: JSON or text,<br/>PNG, HTML, SVG, report files"]
    C --> A
    S --> A
    P --> A
    A --> O["the owner decides<br/>what to change"]
    O -->|edit the model| M
```

## Where to begin

Write down in two or three lines what the thing is, how big it is and what must be inside. Turn what you do not know into a question. Then there are two entries, and the owner chooses:

- **From the look.** Draw the shell: shape, proportions, colour. Then place the bought parts inside.
- **From the inside.** Place the bought parts as boxes of their sizes (a [KiCad board](guide/kicad.md) comes whole), then draw the shape around them.

Both lead here:

1. **Show.** [`agent3d picture` or `agent3d view`](guide/picture.md): the owner looks at the shape while changing it still costs nothing. Stage [`look`](guide/check.md#stages): `check --stage look`, and [`agent3d rest`](guide/rest.md) for mass and balance.
2. **Lay out.** Shell and contents together, stage `layout`: [`agent3d check --stage layout`](guide/check.md) (does everything fit and go together). Lay the [wires](guide/wires.md) too ([`agent3d route`](guide/route.md) proposes a way), or nobody has left room for them.
3. **It does not fit: find a compromise.** Show the owner a picture of the place that is in the way (`agent3d picture --problem REQUEST`) and two or three ways out, each with its price: move parts, take another one, enlarge the enclosure by so many millimetres, change the shape here. The owner chooses. Then step 1 again.
4. **Detail.** Real walls, fixings, screws; from here on `check` without `--stage` after every edit: it also asks [whether it comes apart](guide/check.md#does-it-come-apart) and [whether every part is held](guide/check.md#is-every-part-held) ([`agent3d disassemble`](guide/disassemble.md) for another state). Loaded: [`agent3d strength`](guide/strength.md). A camera or sensors: [`agent3d sight`](guide/sight.md). Parts that stand one on another: [`agent3d stack`](guide/stack.md). Warm electronics: [`agent3d heat`](guide/heat.md). Can fall: [`agent3d rest`](guide/rest.md) and [`agent3d drop`](guide/drop.md).
5. **Before printing**: the rule is in [the block](#the-block-for-a-projects-agentsmd); run the full `check`, and read [what has not been checked](guide/check.md#what-has-not-been-checked) at its end; [`agent3d challenge`](guide/challenge.md); measure the parts in [`measure_first`](guide/check.md#what-to-measure-first), find drawings for those in [`no_source`](guide/check.md#sizes-without-a-source), and let another agent compare the bought parts of the model with their drawings: the checks cannot; [`agent3d printing`](guide/printing.md) (which side down, what will not print), then `agent3d export 3mf` for the slicer and `agent3d parts` for what to buy; [`agent3d drawings`](guide/drawings.md) gives sheets to compare the print with.
6. **Hand over**, if an engineer finishes the model in a CAD: [`agent3d export step`](guide/export.md#after-the-hand-over). From then on the CAD file is the source of the shape and agent3d only checks it.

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
4. Create `model3d.py` like the one below and run `uv run agent3d check`.
5. Copy [the block](#the-block-for-a-projects-agentsmd) into the project's `AGENTS.md`.

To update: `uv lock --upgrade-package agent3d && uv sync`, then read [Updates](guide/updates.md) (a new project does not). A local copy instead of GitHub: `uv add --dev --editable /path/to/agent3d`.

## A minimal model3d.py

The product exists as one STEP file per body, all in the coordinates of the assembly, in `bodies/`. One STEP file of the whole assembly: take its solids by the names they have there, `named = {solid.label: solid for solid in import_step(path).leaves}`, and `cad.solid("lid", named["Lid"], body)`; copies share a name: tell them apart by place. For a new design make the solids by build123d functions through [`build()`](guide/parts.md) instead. Declare: **bodies** (what each is made of; `measured=False` if not from a sample), **screws** (`Screw` records, `at` and `axis` from the holes of the CAD), **states** (each body installed or absent), **ways** (a request per part that goes in or out), and what holds what without screws (`Pair`).

```python
"""Assembly checks of this project: uv run agent3d check"""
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
uv run agent3d check                     # all checks
uv run agent3d check --request "lid off" --json  # one request, the whole evidence (the text is short)
```

## Commands

| Command | The question it answers | Page |
|---|---|---|
| `agent3d list` | What does the project hold? | [model3d](guide/model3d.md) |
| `agent3d board` | What is on a KiCad board? | [kicad](guide/kicad.md) |
| `agent3d picture` | What does the model look like, cut, or where is the problem? | [picture](guide/picture.md) |
| `agent3d view` | A page where a person turns, cuts and takes the model apart, with stress maps and findings | [picture](guide/picture.md#view-in-3d) |
| `agent3d check` | Can it be assembled and serviced? | [check](guide/check.md), [screws, turns, pairs](guide/declare.md) |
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
| `blocked` | a confirmed overlap: bodies and volume in `problems`, the pose in `witnesses` | change the design or the order of assembly |
| `unknown` | it cannot be decided: `reason`, or a part that does not leave straight (`check` does not search a way of two moves: `agent3d disassemble`) | give what is missing or check another way; this is not "free" |
| `at_risk` | no overlap, but the gap is below the required clearance: `gap_mm` and `required_mm` | widen the gap, measure the part, or accept it on purpose and write that down |
| `clear` | on this path no gap is below the required clearance | nothing |

`strength` has its own [verdicts](guide/strength.md#verdicts).

| Exit code | Meaning |
|---|---|
| 0 | answered; this does not mean "everything is free", read `result` |
| 1 | no such model, request, state, body or variant |
| 2 | an error in the command or in `model3d.py`, or a library did not load (usually an unsupported platform); the reason is in `reason`. Over [all models](guide/model3d.md#several-models): at least one is in `failed` |
| 3 | [challenge](guide/challenge.md): `verdict` is `not_confirmed` or `nothing_challenged` |

**The answer is wrong or a rule is in the way:** do not work around it in `model3d.py`. Open an issue in [the tool's repository](https://github.com/aadegtyarev/agent3d/issues) with the model or `model3d.py`, the tool's version (its line in `uv.lock`), the command, the answer and what you expected.

## The block for a project's AGENTS.md

```markdown
## Assembly checks
- All 3D is checked with agent3d; rules and limits are in its guide, whose path `uv run agent3d check --help` prints. Read it, and the page of a command, before the first edit of `model3d.py`.
- Add every new body, state or service operation to `model3d.py` at once: a stable ID, material, `measured`, the real section. A screw is a `Screw` record, not a body and joints by hand.
- The solids are made through `build({name: function})`: unchanged parts are then not drawn again by every command. `is built every time` on stderr says what stops it.
- Names of module-level functions and constants are unique across the project: `LID_WALL`, not `WALL` in every file.
- After an edit of the model: `uv run agent3d check --since checks.json`; before publishing and printing: `uv run agent3d check --report checks.json`.
- Before printing: `check`, `printing` (and `challenge` + a second agent, as now); nothing `blocked`; every `unknown` part has a way out declared in `model3d.py` and confirmed by `check` (find it with `disassemble`); none is a fault of the design, not to be printed.
- `uv run agent3d challenge`: code 3 (`verdict` `not_confirmed` or `nothing_challenged`) is not a pass; `without_faults` and `not_challenged` are what stayed unchallenged. A second agent that knows what the product is for and does not see the tool's answers reviews the model.
- With `MODELS` in `model3d.py`, `check` and `strength` without `--model` take all models, and `--report` and `--since` are folders, not files: write `reports/checks` instead of `checks.json`, `reports/strength` instead of `strength.json`. `failed` and everything in `problems` is not a pass. The other commands except `list` need `--model NAME`.
- `uv run agent3d printing`: show its `problems` and sides to the owner, write the chosen side as `print_down`.
- If the project declares loads: after an edit `uv run agent3d strength --since strength.json`; before publishing and printing `uv run agent3d strength --report strength.json`.
- Take names of models, states, bodies and requests from `uv run agent3d list`, and a command's options from its `--help`.
- Offer the next step yourself, in plain words, and say exactly what is needed from the person: `guide/initiative.md`.
- Do not write your own scripts for these tasks (assembly, disassembly, strength, resting positions, dimensioned sheets, pictures and viewing, the model for a simulator). If something is missing, open an issue in [the tool's repository](https://github.com/aadegtyarev/agent3d/issues).
- To show the model: `uv run agent3d picture --out view.png` (a section with `--cut`, a finding with `--problem REQUEST`), for a person `uv run agent3d view --out model.html`. Judge overlaps and gaps by `check`, not by a picture.
- After updating the tool, read "Updates" in its guide, do in `model3d.py` what it asks, and do a full run.
- `blocked`, `unknown` and `exceeded` are not a pass; write down each accepted `at_risk` with its reason.
```
