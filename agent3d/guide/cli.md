# Command line and output

[Guide](../project-guide.md)

One meaning, one name in every command.

| Option | Meaning | Where |
|---|---|---|
| `--project`, `--model`, `--params`, `--variant` | which build: the project folder, a model of `MODELS`, other parameters, a what-if variant | all commands |
| `--workers N`, `--timeout SECONDS` | processes and time limit | all accept them; `--workers` acts in `ready`, `challenge`, `disassemble`, `strength`, `--timeout` in the first three (and per body in `export`); both in `picture --problem`. Fewer workers start when free memory does not hold them: each is taken as large as the main process has grown, a tenth of the memory stays free, and a line `workers: N of M` says so; `--workers` does not raise it, free memory does |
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
- **Output.** Text, also to a pipe; `--json` gives JSON (`--report FILE` always writes JSON). The text is drawn from the same JSON, so it has the same keys; long lists are cut, `--json` has them whole. A refusal in text goes to stderr. `NO_COLOR` turns colour off.
- **`next`** in an answer or a refusal holds one to three ready commands for the next step. They are written as `agent3d …`: in a uv project type `uv run` before them.
- **Options are written whole:** a shortened one is refused.
- **Progress** of a long calculation goes to stderr: a counter in a terminal, else one line per stage (`agent3d: pairs judged: 45`). Silence for minutes does not mean that it hangs, stdout holds the answer only.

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
