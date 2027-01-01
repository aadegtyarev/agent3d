# Reporting a problem or asking for a feature

When agent3d answers wrongly, refuses what should work, lacks a question you need or takes far longer than it should, report it to [the tool's repository](https://github.com/aadegtyarev/agent3d) instead of working around it in silence (rule 8). A report the maintainer reproduces with one command is fixed quickly; a vague one waits.

## When to report

- An answer you believe is wrong, with the reason: a measurement, a drawing, another command that disagrees.
- A failure that ends with `no line of the project led here`: the error came from inside the tool.
- A rule of the tool that stops a correct design.
- A run that is too slow: a quick command over a minute, `ready` after a small edit over 10 minutes, a repeat that is not much faster than the first run.
- A question you answered with your own script, or a plugin you wrote because a command was missing.

## Investigate first

1. Update agent3d (rule 7) and repeat: it may be fixed already ([updates](updates.md)).
2. Search: `gh issue list -R aadegtyarev/agent3d --state all --search "WORDS"`. If it is there, add your data to it as a comment.
3. Shrink it to the smallest `model3d.py` that still shows it, with boxes if the shape does not matter (as in `examples/cassette`).
4. A slow run: find where the time goes.
   - The wall time and peak memory of the run and of a repeat: `/usr/bin/time -v uv run agent3d ...` (Linux).
   - The step: the progress lines on stderr, and `uv run agent3d ps` while it runs.
   - The code: `kill -USR1 PID` makes a running agent3d write where it is now to its stderr. Take two or three a minute apart; a plugin or a piece of `build()` of the project shows there too.
   - The size: cores and memory (`nproc`, `free -g`), the number of bodies (`uv run agent3d list`).

## What the report holds

```md
**What:** one sentence.
**Version:** the line of `uv run agent3d --version`; the system and Python.
**Command:** the exact command, its exit code and time.
**Answer:** the text (`--json` when a field matters) and the stderr lines that matter.
**Expected:** what and why.
**Reproduce:** the smallest `model3d.py`, or the steps on a public project.
**Data:** times, stacks, memory.
**Tried:** what you tried and what it changed.
```

A feature request says the question you could not ask, what you did instead (the script, its time, how often you ran it) and the answer you want, written as a command line.

## Sending it

- The repository is public. Show the owner of the project the text first, and leave out what of the project they did not agree to publish: names, sizes, files.
- An issue: `gh issue create -R aadegtyarev/agent3d --title "..." --body-file report.md`. No `gh` or no access: save `report.md` and give it to the owner.
- A pull request, when the fix is small and clear (a wrong message, a line of the guide, a missing check, a plugin any project could use):
  1. `gh repo fork aadegtyarev/agent3d --clone`, then a branch.
  2. The change with its test. A new command or a changed rule comes with its pair "correct, broken" in `tests/faults/`. The tool knows no project: nothing of yours goes into its code.
  3. Run the fork on your project: `uv run --project FORK agent3d COMMAND --project .`, or `uv run --with PACKAGE --project FORK ...` when your model imports more than agent3d.
  4. The tests: the affected test files first, then the whole suite, `uv run python -m unittest discover -s tests -t .` (slow); name what you ran.
  5. `gh pr create -R aadegtyarev/agent3d` with `Closes #N`. Leave the version alone: it goes up on release.
- Until it is fixed, a workaround stays visible: a comment with the issue link where it is, and the issue number in your report to the owner.
