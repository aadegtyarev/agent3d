---
name: agent3d
description: Checks and builds a 3D model of a product with agent3d, by commands that measure the solids. Use for any work that makes, changes, checks, renders or prints a 3D model of a product, such as build123d, STEP, STL, KiCad board, an enclosure, a robot, a bracket, a case, a part designed for 3D printing, an assembly of parts. Answers whether parts fit and go together, collide, can be taken apart or reached with a screwdriver, whether wires have room, tolerances add up, a sensor or camera sees past the housing, a part holds its load, electronics overheat, the thing tips over or survives a fall, or a part will print; also gives pictures, dimensioned drawings, a 3MF for the slicer, a parts list or a MuJoCo model.
---

agent3d is a command-line tool that measures the solids of a product described in `model3d.py`: short questions in seconds (do these parts overlap, does the screw reach its hole, is this wall thin) and one gate before printing. Ask it instead of writing a script for every question: it is quicker, and it says what it does not prove.

## Rules (mandatory; they stand in the project's agent file: run `uv run agent3d rules --write` when it lacks them or `quick` says they are older; copy them into every brief for a sub-agent)
1. Load the agent3d skill before the first edit of the model; the model lives in `model3d.py` and its modules, and your own scripts read it with `agent3d.load()`.
2. After each edit run `uv run agent3d quick`; check a fix with the command its line ends with. Never run `ready` to see whether a fix worked.
3. Run `uv run agent3d ready` once when the edits of a series are done, by whoever ends the series (a sub-agent only when its brief says so), and once more after its lines are fixed.
4. A calculation or check you would run again goes in a plugin, `plugins/NAME.py`, never in a temporary script: `ready` runs it every time.
5. Pictures come from `uv run agent3d picture`, never from browser screenshots.
6. Report `blocked` findings first; only the owner's written acceptance closes a finding.
7. Only the session that leads the work updates agent3d, before the first edit of a series.
8. Something wrong, missing or too slow in agent3d: investigate and report it, an issue or a pull request (guide/feedback.md), never a silent workaround.
9. Before the work of a task, tell the person a short plan: the steps, the check each ends with, the heavy runs and plugins (strength, simulations) it needs with the time `--estimate` says, and what you will show; say so when the plan changes.

## Reference
- Not installed: `uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"`; `uv run agent3d init` writes `model3d.py` from STEP files (do not redraw a STEP shape in code). Update: `uv lock --upgrade-package agent3d && uv sync`, then read the sections of `guide/updates.md` above the old version; finish a series begun earlier first.
- `quick` says what it leaves for `ready`; a narrower question (`overlaps`, `screws`, `thin`, `fit`, `sweep`, `holes`, `near`, `section`) checks one fix; `origin BODY X Y Z` names the line that made the face at a finding's point. `uv run agent3d --help` groups the commands by cost, `COMMAND --help` explains one; `agent3d ps` shows the heavy runs of the machine. What is not found is not a pass.
- `ready` checks what `model3d.py` declares: put each thing the brief asks for in it as a request (a part taken out for service, a plug that reaches its socket, the wires), else it is not checked. Read its text answer (`--json` is for scripts); never call a finding acceptable because it was there before.
- Plugins: the form is in the guide `--help` names (section "Assembly checks"); `uv run agent3d run NAME` runs one, and the file carries to another project as it is. The tool's tested ones (`stress`, `fem`, `skin_heat`: strength or heat of one part) need nothing declared: `uv run agent3d run` lists them.
- A new product or a change of layout starts as a sketch in the model (guide/sketch.md), never in a separate drawing script.
- How to lay out and edit a model, and how to brief a sub-agent: guide/editing.md. The rules for writing `model3d.py`: the file `uv run agent3d --help` names.
