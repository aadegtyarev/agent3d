---
name: agent3d
description: Checks a product from its 3D model before it is made, by commands that measure the solids. Use when designing or changing an enclosure, a robot or any assembly of parts modelled in build123d or loaded from STEP, with a KiCad board (.kicad_pcb file) inside or alone, and whenever the question is whether parts fit and go together, collide, can be taken apart or reached with a screwdriver, whether wires have room or where to run them, tolerances add up, a sensor or camera sees past the housing, a part holds its load, electronics overheat, the thing tips over or survives a fall, or a part will print; also for pictures, dimensioned drawings, a 3MF for the slicer, a parts list or a MuJoCo model of it.
---

# agent3d

Keep the product in `model3d.py`: pictures, the turnable page, drawings and the files for the printer come from it. Where a command below answers your question, use it: it measures the solids and says what it does not prove. Where none does, or your own short script is quicker, write the script.

## Start

1. Look for `model3d.py` in the project. If it is there, follow the project's `AGENTS.md`, then `uv run agent3d list`: models, states, bodies, requests. What a command says on stderr about the project itself (parts drawn anew by every command, what stops the cache) is worth doing: offer it.
   After an update of agent3d (`uv lock --upgrade-package agent3d && uv sync`) read `guide/updates.md` from the version you had, change `model3d.py` accordingly and renew the project's block in `AGENTS.md`.
2. If agent3d is not installed (Linux x86-64, [uv](https://docs.astral.sh/uv/), Python 3.12+): `uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"`, after `uv init --bare` where there is no `pyproject.toml`. It adds a dependency to the project: tell the person.
3. **Read `project-guide.md` before the first edit of `model3d.py`** (`uv run agent3d check --help` prints its path): a runnable `model3d.py` with STEP bodies, screws, states and ways, and a block for the project's `AGENTS.md`. It and this page are enough for a first `check` of an existing product. The pages in `guide/` are long: open one only when you need that command or rule (`guide/declare.md`: turns, pairs, meant overlaps). A new project never reads `guide/updates.md`. The guide belongs to the installed version, so trust it over this page and your memory.

**Who owns the shape?** If `model3d.py` reads a STEP file, an engineer works on the model in a CAD: run the checks and report what they find, do not redraw or repair the shape in code (`guide/export.md`, "After the hand-over").

**Lead, do not wait for commands.** The person need not know what the tool can do. Run by yourself what costs nothing; ask about what is theirs to decide (look, price, size, accepted risk), one question at a time with your recommendation; say exactly what only they can do ("measure the battery's thickness"); offer the next useful step when its moment comes, by what it gives. When to offer what: `guide/initiative.md`, read it at the start.

## Which command answers

| Question | Command |
|---|---|
| Does everything fit, go together, come out; can the screws be reached; have the wires room | `check` |
| Does it come apart at all | `check` |
| No `model3d.py` yet, only STEP files | `init` |
| Which bodies overlap where they stand, what frees them | `overlaps` |
| What a body meets when pulled out or pushed in along a way | `sweep` |
| What lies closer than a few mm | `near` |
| The loops of a cut by a plane, with sizes and diameters (a bore against a shaft) | `section` |
| Where the holes of a body are, their diameter and depth | `holes` |
| Does each declared screw reach its hole, how deep is the thread | `screws` |
| Where a body is too thin, a wall round a hole | `thin` |
| Does a plug or a card pass through an opening from a point | `fit` |
| Is every part held, or was a fastening forgotten (`not_held`) | `check` |
| In what order does it come apart | `disassemble`, the page of `view` |
| Assembly instructions in pictures, to print | `check`, then `picture --assembly` |
| Do deviations of the parts add up to a jam or a rattle | `stack` |
| What does a camera or sensor see, will it notice a table edge | `sight` |
| How does it lie on the floor, does it stand up again, mass and centre of mass | `rest` |
| Does a part hold its load | `strength` |
| When it falls, does something hard hit the floor, how many g | `drop` |
| How warm does it get, vents or a fan | `heat` |
| Can it be printed, which side down | `printing` |
| Slice for the printer: prints from a console, no window | `slice` (PrusaSlicer, Bambu Studio) |
| Files and lists: slicer, another CAD, simulator, what to buy | `export 3mf`, `export step`, `export mujoco`, `parts` |
| Look at it: PNG, a turnable HTML page, a dimensioned drawing | `picture`, `view`, `drawings` |
| What is on a KiCad board, which models it lacks, what can heat on it | `board --pcb FILE` |
| Does a KiCad board fit the housing, meet its cut-outs and posts, how warm does it get | `kicad.read_board` in `model3d.py`, then `check`, `heat` |
| Where could a wire run, and what holes would it need (a proposal, not a check) | `route` |
| Is a `clear` really clear | `challenge` |

While the design is young, `check --stage look` or `layout` checks less and says what it left out; before printing follow the rule in the block for a project's AGENTS.md (project-guide). The last key of `check`, `checks`, names what has not been run for the model as it is.

`uv run agent3d COMMAND --help` lists the options. Every command answers in text; `--json` gives JSON.

## A board from KiCad

`guide/kicad.md` has the fields, formulas and limits: read it first. In this order:

1. List the board: `uv run agent3d board --pcb FILE.kicad_pcb` (`--models FOLDER` for its 3D models, `--json` for places and nets). Refused as older: ask the person to open and save it in a current KiCad.
2. `no model`: look for the folder of models in the project; add `--library` to download KiCad's standard ones; for the rest ask the person for the height or to measure it. Never guess one.
3. In `model3d.py`: `from agent3d import kicad`, `main = kicad.read_board("main", "FILE.kicad_pcb", models=["FOLDER"], heights={…}, own=(…))` (`library=True` for KiCad's); put `main.instances`, `main.ids`, `main.pairs`, `main.mated` where the guide shows. Fill `heights` (`"REF": mm`) and `own` (references of the parts that meet the housing and are not large) from the list of step 1; a name the board does not have is refused.
4. Heat: from the list pick what can heat, read its datasheets, ask the person for the currents and the mode of work, one question at a time with your guess, compute `power_w` by the formulas and write it in `bodies={"REF": {"power_w": …, "max_c": …}}` with the source and the assumption in a comment. Unknown stays unknown, not zero.
5. `uv run agent3d check`, then `uv run agent3d heat` (it needs an `Enclosure`). Tell the person what was not clear, what has no model or no power, and which currents you assumed.

## Reading the answer

- `check` prints one line per fault, the worst first. **`declared_overlaps` is a question, not a pass:** a pair you called `snaps` or `mated` overlaps that deep; confirm it with the person or measure.
- A part that does not leave straight is `unknown` in `check`; run `uv run agent3d disassemble --state NAME`, which also tries a short shift, and declare the way it finds as a request.
- Only `clear`, `within_limit` and the like are a pass. `at_risk`, `unknown`, `blocked`, `exceeded` are not: fix the model, or write down why the owner accepts it. Never change the model only to silence a finding.
- What no command checks is not a pass. A requirement of the task that nothing measures (the sensor must not be warmed: a heat source a few mm from it) you judge yourself from the geometry and report; do not leave it under "could not check".
- It answers about what `model3d.py` declares. A body, a state or a move nobody declared is not checked, and the answer does not know it is missing.
- Pass on `limitation` and assumed values when you report a result: the person decides on them.
- A picture proves nothing about gaps and overlaps; `check` does.
- Something is missing, wrong or crashes: do not work around it with your own script silently. Tell the person and offer to report it at https://github.com/aadegtyarev/agent3d/issues with the command, the input, the answer and what you expected.
