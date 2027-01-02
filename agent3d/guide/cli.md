# Command line and output

[Guide](../project-guide.md)

One meaning, one name in every command.

| Option | Meaning | Where |
|---|---|---|
| `--project`, `--model`, `--params`, `--variant` | which build: the project folder, a model of `MODELS`, other parameters, a what-if variant | all commands |
| `--workers N`, `--timeout SECONDS` | processes and time limit | all accept them; `--workers` acts in `ready`, `challenge`, `disassemble`, `strength`, `--timeout` in the first three (and per body in `export`); both in `picture --problem`. Fewer workers start when half of the free memory does not hold them: each is taken as 0.4 of what the main process has grown to, a tenth of the memory is left out first, and a line `workers: N of M` says so; `--workers` does not raise it, free memory does |
| `--json`, `--text` | form of the output | all |
| `--state NAME` | a state; may be left out if there is only one (`picture` and `view` draw every body when there are several; `printing`, `export` and `parts` take [all states](printing.md)) | `rest`, `heat`, `sight`, `stack`, `disassemble`, `picture`, `view`, `printing`, `export`, `parts` |
| `--body PATTERN` | bodies: an ID or a pattern such as `'lid*'`, may be repeated | `drawings`, `strength`, `picture`, `view`, `printing`, `export` |
| `--hide PATTERN` | bodies not to draw | `picture`, `view` |
| `--from VIEW` | where to look from; repeated: one picture of all these views | `picture` |
| `--sheet PATTERN` | [a sheet of `SHEETS`](picture.md#sheets-of-several-views), may be repeated | `picture` |
| `--request PATTERN` | requests | `challenge` |
| `--sight PATTERN` | [fields of view](sight.md) | `sight`, `picture` (draws them) |
| `--chain PATTERN` | tolerance chains | `stack` |
| `--case PATTERN` | cases of loading | `strength` |
| `--out PATH` | where to write; without it a name made of the model (for `picture --problem` also of the request) in the current folder, given in the answer | `drawings` (a folder), `picture`, `view`, `parts` (CSV), `export` (a `.3mf` file or a folder) |
| `--report FILE`, `--since FILE` | JSON reports; with `--model` a path that is a folder or does not end in `.json` is a folder, `FOLDER/NAME.json` in it (made when needed; a `--since` without that file computes whole). `ready` has `--report` only, for one model: `view --show` reads it | `ready`, `strength` |

- **The project.** `model3d.py` is looked for in the current folder; otherwise `--project folder` or `--project file.py`.
- **No selection means everything:** `ready`, `challenge`, `strength`, `drawings` take all requests, pairs and printed bodies, as do `printing` and `export`.
- **A name beats a pattern:** a value equal to a name takes only that; otherwise it is a pattern. One that finds nothing is refused (code 1).
- **Output.** Text, also to a pipe; `--json` gives JSON (`--report FILE` always writes JSON). The text is drawn from the same JSON, so it has the same keys; long lists are cut, `--json` has them whole. **The text shows only what to act on where a command's rows are pure verdicts:** `ready` says its problems and counts, `printing` one line for a body that prints clear (`rib: clear, down -Z`) and whole rows for the others; the checking commands with a journal (`ready`, `printing`, `strength`, `heat`, `drop`, `rest`, `sight`, `stack`, `challenge`, `slice`) add `fixed` (`since HH:MM` and the findings): what their last run of the same part found and this one, having looked at it, does not. Read the text; `--json` is for a script that filters it, not to read whole. A refusal in text goes to stderr. `NO_COLOR` turns colour off.
- **`next`** in an answer or a refusal holds one to three ready commands for the next step. They are written as `agent3d …`: in a uv project type `uv run` before them.
- **Options are written whole:** a shortened one is refused.
- **Progress** of a long calculation goes to stderr: a counter in a terminal, else one line per stage with its workers (`agent3d: paths judged: 340, at 3 workers`), then a line every 20 s. Once an item is done and 10 s have passed a line says the time left, from the time so far per item (`paths judged: 120 of 340 done, ~35 min left`); before that none. Silence for minutes does not mean that it hangs, stdout holds the answer only.
- **One heavy run per machine.** A run whose workers together may take over a quarter of the memory (workers times what the main process has grown to) takes a lock first, `agent3d/heavy.lock` in `$XDG_CACHE_HOME` or `~/.cache`, and a second one waits for it, saying once who holds it (``agent3d: waiting: another agent3d run (pid 4711, `agent3d ready`, since 23:15)``); free memory is counted after the wait. A run is heavy by memory only: its workers times the memory of the process, over a quarter of the machine's; others never wait. Linux only; the lock goes with its process (a POSIX one: workers that outlive a killed parent do not keep it).

## Cost of a command

The help of the tool, its start text, the skill and this page group the commands by cost. **Quick** (seconds, also on a large model): `quick`, `overlaps`, `thin`, `fit`, `screws`, `sweep`, `near`, `section`, `holes`, `origin`, `list`, and `printing --body NAME`. **Heavy** (minutes to an hour on a large model): `ready`, `challenge`, `disassemble`, `strength`, `drop`, `heat`, `export mujoco`; but [`disassemble --body NAME`](disassemble.md) only asks for the bodies named and keeps its answers: the first run takes minutes, a repeat after an edit seconds. Make all the edits, running `agent3d quick` after each; run `agent3d ready` once at the end. Never run a heavy command to see whether an edit is right.
The help of the tool, its start text, the skill and this page group the commands by cost. **Quick** (seconds, also on a large model): `quick`, `overlaps`, `thin`, `fit`, `screws`, `sweep`, `near`, `section`, `holes`, `list`, and `printing --body NAME`. **Heavy** (minutes to an hour on a large model): `ready`, `challenge`, `disassemble`, `strength`, `drop`, `heat`, `export mujoco`; but [`disassemble --body NAME`](disassemble.md) only asks for the bodies named and keeps its answers: the first run takes minutes, a repeat after an edit seconds. Make all the edits, running `agent3d quick` after each; run `agent3d ready` once at the end. Never run a heavy command to see whether an edit is right. The **look** commands (`picture`, `view`, `board`) take seconds too: `view` and `picture --assembly` use the order of taking apart only if it is kept by an earlier `ready` or `disassemble`, and never search it (they say the command and its time).

- **`agent3d quick`** finds the bodies that changed since the last `ready` of the model that asked every state and finished (shape, pose, `Body`, print settings, a `Pair` or a `Screw` that names the body, new and removed bodies; `ready --state S` or a run that died does not move it; it is kept in `.cache/ready.MODEL.done.json`); a state that says something else (`installed`, `mated`, `excluded`, `shapes`) counts all its bodies as changed in it. It asks on them only: `overlaps` with their neighbours, `thin`, `printing` of the printed ones, `screws` that touch them, the wires and the declared ways that a change touches (as `ready` picks them; the declared moves, no search); always the envelopes of [`GROUPS`](sketch.md), which cost nothing. What it could not check is under `not checked`, and it never waits for the heavy lock. It prints the problems, then what it ran and what it leaves for `ready`, each with its command: `apart:` of whole states, the screwdriver's access, plugins, `strength`, `heat`, `drop`. Nothing changed: nothing is run. Its answers are kept (`.cache/ready.MODEL.quick.json` and what bodies meet), so the next `quick` computes only what the new edit touched; after an update of agent3d the summary says so and the first `quick` asks the ways and wires anew. No `ready` kept yet: all bodies, still nothing heavy. `fit` asks about a box you name, so it is not part of it. Exit 3 when it finds something.
- **The last time** of a heavy command on the model is one stderr line at its start (`agent3d: last ready of robot: 16 min, 01.01 03:12`), kept in the journal of the model.
- **`--estimate`** of a heavy command (`ready`, `challenge`, `disassemble`, `strength`, `drop`, `heat`) answers at once and runs nothing: `seconds` (`about`: "about 3 min"), `jobs` to compute now, `jobs_total` when known, the `stage` they are of and the `basis` (`last run 01.01 14:32: 3 min 10 s, 212 jobs computed; now 40 of 250 not kept`). The seconds are those of the last whole run of the same command and state in the journal of the model (a run of one `--body` or of another part does not replace it), stage by stage: the seconds per job of the stage that has jobs now times those jobs, the stages after it as they took, and the time outside the stages; with no such run `seconds` is `null` and the jobs are still named. `jobs` 0: everything is kept, `seconds` is the time to read it. `drop`, `heat` and `strength` do not count jobs: the seconds of their last run. It takes no `--report`, `--out` or `--since`, and writes no file of the project's `.cache`. A heavy command is started by asking for it by name, never as a side effect of another one.
- **`agent3d ps`** lists the runs that hold the heavy lock (one at a time): `pid`, `project`, `model`, `command`, `since`, `progress` and `memory_mb` (the run and its workers, shared pages once). It only reads; a run that waits for the lock is not listed.

Verdicts and exit codes: [reading an answer](../project-guide.md#reading-an-answer).

## Another build: --params

```sh
uv run agent3d ready --params '{"wall": 3}' --report wall3.json
uv run agent3d strength --params '{"wall": 3}'
```

The project needs [`assemble(params)`](model3d.md#variants-parameters-own-scenes). The whole answer is about the build named by `--params`; `params` is in the report and, if given, in the answer. All commands do this. `--variant` together with `--params` edits that build.

- **An earlier report of `strength` with other parameters** is compared by the fingerprints of bodies and requests: an answer is carried over only if neither the bodies nor the question changed. `compared_with_params` gives the parameters of the earlier report.
- **The model name** must match: if the parameters change `Scene.model`, it is another product, and `--since` or an earlier `--report` are refused (code 2).
- `--params` does not work with [`MODELS`](model3d.md#several-models).
