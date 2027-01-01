# How to develop and edit a model

[Guide](../project-guide.md)

## Layout

A model file of more than about 500 lines costs every edit: the agent reads it whole to change one place. Split it by node:

- `layout.py`: the shared sizes and the places where the nodes meet;
- one module per node (shell, face, wheel, air, electronics, wires, screws), each importing only `layout.py` and what it builds on;
- `assembly.py`: joins the nodes into bodies; `model3d.py` only imports and declares.

An edit then reads `layout.py` and one module. On a 140-body robot, 2734 lines became 13 modules of 50 to 540 lines, about 450 lines read per edit. A sub-agent gets one node and its module, so its brief is short and two sub-agents do not edit one file. Move the code first, unchanged, in a commit of its own, so that no edit hides in the move.

**Keep a piece that does not depend on the rest** (screws, wires, treads, a bought part) through `build()` inside the node: `build({"screws": screws})["screws"]`. An edit of another node then does not draw it again. `build()` called from a module of a sub-folder keeps its pieces in the `.cache/` beside the nearest `model3d.py` above it (not beyond the folder with `.git` or `pyproject.toml`). On that robot a whole draw took 35 s: 22 s in the functions of the nodes, 13 s in the boolean operations that join them. A kept piece saves its share of the 22 s on every edit elsewhere; the joining is drawn on every edit.

## Text in code

A part's docstring says what it is, the decision ID and the numbers that size it, in a few lines. The long reasoning, the rejected options and the calculations go in the project's docs, linked by the ID. `Pair(why=…)` is one short line.

## The edit cycle

After each edit `agent3d quick`, a narrower question to check a fix, then `agent3d ready` once when all the edits are done ([cli](cli.md), [ready](ready.md)). The outputs (`picture`, `view`, `drawings`, `export`, `slice`) come at the end or when the owner asks, not per edit. A picture comes from `agent3d picture`, never from a browser screenshot of `view`. `agent3d list` says which file, function and line built each body (`built_in`): find the code of a body there, not by reading.

## Fixture models

A fixture model (a robot on its station) holds only the bodies that touch the product and the requests of the interface; the product comes in whole with `apart_in="MODEL"`, and bodies printed elsewhere are not judged again ([ready](ready.md#does-it-come-apart)).

## Delegating to a sub-agent

A brief of about 8 lines:

1. the goal;
2. the owner's decision, quoted;
3. the modules and functions to touch (from `list`);
4. the guide page of each command it needs;
5. the quick checks to run after each edit;
6. `ready` runs once at the end, by the named session, not by the sub-agent unless the brief says so;
7. the report: length and what it holds (what changed, what the checks said, what is open).

Not in a brief: "read the whole spec or history". One module per agent, or a worktree each. A restarted agent reads everything again: keep one agent for a series.
