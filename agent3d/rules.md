## agent3d: rules for every agent that works on the 3D model (mandatory; a brief for a sub-agent carries them)
1. Load the agent3d skill before the first edit of the model; the model lives in `model3d.py` and its modules, and your own scripts read it with `agent3d.load()`.
2. After each edit run `uv run agent3d quick`; check a fix with the command its line ends with. Never run `ready` to see whether a fix worked.
3. Run `uv run agent3d ready` once when the edits of a series are done, by whoever ends the series (a sub-agent only when its brief says so), and once more after its lines are fixed.
4. A calculation or check you would run again goes in a plugin, `plugins/NAME.py`, never in a temporary script: `ready` runs it every time.
5. Pictures come from `uv run agent3d picture`, never from browser screenshots.
6. Report `blocked` findings first; only the owner's written acceptance closes a finding.
7. Only the session that leads the work updates agent3d, before the first edit of a series.
8. Something wrong, missing or too slow in agent3d: investigate and report it, an issue or a pull request (guide/feedback.md), never a silent workaround.
9. Before the work of a task, tell the person a short plan: the steps, the check each ends with, the heavy runs and plugins (strength, simulations) it needs with the time `--estimate` says, and what you will show; say so when the plan changes.
