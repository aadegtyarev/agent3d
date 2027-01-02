# agent3d

Checks of a product from its 3D model before it is made, for an agent. A project describes its bodies, states and operations in `model3d.py`, and one command, `agent3d`, answers: can it be assembled and serviced, in what order it comes apart, do the parts hold the load, how it lies after a fall, what a printed part should measure, and what it looks like. Every answer says what it does not prove.

**Status: in development.** What it answers is tested, but a project may have to change a line of `model3d.py` after an update: [what changed](agent3d/guide/updates.md).

![A found problem: the tab of a drawer runs into a stop, the common volume in yellow](docs/picture.png)

*`agent3d picture --problem drawer+X_stop` on `examples/cassette`.*

## Install

Linux on x86-64 only (ARM is not supported), [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. In the root of your project (`uv init --bare` if it has no `pyproject.toml`):

```sh
uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"
```

### The skill for agents

It tells an agent which command of agent3d answers its question; the rules stay in the guide of the installed version. Once per computer:

```sh
# Claude Code
claude plugin marketplace add aadegtyarev/agent3d && claude plugin install agent3d@agent3d
# update (the plugin comes with its marketplace, so /plugin calls it local); a running session: /reload-plugins
claude plugin marketplace update agent3d
# Codex
codex plugin marketplace add aadegtyarev/agent3d && codex plugin add agent3d@agent3d
# Pi
pi install git:github.com/aadegtyarev/agent3d
# Others (Cursor, Gemini CLI, OpenCode, …), into the current project; needs Node.js
npx skills add aadegtyarev/agent3d
```

In Claude Code the plugin also has hooks: when a session or a sub-agent starts in a project with a `model3d.py` (in its folder or up to two folders down), they add one line to its context, "load the agent3d skill; its rules are mandatory"; when the person writes, in a session that has run agent3d, one line on the heavy agent3d run of the machine: how long it has run and at what step, or that it was killed. At the start of a session, if the project's `uv.lock` holds an agent3d older than the plugin, the line says so and how to update. They decide nothing and stay silent elsewhere. In a project, `uv run agent3d rules --write` puts the same rules into `AGENTS.md`, for every agent.

By hand: copy [`skills/agent3d`](skills/agent3d/SKILL.md) to where your agent looks for skills.

## First commands

After writing a [`model3d.py`](agent3d/project-guide.md#a-minimal-model3dpy):

```sh
uv run agent3d list       # what is declared
uv run agent3d picture    # a PNG of the model
uv run agent3d overlaps   # a question, seconds: do bodies overlap
uv run agent3d ready      # once the changes are done: the run before printing
```

**Versions.** `agent3d --version` prints the version and, from git, the commit. A project follows `main` by default, or pins a release with `uv add "agent3d @ git+https://github.com/aadegtyarev/agent3d@v0.2.0"`. The plugin updates with `claude plugin marketplace update agent3d && claude plugin update agent3d@agent3d`.

The [guide](agent3d/project-guide.md) has the rest: where to begin, the file, a page per command, [what changed after an update](agent3d/guide/updates.md).

## What is supported

| | Supported | Not supported |
|---|---|---|
| Computer | Linux on x86-64 | ARM, Windows, macOS |
| Way of making | printing with filament | resin, powder, moulding: such a part is checked for assembly only |
| Slicer | PrusaSlicer and Bambu Studio, by one 3MF file; `agent3d slice` runs either from a console | any other opens the meshes of the 3MF, but walls, infill and layer height are to be set there by hand |
| CAD | build123d, and any CAD through STEP, both ways | changes made in a CAD do not come back into the code |
| Electronics | KiCad 6 and newer, read only: the [board as bodies](agent3d/guide/kicad.md) | older files, other EDA programs |
| Simulator | MuJoCo | others |

We add what we need ourselves. Need another slicer? It is one small module like [`agent3d/printing/bambustudio.py`](agent3d/printing/bambustudio.py) for the settings and [`prusaslice.py`](agent3d/printing/prusaslice.py) for the run, and a pull request is welcome.

## Examples

```sh
git clone https://github.com/aadegtyarev/agent3d && cd agent3d
uv sync
uv run agent3d ready --project examples/cassette                 # boxes only, no CAD
uv run agent3d ready --project examples/rounded                  # build123d solids and the cache of parts
uv run agent3d strength --project examples/beam                  # cases of loading
uv run agent3d heat --project examples/warm-box                  # how warm it gets inside
uv run agent3d board --pcb examples/kicad-board/board.kicad_pcb  # what is on a KiCad board
uv run agent3d ready --project examples/kicad-board              # the board in a tray
uv run agent3d sight --project examples/rounded                  # is a field of view free
uv run agent3d slice --project examples/printer-test           # files for the printer; needs Bambu Studio or PrusaSlicer
uv run agent3d route --project examples/warm-box --end board@80,35,11,+X --end battery@90,35,11,-X --diameter-mm 2  # a way for a wire
uv run agent3d stack --project examples/warm-box                 # do the deviations of the parts add up
uv run agent3d rest --project examples/rounded                   # how it lies on a floor; soft travel in a fall: drop
```

The case `steady` of `examples/beam` answers `exceeded` on purpose: the beam is thin and the load large.

## Development

```sh
uv run python -m unittest discover -s tests -t .
uv run python tools/sdd/check_specs.py
```

Requirements and decisions are in [specs/](specs/README.md) (in Russian), the design in [architecture/overview.md](specs/architecture/overview.md), the state and next steps in [state.md](specs/state.md) and [plan.md](specs/plan.md). The strength calculation is compared with CalculiX (not part of the package): `uv run python -m tools.strength_reference.compare`.

## Licence

Copyright (C) 2026 Degtyarev Alexandr. AGPL-3.0-or-later, text in [LICENSE](LICENSE): a changed version that you pass on or let others use over a network must be open too. **Your models and results are yours**: the licence does not extend to them, see [LICENSE-EXCEPTION.md](LICENSE-EXCEPTION.md). The dependencies are compatible with it: dijkstra3d is GPL-3.0-or-later, NGSolve and Netgen are LGPL-2.1, the OpenCASCADE kernel LGPL-2.1 with an exception, the others permissive. NGSolve has Linux wheels for x86_64 only.
