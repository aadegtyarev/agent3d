# How to develop and edit a model

[Guide](../project-guide.md)

## Layout

A model file of more than about 500 lines costs every edit: the agent reads it whole to change one place. Split it by node:

- `layout.py`: the shared sizes and the places where the nodes meet;
- one module per node (shell, face, wheel, air, electronics, wires, screws), each importing only `layout.py` and what it builds on;
- `assembly.py`: joins the nodes into bodies; `model3d.py` only imports and declares.

An edit then reads `layout.py` and one module. On a 140-body robot, 2734 lines became 13 modules of 50 to 540 lines, about 450 lines read per edit. A sub-agent gets one node and its module, so its brief is short and two sub-agents do not edit one file. Move the code first, unchanged, in a commit of its own, so that no edit hides in the move.

Keep each node through `build()` as a piece of its own, and a piece that does not depend on the rest (screws, wires, a bought part) inside its node: [the cache of parts](parts.md#the-cache-of-parts). Not the whole model as one piece: an edit anywhere in it then builds every body again (40 s after each edit on a 195-body robot); agent3d says so on stderr when a large piece takes long.

## Text in code

A part's docstring says what it is, the decision ID and the numbers that size it, in a few lines. The long reasoning, the rejected options and the calculations go in the project's docs, linked by the ID. `Pair(why=…)` is one short line.

## The edit cycle

`quick` after each edit, `ready` once at the end: [cli](cli.md#cost-of-a-command), [ready](ready.md). The outputs (`picture`, `view`, `drawings`, `export`, `slice`) come at the end or when the owner asks, not per edit. A picture comes from `agent3d picture`, never from a browser screenshot of `view`. Where a body is built: `agent3d list --body NAME`, not reading.

**Which line made this face.** A finding that gives a point ends with `→ agent3d origin BODY X Y Z` (the `printing` rows with `at`, `thin`). `origin` builds again the part that holds the body, with the operations of build123d that make shapes noted (`+ - &`, fuse, cut, intersect, `moved`, `located`, the primitives, `extrude`, `fillet`, `chamfer`, `revolve`, `sweep`, `loft`, `offset`), and names, last one first, the operations whose surface holds the point (within 0.05 mm) and the file, line and function of the project that called each: `← kroha5/body.py:212 rib_front5() (cut: the face of the tool)`, then the primitive the tool came from. A line with no tool or added body is the operation that made the face itself (a fillet, a chamfer) or the primitive. `--json` gives the same chain (`file`, `line`, `function`, `op`, `via` the callers, `distance_mm`). It says `unknown` and why when it cannot answer: the point is off the body (it says how far), the body comes from STEP or a mesh, the part is not built by a function, or the shape is made inside a `BuildPart` builder or by a call it does not follow. A normal run pays nothing and the cache of parts stays as it is; `origin` builds the one part again, in one process, about as long as a cold build of that part.

## Fixture models

A fixture model (a robot on its station) holds only the bodies that touch the product and the requests of the interface; the product comes in whole with `apart_in="MODEL"`, and bodies printed elsewhere are not judged again ([ready](ready.md#does-it-come-apart)).

## Delegating to a sub-agent

A brief of about 8 lines:

1. the goal, and "load the agent3d skill; its rules are mandatory" (the rules: `agent3d rules`);
2. the owner's decision, quoted;
3. the modules and functions to touch (from `list`);
4. the guide page of each command it needs;
5. the quick checks to run after each edit;
6. who runs `ready`, once at the end ([ready](ready.md)): not the sub-agent unless the brief says so;
7. the report: length and what it holds (what changed, what the checks said, what is open).

Not in a brief: "read the whole spec or history". One module per agent, or a worktree each. A restarted agent reads everything again: keep one agent for a series.
