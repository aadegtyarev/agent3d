---
name: agent3d
description: Checks a product from its 3D model before it is made, by commands that measure the solids. Use when designing or changing an enclosure, a robot or any assembly of parts modelled in build123d or loaded from STEP, with a KiCad board (.kicad_pcb file) inside or alone, and whenever the question is whether parts fit and go together, collide, can be taken apart or reached with a screwdriver, whether wires have room or where to run them, tolerances add up, a sensor or camera sees past the housing, a part holds its load, electronics overheat, the thing tips over or survives a fall, or a part will print; also for pictures, dimensioned drawings, a 3MF for the slicer, a parts list or a MuJoCo model of it.
---

# agent3d

agent3d is a command-line tool that measures the solids of a product described in `model3d.py`. It answers short questions in seconds (do these parts overlap, does the screw reach its hole, is this wall thin) and runs one gate before printing. Ask it instead of writing a script for every question: it is quicker, and it says what it does not prove.

- The model lives in `model3d.py`; `uv run agent3d init` writes it from STEP files. Not installed: `uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"`. The owner of a STEP file works in a CAD: do not redraw its shape in code.
- The session that leads the work updates agent3d before its first edit, not a sub-agent and not in the middle of a series (finish a series begun earlier first): `uv lock --upgrade-package agent3d && uv sync`, `uv lock` names the old and the new version of agent3d: read the sections of `guide/updates.md` (beside the guide that `--help` names) above the old one. The answers and what `--since` keeps change with the tool.
- After each edit ask the question of what changed (`overlaps`, `screws`, `thin`, `fit`, `sweep`, `holes`, `near`, `section`: seconds). `uv run agent3d --help` lists the commands, `COMMAND --help` explains one. What is not found is not a pass.
- Your own scripts use `agent3d.load()`.
- Strength or heat of one part: `uv run agent3d run` lists the tool's tested plugins (stress, fem, skin_heat), with nothing to declare; `run NAME --help` says what it proves. Your own plugins go in `plugins/NAME.py`.
- `uv run agent3d ready` (minutes) is the gate before printing: run it once when all the changes are done (whoever ends the series; a sub-agent only when its brief says so), once more after its lines are fixed, then hand the work to the owner with what it still finds as a list. Do not run it to see whether a fix worked: check each fix with that line's question (seconds). Delegating, put these rules in the brief, never "ready until clean". It checks what `model3d.py` declares: put each thing the brief asks for in it as a request (a part taken out for service, a plug that reaches its socket, the wires), else it is not checked.
- Read the text answer; `--json` is for a script that filters it, or `--report`, not to read whole. Report `blocked` findings of `ready` first, each with what you will do; never call a finding acceptable because it was there before: only the owner's written acceptance closes it.
- Something is missing or wrong: check it on the updated tool, then say so and report it as an issue at https://github.com/aadegtyarev/agent3d/issues; do not work around it silently.
- The rules for writing `model3d.py` are in the file `uv run agent3d --help` names, for the project's `AGENTS.md` too.
