# Updates: what changed for projects

[Guide](../project-guide.md)

**A project that starts now does not read this page.** It is only for one that used an earlier version: read from that version up (`agent3d --version`; sections before 0.2.0 are headed by dates). A section heading is `## X.Y.Z (DD.MM.YYYY): what`; the top one is the version of the package.

## 0.9.0 (02.01.2027): the disassembly takes GROUPS level by level; per-body supports

- `GROUPS` orders the disassembly of `ready` (`apart:`) and `disassemble`: a complete group that is free leaves whole before its parts, then its parts within it (steps say `within`), nested groups the same way. A group that cannot leave whole comes apart as without `GROUPS`; `GROUPS` never makes a body stuck. A group that nothing holds to the rest is a `held` line in `ready`. Nothing changes for a project without `GROUPS` ([sketch](sketch.md), [disassemble](disassemble.md)).
- New `PrintSettings(supports="tree" | "normal")` turns slicer supports on for one printed body: `export 3mf` and `slice` carry it for PrusaSlicer and Bambu Studio. `printing` moves that body's `overhang`, `small_overhangs`, `bridge` and `in_air` rows from `problems` to `on_supports`, so `ready` no longer reports them; other findings stay. `slice` gives no `estimated_g` for a plate with such a body ([printing](printing.md#print-settings-of-a-body)). The slicer's own overhang threshold is set to `Printer.overhang_deg`, bridges are supported, and a PrusaSlicer run with such a body keeps 8 mm more room round every plate. Nothing changes for a body without `supports`.

## 0.8.0 (02.01.2027): groups with envelopes; the start interview; measuring on the view page

- New `GROUPS = {name: Group((members...), box=...)}` in `model3d.py`: the parts that replace a sketch body form a group of its name, and the box of the sketch is its envelope. `quick` and `ready` block (kind `envelope`) when a part sticks out of the box by more than 0.1 mm, in the first state of `STATES`; `list` shows the tree. A member that matches nothing, a cycle or a body in two unrelated groups is refused at load ([sketch](sketch.md)). Nothing changes for a project without `GROUPS`.
- The page of `view` has a sixth round button, Measure: tap two points, edges or faces and it shows the distance and dx, dy, dz in mm ([picture](picture.md#view-in-3d)).
- The guide asks the agent to interview the owner before the first sketch and to show a short brief ([project guide](../project-guide.md#where-to-begin)).

## 0.7.0 (02.01.2027): sketch bodies: a new product or layout starts as boxes in the model

- New `Body(sketch=True)`: a body that stands for a part or assembly still to be designed, its solid the planned envelope. Overlaps, ways, wires and mass use the envelope (no bed check: the sketch is a whole assembly); printing, thin walls, `drawings`, `export 3mf` and `slice` skip it and say `printing of NAME (sketch)` under `not checked`; `picture` draws it see-through; `quick` notes how many are left; `ready` is `blocked` (kind `sketch`) until none is ([sketch](sketch.md)). Strength is not skipped yet.

## 0.6.1 (02.01.2027): a soft pad pressed into a body comes out (issue 68)

- A pair in `State.mated` (a soft pad pressed into a body) whose bodies come out of each other at once, with the overlap never growing, no longer closes that way in `disassemble`, `ready` and `view`, even if one body is hollow (an arch) and drags its roof through the material of the other: the line is `at_risk` ("fine for a soft lip"), as for a request of the group. A catch on the way out (a rigid floor, a head under a roof) still closes it.

## 0.6.0 (02.01.2027): a tight pass on the way of assembly blocks `ready`

- `ready`: a part that passes another closer than the clearance on the way of assembly, or touches it without `slides`, is `blocked` (kinds `gaps short`, `touches on the way`), no longer `at_risk`: as printed it may not go in, and a trim by hand is not the design. Change the design, measure, or have the owner accept the gap, `Pair(a, b, "accepted", why, gap_mm=...)` ([ready](ready.md#does-it-come-apart)); a gap that cannot be told stays `at_risk`.

## 0.5.2 (02.01.2027)

- The hooks of the plugin keep out of other work: a project with a `model3d.py` in its folder or up to two folders down (was three); the line on the heavy run, at each message, only in a session that has run agent3d or loaded its skill.

## 0.5.1 (02.01.2027)

- In Claude Code, a session that starts in a project whose `uv.lock` holds an agent3d older than the plugin is told so and how to update (`uv lock --upgrade-package agent3d && uv sync`).

## 0.5.0 (02.01.2027): no run hangs or ends silently, `--estimate`, rule 9 (a plan first), `agent3d origin`, plugins that judge pairs, `view` without a hidden search

- `--estimate` of a heavy command is per stage (pairs, paths, ...): the jobs of the stage that is to be computed at its last seconds per job, the later stages as they took, and the time outside stages; the run of a `--body` or of another part does not replace the record. It writes nothing under `.cache` ([cli](cli.md#cost-of-a-command)). A state that holds less than the others (`open` = closed minus a body) keeps its order too, so the `disassemble --state open` that `view` or `picture --assembly` names clears the refusal. On a phone the rows of the `view` panel are numbered again.

- **Rule 9: a task starts with a short plan told to the person**: the steps, the check each ends with, the heavy runs and plugins (strength, simulations) with the time `--estimate` says, what will be shown. `quick` says the rules block of the project's agent file is older than the tool; `uv run agent3d rules --write` brings the new rule in.
- New question `agent3d origin` (BODY X Y Z): the lines of the project that made the face at a point, last operation first (`← kroha5/body.py:212 rib_front5() (cut: the face of the tool)`). The `printing` and `thin` lines of `ready` that give a point end with it (field `origin`); the point is now on the surface (`thin` gave the middle of the wall, `printing` a corner of the piece, which lay up to a millimetre inside the material), so the fingerprints of `printing` and `thin` findings of the standalone commands may change once; it changes no file and no cache ([editing](editing.md#the-edit-cycle)).
- **A plugin can judge declared pairs.** `Pair(..., params={...})` carries the numbers for it; a plugin with `KIND = "snaps"` and `check_pair(model, pair, known)` is asked by `ready` for each such pair (in workers; a repeat of `ready` asks nothing, `quick` asks for the pairs an edit touched), and `agent3d run NAME [PART TO] [--key=value]` judges all its pairs or one ([params](declare.md#params-for-plugins)). `check(model, *args)` works as before and is not kept (it runs at each `ready`; for speed judge pairs). A plugin of pairs reads only the pair, its two bodies and those in reach ([contract](declare.md#params-for-plugins)); `quick` shows every pair whose key differs from the last `ready`'s. The plugin `snapfit` comes with the tool and reads `params` ([strength](strength.md#a-snap-fit)).
- Rule 8 and [feedback](feedback.md): how to investigate a wrong answer, a missing question or a slow run, what a report holds and how to send an issue or a pull request. `kill -USR1 PID` makes a running agent3d write where it is now to its stderr; a failure with no line of the project says it came from inside the tool.
- When the person writes, the plugin's hook tells the agent how the heavy agent3d run of the machine goes (how long, at what step) or that it was killed, so the agent answers from that, not a guess.
- No run hangs: an item (a pair, a path, a part) that does not finish in 10 minutes (a plugin's pair: its `--timeout` and a minute, answered as unknown) is killed and named in `status: stuck`, the rest is answered and kept; whatever cuts a run short (stuck, a dead worker, Ctrl-C, `--timeout`), the pairs and paths it judged are kept; waiting for another heavy run is not silence; the workers die with their process; a process silent for 30 minutes ends with where it stood ([exit codes](../project-guide.md#reading-an-answer)).
- A run stopped by Ctrl-C, SIGTERM or SIGHUP answers what it was doing (exit 128 + the signal), and the next heavy run names one that was killed without a word, with its last step ([exit codes](../project-guide.md#reading-an-answer)).
- `--workers`: the workers together take at most half of the free memory (a tenth of the machine's memory left out first), each counted as 0.4 of what the main process has grown to, not as much as the whole of it. On a machine with free memory the count does not change; a busy one gets a few workers more or less, and `workers: N of M` says it ([cli](cli.md)).
- `--estimate` on `ready`, `challenge`, `disassemble`, `strength`, `drop` and `heat` says at once how long the run would take now (`seconds`, `about`, `jobs`, `basis`; `seconds` is `null` with no earlier run): [cli](cli.md#cost-of-a-command).

- `view` and `picture --assembly` no longer search the order of taking apart. A kept order (from `ready` or `disassemble` of this version of the model) is drawn as before; else `view` writes the page at once and its Take apart panel and the answer (`order_not_checked`) name the command that checks it and its time, and `picture --assembly` refuses with it: [picture](picture.md#view-in-3d).

- The page of `view` on a phone: targets of at least 44 px (the library's toolbar, Tools, Info, the tree), a dark theme when the browser asks for one, and the library's all-bodies button is labelled "Explode": [picture](picture.md#view-in-3d).

- The findings of the `view` page are one line per body (count, worst result) instead of one per finding; the bodies with a finding are tinted red (`blocked`) or amber on the model, and a tap on a line flies to the body and opens its findings: [picture](picture.md#view-in-3d).

- The Electronics view of the `view` page keeps the housing see-through instead of hiding it, and its note says to mark unmarked bought bodies with `Body(electronics=True)`.

## 0.4.0 (01.01.2027): rules for agents in `AGENTS.md` and a hook of the plugin, a finding of one body accepted, `disassemble --body`, worktrees share the cache, `printing` and `thin` kept

- **Run `uv run agent3d rules --write` once.** The rules for agents are one text now, kept in the project's `AGENTS.md` between markers with the version; `quick` and `ready` say when it is missing or older. Replace a block copied by hand earlier. The skill opens with the same rules, and a sub-agent started in a project with `model3d.py` is told to load the skill.
- A large piece of `build()` that takes long is named on stderr: keep each node a piece of its own, not the whole model one ([editing](editing.md#layout)).
- `disassemble` keeps its answers where `ready` does (a repeat after an edit: seconds), and `disassemble --state S --body PATTERN` takes out only the named bodies and what must come off before them; a line of `ready` about a state taken apart ends with that command: [disassemble](disassemble.md).
- A finding of one body (`thin`, and the `printing` kinds with a number) is accepted on its `Body`: `Body(..., accepted={"thin": (0.55, "a hook, computed")})` ([how](declare.md#how-two-bodies-part-anyway)): no worse than that stays counted under `accepted`, a worse one is shown again with `(accepted 0.55)`.
- Every `git worktree` uses the `.cache/` of the main checkout (the journal stays in the worktree), so a new worktree is not cold: [Parts](parts.md#the-cache-of-parts).
- `printing` (so `ready`, `export 3mf` and `slice`) and `thin` keep what they judge of each printed part or body (`.cache/meets.sqlite`): a repeat with nothing changed judges no part, an edit of one body judges only it ([ready](ready.md#what-is-remembered)).

## 0.3.1 (01.01.2027)

- `quick` keeps its answers of the ways and wires (`.cache/ready.MODEL.quick.json`) and asks what bodies meet through the kept store: the next `quick` computes only what the new edit touched, not everything changed since `ready` again. After an update of agent3d its summary says so.

## 0.3.0 (01.01.2027): what the design must fix comes first in `ready`, findings stay open, what passes is not printed, a package by node, caches kept across updates, `ready` reruns only what changed, `quick` after each edit, `ps`, how to lay out and edit a model

- New page [editing](editing.md): layout, text in code, the edit cycle, fixture models, a brief for a sub-agent. `list` says where each body is built (`built_in`: `parts/wheel.py:cap:120`).
- `heat`: a slit may name the openings it stands before, `slot_mm=((120, 3, 15, ("gill_l", "gill_r")),)`, with `low_cm2` or `high_cm2` given as `{name: cm²}`; a slit without names is in front of all the air, as before ([heat](heat.md)). `State(…, max_c={"battery": 45})` stands over `Body.max_c` in that state, and the row says `max_c_from` ([heat](heat.md#loads-of-a-state)).
- `route --bought-mm MM` proposes no way longer than the cable you bought (else `none` with the shortest found) and keeps out of the volumes that the moves of the state's requests sweep ([route](route.md)).
- `ready` of a model that holds another model's bodies (`apart_in`) no longer judges the printing of the bodies that model prints: one `not checked` line names it ([ready](ready.md)).
- A comma list in `--hide` and `--body` (`look`, `printing`, `export`) is matched item by item, `--hide 'a,b*,c'`; it used to take the whole text as one pattern.
- `ready`: each finding has `severity`: `blocked` for a part that nothing holds, a knot with no way out, a wire shorter than bought, an overlap not declared and a blocked way; the rest is `at_risk`. Both still give exit 3. The text starts with `ready: 5 blocked (5 parts nothing holds), 22 at risk, 41 wait for measurements, 3 accepted`, then `fix in the design`, `at risk`, one `wait for measurements` line, `fixed since the last run` and `not checked`; the accepted are counted only. `--json` has `summary`, `severity`, `kind`, `keys`, `accepted` (only what an `accepted` Pair took in this run) and `since`/`runs`. The item `gaps short beside the guessed sizes … measure them` is no longer in `not checked`: it is the `wait for measurements` line, a count of bodies to measure ([ready](ready.md#the-answer)).
- A finding stays open until it is gone: its line ends with `open since 29.12, 4 runs`. Only a written acceptance (`Pair(…, "held"|"accepted", why)`, a `mated` depth) closes it; being there before is none. Update the line of the [block](../project-guide.md#the-block-for-a-projects-agentsmd) only if your `AGENTS.md` copies the rule; the skill says it.
- The text of `printing` is one line for a body that prints clear (`rib: clear, down -Z`); a body with a problem stays whole, and `--json` has it all. The commands with a journal (`ready`, `printing`, `strength`, `heat`, `drop`, `rest`, `sight`, `stack`, `challenge`, `slice`) add `fixed`: `since HH:MM` and what their last run of the same part found and this one, having looked at it, does not ([cli](cli.md)). The skill says an agent reads the text and `--json` is for a script.
- A large model is split by node (`layout.py`, a module per node, `assembly.py`), so that an edit reads one module; a piece that does not depend on the rest is kept through `build()` ([Parts](editing.md#layout)). `build()` called from a module of a sub-folder keeps its pieces in the `.cache/` beside the nearest `model3d.py` above it, not in a `.cache/` of the sub-folder.
- The answers that `ready` keeps (what two bodies meet, the order of taking apart, the last report) and the cache of parts used to be recomputed after any change of agent3d, even of a help text, and after any update of any installed package. Now the answers are keyed by the code the checks run and the geometry libraries they use, and a part by the installed packages and the sources of the agent3d modules it reaches. An update that changes a command, the screen, the guide or the skill reuses everything; an update of a check or of the CAD module computes again. The first run after this update computes all anew ([ready](ready.md#what-is-remembered), [parts](parts.md)).
- `ready` keeps its last answers beside the model and runs only the requests that a change touches (`requests: 65, 58 unchanged`); a second run with nothing changed asks no request. The answer is the one of a full run; delete `.cache/` to compute everything anew.
- New `agent3d quick`: the quick questions of what changed since the last `ready` of the model (`overlaps`, `thin`, `printing`, `screws`, wires and declared ways), in seconds, with what it leaves for `ready` and the command of each. After each edit `quick`, when all the edits are done `ready` ([cli](cli.md#cost-of-a-command)). The version of a body now includes the `Pair`s and `Screw`s that name it, so the first `ready` after the update asks the requests once again.
- `--help`, the start text and the skill group the commands by cost: quick (seconds) and heavy (`ready`, `challenge`, `disassemble`, `strength`, `drop`, `heat`, `export mujoco`). A heavy command says at its start how long its last run on the model took; new `agent3d ps` lists the heavy runs of the machine.

## 0.2.0 (01.01.2027): the loop of `ready`, a check command per finding, one heavy run per machine, a group judged in another model, a faster start, versions

- `ready` runs once when all the changes are done and once more after its lines are fixed; then the owner gets what it still finds. A fix is checked with its line's question (seconds), not with `ready`, and a sub-agent's brief carries this rule, never "ready until clean" ([ready](ready.md)). Before, "run it again after the fixes" read as after each fix: agents ran the minutes-long gate a dozen times in one task. Update the line of the [block](../project-guide.md#the-block-for-a-projects-agentsmd) in the project's `AGENTS.md`.
- Each line of `ready` ends with the command that checks its fix, `overlap a / b … → agent3d overlaps a b`; in `--json` it is `check` of the row ([ready](ready.md)). `disassemble` now also says `not_held` (parts that nothing holds), so a fix of a `held` line is checked with it.
- Two heavy runs of a machine no longer run at once (the second waits and says who has the lock), and a progress line says the workers and, once one item is done, the time left ([cli](cli.md)).
- A class of the project no longer makes a part "built every time": the part's key follows the class by its code (bases, attributes, methods), so a dataclass, a `NamedTuple` or a plain class of values can be returned or used in a part ([parts](parts.md)). Before, a part with such a class was rebuilt in every command and in every worker.
- `ready`: a request may say `apart_in="robot"` next to its `group`: the group's coming apart is judged in that other model of `MODELS`. In `apart:` of this model it is one body: it is not taken apart itself (when it is the biggest body it is the base and the rest is taken off it; otherwise it leaves as one step and is asked what holds it) (before: a model that is another model plus a fixture took the whole inner model apart again). The last `not checked` line names it; a name that is not another model is refused. Nothing changes without `apart_in` ([ready](ready.md)).
- The `[build] … is built every time` line says what it costs: the part is built in every command, and `ready` and `--since` lose what they keep about it when its version changes.
- Every command starts faster on a large model: the version and the bounds of a body are measured once per run, and those of a part from the cache of parts are kept beside it (a 140-body model: `list` 30 s → 5 s, the start of `ready` 8 min → 1.5 min). No answer changes.
- The skill says when to update agent3d: the session that leads the work, before its first edit (not a sub-agent, not in the middle of a series), and a problem is checked on the updated tool before it is reported.

## 31.12.2026: several slits, a body in the jet

- `heat`: `Cooling(slot_mm=((120, 2, 3), (40, 4, 15)))`: several slits in series (a station wall near the gills is one more); one `(width, gap, length)` stays valid. The default options and `needed` keep all the slits of `vents` (before: one slit, the narrower won).

- `heat`: `Cooling(in_jet={"charger": 12})`: bodies in the stream of the option's fan that blows through, the cross-section of the stream in cm²; they are cooled by the stream's speed ([heat](heat.md#declaring-the-housing-and-the-heat)). Refused when the option has no such fan, the body is not in the scene, or the stream is turbulent (Re over 5·10⁵); a body the state does not install is left out there.

## 31.12.2026: places in the slicer's warnings

- `slice`: a `problems` row of the slicer's warning has `places`: for each warned body what `printing` finds without supports (`overhang 10 mm at x, y, z`), or a line that it finds none and the preview of the slicer is the place to look ([printing](printing.md#slice-from-a-console)).

## 31.12.2026: a meant press fit of a snap

- `ready`: a pair declared `Pair(a, b, "glued"/"slides"/"snaps", why)` that overlaps where it stands and is also in `State.mated` with its depth in mm (`"0.3 mm press fit"`) is accepted at rest by that depth (before: the `Pair` hid the `mated`, and the line said it may not overlap); on the way apart it is judged as `mated`, and the snap only lets the order part it by hand. The refusal now says where a meant press fit goes ([declare](declare.md#overlaps-as-assembled-and-mated)).

## 31.12.2026: a body that encloses no volume

- `cad.solid` and what reshapes a body refuse a shape without a volume (an open shell, a face) as the model is read, with the name of the body: `moss: a Shell without a volume, not a solid`. Before, `list` passed and `printing`, `overlaps` and `export` stopped later with no name. A shape of many faces gets a hint: `Mesher` can read a sound mesh as an open shell; try another `simplify` tolerance.

## 31.12.2026: workers that free memory holds

- `ready`, `challenge`, `disassemble` and every other command with `--workers` start no more workers than free memory holds, each taken as large as the main process has grown, a tenth of the machine's memory left free. When it cuts the number, stderr says `workers: N of M`. A large model with 12 workers took 20 GB and, with other services, the machine ran out of memory.

## 31.12.2026: strength, a limit per body, joints and loads per case, free body

- `Scene.limits[case]` may be `{body ID: limit in MPa}`; the tuple `(limit, (IDs))` still works. The `unknown` of a body that no limit of its case names now says so and what to write.
- `Joint(..., cases=("nose", "flat"))`: the joint exists only in those cases; without `cases` it is in every case (nothing changes for a project that does not write it). A case name that has no load or limit is refused.
- The stress picture and page draw each body as a share of its own limit when the limits of a case differ (top = 1); with one limit they stay in MPa.
- A screw's automatic joint is left out only in the cases of a joint of your own between the same two bodies, if that has `cases`.
- `look` lists `limits_mpa` for a case with a limit per body (`limit_mpa` is None then).
- Several `Load`s on one body in one case are no longer refused: they add up, and the answer lists them in `loads`.
- `--workers`: a pair that fails for lack of memory (or time for the mesh) among the parallel ones is computed again alone after the others, by itself; you need not run it again with `--workers 1`.
- A bought body with `mass_g` and no elastic data, joined to the group, no longer makes the group `unknown` (no material) in a case with an inertial load: it is a stiff block that carries its mass into its joints and is not judged (`inertia.blocks`). A body with `mass_g` that no joint holds to the ground is named in `inertia.no_joint` and in `no_joint` of the answer.
- `Load(case, accel_g=(...), free=True)`: a free body. The tool finds the angular acceleration about the centre of mass at which the push of the supports (through the centroid of their patches) has no moment (the loads of the case are balanced too; a hinge or stop to the ground in such a case is refused), and reports it in `inertia` (`angular_rad_s2`, `about`, `free_body`). Use it for a drop instead of the supports' clamp: the stress far from the supports falls.

## 31.12.2026: `drop` with a tilt and a turn, radial softness, `series`

- `Drop(…, tilt_deg=30, spin_rad_s=0)`: besides the falls without turning, `drop` simulates in time the landing of the whole assembly from each rest position tilted up to `tilt_deg`, and puts the worst in `landings` with the field at the peak for `Load(case, **row["load"])` ([drop](drop.md#landings-with-a-tilt-and-a-turn)). It needs the masses and a `force` of every soft body, else `unknown` with the reason. Left out, the answer is as before.
- `Soft(bodies, radial="+Y", force=…)`: a wheel on a ring spring gives in any direction across its axle, not only within 45° of one axis (instead of `axis`). Answers of a project with `axis` do not change.
- `from agent3d import series`: `Soft(…, force=series(curve_a, curve_b))` joins springs one behind another (a cap at the end of the travel of a spring); until now the first one used up ended the fall.

## 31.12.2026: printing a body made of a mesh

- `printing` and what uses it no longer hangs on a body read from an STL with `Mesher` (a face per triangle): ten bodies of about 10 000 triangles took more than 10 minutes; now the check takes about 30 s once the model is built.

## 31.12.2026: `check` is gone, `ready` is the gate

- **`agent3d check` is removed; run `agent3d ready`.** Questions after each edit (`overlaps`, `screws`, `thin`, `fit`, `sweep`: seconds), `ready` once the changes are done and again after the fixes (minutes). Update the block of the project's `AGENTS.md` from [the guide](../project-guide.md#the-block-for-a-projects-agentsmd) and replace `uv run agent3d check` in docstrings and scripts.
- `ready` now also runs the `apart:` requests (every part of each state comes out by a straight move; else the line leads to `disassemble --state`), says each part that nothing holds (`held`: draw the fastening or declare `Pair(part, to, "held", why)`) and names in `not checked` the bought bodies with no source of their size, the gaps that wait for a measurement and the bodies in no state.
- Gone with `check`: `--since`, `--stage`, `--request` of `ready`, the comparison with an earlier report (`changes`), `checked`/`carried_over`, `declared_overlaps` and `snapped` as keys (a declared overlap deeper than its `why` says is a line of `overlaps`), `summary`/`results`/`problems` (now `requests`, `findings`). What bodies meet is still kept in `.cache/`, so a rerun after a small edit is quick.
- `ready --report FILE` writes the report that `view --show` reads (it replaces the report of `check`); `ready --json` has the rows of the requests (`requests`, `not_held`, `no_source`, `wires`, `checks`). A project of several `MODELS` is run model by model, one that does not build is a line.
- `picture --assembly` wants the last full `ready` of this version of the model to have found nothing (it wanted `check`).
- `ready`: an `at_risk` gap that is clear once the guessed bodies are measured (`waiting` in `--json`) is no finding, only `not checked` names the bodies; pairs touching (gap 0 or less) are one line, `touch on the way`, with the advice to declare `slides` ([ready](ready.md#does-it-come-apart)).
- `ready` checks only what `model3d.py` declares, and `not checked` now also says `wires (none declared)`; the `screws` line `clearance or insert` says an insert is drawn as a body with `Body(made="bought", thread=True)` ([declare](declare.md#screws)); a `printing` line says the side that was down (`print_down` or the tool's choice) and gives mm.

## 31.12.2026: ready across states, thin at the limit

- `screws` and `ready` measure a screw only in a state where it and every body it goes through and into are in place (a state that drops a nut no longer stops `ready`).
- `ready` gives a finding of several states once, with them: `thin [assembled, open +3]: …`; `ways` and `printing` lines carry no state.
- `thin` no longer counts a wall drawn exactly at the limit (0.8 mm by default) as thinner than it.

## 30.12.2026: strength, hinges, screw forces and inertia

- `strength`: `Joint(a, kind="hinge", at=(point on the axis, r), axis=(x, y, z))` is a support that does not hold the turn about its axis (a wheel on its sleeves); no `b`.
- `strength`: a rigid joint with `at` says `along_n` and `across_n` (with `Joint.axis`; a `Screw` gives its own) or `magnitude_n`: the force it carries.
- `strength`: `Load(case, accel_g=(…), angular_rad_s2=(…), about=(…))` with no `on` is an inertial load of every body of the state; bodies need a mass (`mass_g`, or `fill` and the material's density); a load that is neither a force (`on`, `at`, `force_n`) nor a field is refused when the model is read.

## 30.12.2026: fixes of check

- `check` and `strength` with `--model NAME --since FOLDER` (and `--report FOLDER`) take `FOLDER/NAME.json`, as a full run writes it; a path that does not end in `.json` is a folder; a file works as before.
- A declared path of several steps along vectors (a tilted product) is judged step by step; it was `unknown` with `CAD error`. A path of one step along a vector is now also taken by `apart:`: its body, confirmed, is no knot.
- A knot of `apart:` whose body has a declared path says what blocks that path (`its declared path … is blocked by …`; `paths` in the knot).
- The depth of a declared snap is the least over the move chosen and the six axes (a tyre rolled off sideways read 14 mm, its ridge is 1); the text of `check` has a line per knot, with the declared path it is held by.
- `parts` says `glued to BASE: why` of a part that a `Pair(…, "glued", why)` glues into another (list and CSV).

## 30.12.2026: heat and strength by state

- `heat`: `Enclosure.covered` may be a dict, `{"-Z": 1, "+Y": 0.64}`, for a side covered in part (the tuple stays); the answer says `unpowered_in_air_cm3` and a note when one body that gives no heat takes a tenth of the hull's air or more (a station inside the hull: name it in `Enclosure.outside`).
- `heat`: `Cooling(fan_leak_cm2=…)` for a fan outside that blows at the openings (needs `fan_pa`; `fan_flow_m3_h` is then the share that enters, `fan_total_m3_h` the whole); `Cooling(sink_air={"charger": 25})` is a heatsink's K/W to the air in that `Cooling` only (jet value there, still-air value in `Body.sink["air"]`), so "the fan stopped" keeps the same heatsink; an outlet near a wall is a `slot_mm` ([heat](heat.md)).
- `heat`: `State.peak_min` over `Enclosure.peak_min`; `FOR_GOOD` (`from agent3d import FOR_GOOD`) is no limit in that state.
- `strength` computes a case with the bodies installed in the state of its loads only, and names a body of the state that nothing holds or presses (a lone stop) instead of failing to converge; [scaling a load](strength.md#declaring-loads) after the solve is honest for contacts without gaps only.

## 29.12.2026: short questions

- **Every command answers in text, also to a pipe;** JSON only with `--json` (`--report FILE` still writes JSON). A script that read the JSON of a pipe adds `--json`.
- `agent3d init` writes a runnable `model3d.py`, one body per STEP file of `bodies/` (`--step` names another folder); it never overwrites one. `agent3d.load(project=".", model=None, params=None, variant=None, state=None)` gives a script the model as `agent3d list` shows it (screws and wires included; `--params` and `--variant` are applied, a variant that is not there is refused): `model.bodies[name]` has `.shape` (the exact solid), `.mesh` (triangles, kept in `.cache/`; a bad file is made again, files unused for 3 days go) and `.bounds`. The questions take `--state NAME` (left out: the only state; a project with several states is refused, naming them, and `ready` runs each of them); a body the state does not install is not there, an excluded one is no obstacle.
- `agent3d overlaps` (and `agent3d.overlaps(model, *names)`): the pairs that overlap where they stand, one line each: `mm3`, `depth_mm`, `at`, `clears` (the shift that frees them), `declared` for a `Pair` or `mated` pair. A pair the CAD could not tell, or a body of no state, is a line with `mm3` none and `unknown`: what is not known (`ready` prints it as a finding).
- `agent3d sweep tray --along +Y --mm 60` (and `agent3d.sweep(model, names, way, mm, from_mm)`): move the bodies together from where they stand and name what they meet first, at which mm (to 0.03), the overlap 1 mm further on (`mm3_1mm_on`: a graze stays small, a wall in the way grows) and at the end, and the place. The first *new* contact is found for any obstacle 0.3 mm thick, whatever overlaps at the start; a body that overlaps from the start and meets nothing new has `mm` 0 and its overlap; the pieces of the obstacle on the strip the start overlap rubs along are taken off, and what is left of it (a stop on the same rail, the ceiling over the floor) is met; an overlap that grows in the first step is a contact at once. `--along` takes a vector too. `--from-mm 10` starts 10 mm back. A turn is not there yet.
- `agent3d near scd41 boost` (and `agent3d.near(model, a, b, under)`): the pairs closer than `--under` mm (default 5) with the nearest point of each; touching pairs are left to `overlaps`; a named pair is answered at any gap.
- `--hide A,B` on `overlaps`, `sweep` and `near` (and `agent3d.without(model, names)`): bodies left out of the model first, such as a cover taken off. `sweep` folds the bodies met within the first 1 mm that lie in the bounds of the moving body (its contents) into one line: they usually ride in it, name them with it; a body around the moving one is not one of them. Every line after the table is cut at 100 columns. The text of these commands has no `rows:` line.
- `agent3d section Y=75 --bodies a,b --png cut.png` (and `agent3d.section(model, plane, bodies)`): the closed loops of the cut per body, outer or hole, with extents, range, diameter if round, and area; the widest first.
- `agent3d holes body --near 10,5,3 --under-mm 4` (and `agent3d.holes`): the round holes of a body from its exact faces: axis, diameter, depth, through or blind; two holes on one axis with solid between them are two.
- `agent3d screws` (and `agent3d.screws(model)`): each declared `Screw`, the thread in the hole, how far the tip is from the bottom or in solid material; a tip that goes into any solid material past the hole of `into` (the boss under a heat-set insert) is a fault; a fault says what was measured (`hole 6 mm deep; the tip goes 3 mm past it`, `nearest hole 1.3 mm off, at X, Y, Z`, `hole 4.0 mm for M3: clearance or insert`), those first. A countersunk head is `shape=`; a heat-set insert is a body of its own with `Body(thread=True)` and the screw goes `into` it. The module `agent3d.screws` is now `agent3d.fastening`.
- `clears` in `overlaps` ends `(0.9 centres)` when the body, moved on past where it is free, meets the same other body again: it sits off-centre in an opening, and that move along the same axis centres it (`move switch -X 0.8 mm (0.9 centres)`).
- `screws` rows have `wall_mm`, the thinnest wall of a printed `into` body round the thread (none: 2 mm or more, no hole, an insert or bought body); where the hole is narrower than the screw, under 0.8 mm it is a fault, `wall 0.41 mm beside the thread at X, Y, Z: the screw splits it` (`ready` shows it).
- `thin` rows have `across`, the axes the wall is thin along at its thinnest point (`agent3d thin --help` says what they mean).
- `agent3d thin body --under 0.8` (the default; and `agent3d.thin`): the walls thinner than that, one line per region: `mm` (the thinnest), `area_mm2`, `size_mm`, `at`. A ray goes into the material from points over the surface; the far face must be near and parallel (the sharp edge of a chamfer or taper is not a wall) and the spot about 1 mm2 or more; a wall between a hole and a slot is found. Walls round holes included; `step` is gone.
- `agent3d fit 12.4x6.5x10 --at 52,96,10 --along=-Y --mm 25` (and `agent3d.fit`): does a box (a plug) pass; what it meets, at which mm, how much. Built on `sweep`.
- `agent3d run` lists the plugins, `agent3d run NAME ARG` runs one, `agent3d run NAME --help` says what it answers and does not prove. A plugin is a file `plugins/NAME.py` next to `model3d.py` (the folder was `checks/` for a few days: rename it) with a docstring and `check(model, *args)`: it prints numbers and returns the problems (a string, or a dict with `what` and `at`); `model` is what `agent3d.load()` returns; the options of agent3d go before NAME (what follows NAME is the plugin's, a `--json` too). Exit 3: it found something, 4: the plugin itself failed. The tool brings tested ones (listed as "agent3d, tested"; yours are "project, not tested", and one of yours with the same name shadows it): `stress` (stress at a cutting plane, bending or tension; unsymmetric sections too, all loops of the cut count as one) and `skin_heat` (area of the convex hull of the case and the wall temperature; fins, ribs and vents are not modelled). `agent3d ready` is the run before printing: undeclared overlaps, the declared ways and the screwdriver access of each screw, screws, thin walls, `printing` and every plugin of the project (not those of the tool, they need arguments); it prints only problems, `source: problem`, and `not checked: ...`; exit 3 when something is found. `check` stays for now; `ready` is the one to use before printing.
- `agent3d run fem BODY --fix Y=6 --load "Z=42,Y>71" --force 0,0,-15 --allowed 20` (plugin, tested): a finite-element run of one body, fixed, loaded and moved on regions of its surface given on the command line (a snap fit: `fem clip --move REGION --to X=-1.4`), with no declarations in `model3d.py`; it prints the peak, the value farther than 1 mm (`fem NAME --away MM`) from the regions and the sharp edges, and the displacement, on two meshes (a change over 10 % is "not settled: give --mm smaller"). A support in `agent3d strength` needs declarations; use `fem` for one body.
- The skill is 16 lines and the block for `AGENTS.md` in the project guide is shorter: renew the block. The commands are named by the help of agent3d itself.

## 29.12.2026: check is faster and shorter

- **Own scripts are allowed** where no command answers the question or where they are quicker; the model stays in `model3d.py`. Renew the project's block in `AGENTS.md` ([the block](../project-guide.md#the-block-for-a-projects-agentsmd)).
- `check` **no longer searches a way of two moves** (a short shift, then straight out). A part that does not leave straight is a knot with `result` `unknown` (was `blocked`), saying so. If `agent3d disassemble --state NAME` finds the way, declare it as a path of a request: `check` takes declared paths. Without that an order that was `good_to_print` may be no longer. `disassemble`, the page of `view` and `picture --assembly` search as before.
- The **text** of `check` is one line per fault ([the answer](ready.md)); JSON keeps every row. A script must read JSON, not the text.
- `check` tries the axis of a tilted screw only for what that screw is or holds (`disassemble` for every body): much faster, and a part that leaves a tilted face without a screw of its own is now `unknown` there.
- `depth_mm` of `snapped` is the thickness of what the move adds to the overlap where the two stand (was the narrowest side of a box): a round or turned pair reads far less.
- A straight `Step` takes a vector as `axis` (was refused): declare the way `disassemble` found along a tilted axis and `check` confirms it. The text of `check` never cuts its lists.
- New key `declared_overlaps` (and `ask` in it and in `snapped`): pairs declared `glued`, `slides`, `snaps` or `mated` that overlap where they stand, with `depth_mm`. Look at each; write the meant length, such as `0.8 mm`, in `why`.
- Screws, turns, pairs, `mated` and `base_mm` moved from `check.md` to [declare.md](declare.md).
- `strength` that finds bodies passing through each other (a contact was missed) says where: `at` in the case (the point between the two faces as drawn), and in `reason` how far apart they are drawn.
- A deep overlap on a declared way is `blocked`, not `unknown` with `no_pose_witness`, when a pose shows it: a thin wall meeting a thin rib is looked for in a narrow window of its own.
- An overlap at rest in `problems` or `declared_overlaps` that a shift of one body of up to 2 mm (and no more than twice the depth of the overlap and 0.1) along one axis would clear has `clears` (`{"body": "switch", "axis": "-X", "mm": 0.9}`; the text says "clears if switch moves 0.9 mm along -X"): drawn a little off, not a snap.
- The text of `check --request` is short too; its `details` are in JSON only.
- Before printing: `check` and `printing`, and every `unknown` part gets a way out confirmed by `check`; none is a fault of the design. Renew the project's block in `AGENTS.md` ([the block](../project-guide.md#the-block-for-a-projects-agentsmd)).

After every update do a full run with `--report`: `changes` shows which answers became different. Newest first.

## 29.12.2026: slice with PrusaSlicer, two printers

- [`slice`](printing.md#slice-from-a-console) also runs PrusaSlicer, by a vendor's profile or an exported `.ini`; `Printer` has `slicer=` for a profile name that both programs have. The section was renamed, the old link to it is gone.
- `slice` refuses a file that prints outside the bed (both programs), and a refused run leaves no earlier sliced file; the plates carry the names and an object per copy.
- `PRINTERS = {name: Printer}` and `--printer NAME` for a project with several printers; a project with `PRINTER` changes nothing.

## 28.12.2026: Bambu Studio

- [`export 3mf`](printing.md#export-3mf) writes the `print_settings` for Bambu Studio too, in the same file; PrusaSlicer is unchanged. To get it, export again. Slicing it needs no window.
- New command [`agent3d slice`](printing.md#slice-from-a-console): files ready for the printer, with Bambu Studio. It needs `Printer(profile=..., filaments=...)`; with them `check` lists it among the checks to run.
- A [test print](printing.md#a-test-print-for-the-printers-numbers) gives `gap_mm`, `wall_mm` and `overhang_deg` of your printer.
- `printing` has a new finding, `lost_wall`: a wall narrower than the `line_mm` of the body is not printed. A body that was `clear` with `wall_mm` set low may be `at_risk` now; check again.
- All bodies of a plate file now carry one colour, also where no colour is declared, so that the slicer asks for one filament.
## 29.12.2026: taking apart on the page

- On the page of [`view`](picture.md#view-in-3d) a moving part no longer passes through parts already out: they stand further away, what left first furthest. Make the page again; no answer changes.

## 28.12.2026: views in one tap

- The page of [`view`](picture.md#the-buttons-of-views) has the buttons All, See-through, No housing and Electronics.
- New optional `Body(electronics=True/False)`: tap Electronics on the page and mark what is missing there (a camera, a connector, a button) or does not belong. It recalculates nothing.

## 28.12.2026: a tilted product comes apart

- `apart:` and [`disassemble`](disassemble.md#a-tilted-product) move bodies that stand tilted along their own axes too, so a product leaning on its station is no longer falsely `blocked`. Remove service paths written only for the tilted copy. A product with a quarter of its bodies or more at one tilt may see `blocked` or `at_risk` turn `clear`, with a vector as `axis`.

## 28.12.2026: a short peak, with and without `Body.sink`

- [`heat`](heat.md#reading-the-answer) no longer takes a peak as lasting for good because a body has `sink`: `peak_min` works.
- **Answers with `peak_min` without `sink` are now warmer**: `air_peak_c`, `as_built_peak`, statuses and `needed`. The old rule let the mass of everything inside slow the peak, though a heavy part may hardly take heat, and could be several kelvin too cool. Now only the walls take time, so check statuses again. Only the walls need a mass for a short peak.
- Then a [body with a mass](heat.md#reading-the-answer) no longer takes its whole own rise the moment the peak begins: its peak temperatures may come out cooler. Without its mass nothing changes, and `notes` name it.

## 28.12.2026: a KiCad board

- [`kicad.read_board`](kicad.md) puts a `.kicad_pcb` (KiCad 6 or newer) into the model: if the project draws a board by hand as boxes and has its KiCad file, take the file.
- `view --state` of a state that holds fewer bodies than the states `check` takes apart no longer fails with `KeyError: 'whole'`.
- `State.power_w` with a name that is no body of the scene is refused by every command, not by `heat` alone.
- New command [`agent3d board`](kicad.md#what-is-on-the-board): the components of a board with their fields and nets, for the [heat](kicad.md#heat-of-a-board).
- `Pair(…, "glued")`: what is glued together is no longer asked about each other when the product is taken apart, so `check` of a large glued assembly is faster. No answer changes.

## 28.12.2026: heat through a strip, and docstrings

- A command says on stderr when the model takes over 3 s to draw and the project does not use [`build()`](parts.md): two lines in `model3d.py` make every later run shorter by that time. The [block for `AGENTS.md`](../project-guide.md#the-block-for-a-projects-agentsmd) has it too.
- New [`conduction`](heat.md#heat-through-touching): the K/W for `Body.sink` from the layers of a strip, a pad and tape.
- [`build()`](parts.md) no longer refuses to cache a part whose docstring has a word like `open` or `time`. Look at stderr for `is built every time`: if it named such a word, the cache works now.

## 28.12.2026: what bodies meet is remembered

- `check` after an edit computes only the pairs of the parts that changed, also [without `--since`](ready.md). No answer changes.

## 28.12.2026: where a gap is short, and what a trial found

- A row of a short gap says [`at`](ready.md), the middle of its narrowest place.
- A `Screw` whose end stands out of a nut drawn with its tapping hole is no longer held by it: `apart:` and paths that take the screw out by itself [may turn from blocked or at risk to clear](declare.md#screws). Draw the thread as it is. A head that runs into its own `into` is still found.
- `check` and `strength` make the folder of `--report` (and `--fields`) before computing.
- `from agent3d import Pair`; [`cad.moved`](model3d.md) takes `id` and says what it takes.

## 28.12.2026: where sizes come from

- `check` lists in `no_source` the bought bodies without `Body(source=…)`: give the link to the drawing or `"calliper"`. No verdict changes. [More](ready.md).
- `check` and `printing` are two to four times faster; the first `check` after the update recalculates everything.

## 27.12.2026: progress without a terminal

- Long commands say on stderr which stage they are at, also when it is no terminal: keep stderr apart from the JSON of stdout.

## 27.12.2026: which state

- A command that needs one of several states says in its refusal which of them holds every body, first in `next`.

## 27.12.2026: tipping under a push

- New [`rest --push`](rest.md#a-push) with `--friction`: the force at which the thing tips or slides. No other answer changes.

## 27.12.2026: where an overlap is

- Every row of an overlap says [`at`](ready.md), a point inside the common solid. No verdict changes.

## 27.12.2026: a screw along any direction

- [`Screw.axis`](declare.md#screws) takes any vector: replace screws drawn as bodies, their `snaps` pairs and the bodies standing in for the screwdriver by records. With a tilted screw, disassembly also moves every body along its direction, both ways. Models with screws along the axes answer as before.

## 27.12.2026: `route` proposes a way for a wire

- New [`route`](route.md): points to paste into `cad.wire` and holes through printed walls for `cad.drill` (also new: the cylinder between two points). No answer of another command changes.

## 27.12.2026: heat by states and by touching

- [`heat`](heat.md) takes new declarations: [`State.power_w`](heat.md#loads-of-a-state), [`Body(sink=…)`](heat.md#heat-through-touching), `Body(surface_cm2=…)`, `Cooling(slot_mm=…, fan_pa=…, fan_w=…)`. Without them the temperatures are as before; options with a fan add `fan_flow_m3_h` and `openings_pa`: hold the pressure against the fan's curve.

## 27.12.2026: `check` asks whether every part is held

- A full `check` may get a new list, [`not_held`](ready.md): parts that leave the finished product with nothing taken off and that nothing declared holds. `good_to_print` is false meanwhile. Draw the fastening or declare the new `Pair(part, to, "held", why)`. No verdict changes.

## 27.12.2026: the order of assembly in pictures

- New [`picture --assembly`](picture.md#the-order-of-assembly): pages to print from the order that [`check`](ready.md) finds, refused unless it says `good_to_print` and the last full `check` of this version of the model passed.
- **The order of disassembly changed** (`disassemble`, `view`, `apart:`): the biggest body is taken only when nothing else is free. A short gap may now be listed with the other body as the moving one.
- **Wires no longer keep the order from being `good_to_print`:** a product with a [wire](wires.md) may now be good to print; excluded bodies and bodies without `Body` still forbid it.

## 27.12.2026: `check` says what has not been checked

- A full `check` ends with [`checks`](ready.md): which checking commands passed, what to look at and what to run for the model as it is. New optional `NOT_NEEDED` in `model3d.py`. The results are kept in `.cache/`: nothing run before the update is listed. No other answer changes.

## 27.12.2026: the page of `view`

- **The page of [`view`](picture.md#view-in-3d) is made for a phone.** It opens with the model alone; "Take apart" is one slider over the whole order, a tap on a body takes out that body or puts it back; "Findings (N)" holds the marks and the list, accepted gaps grey and not counted. The paths of requests are under "Other moves". The button that pulled all bodies apart at once is still in the top bar. Make the page again to get it.

## 27.12.2026: `check` asks whether it comes apart

- **Also asked:** a declared `group` is taken apart itself once it is out, and a state is asked apart unless another answers for all of it (in `results`: `in apart:…`). `glued` pairs join everything they chain into one body; a Pair of a body with itself is refused. `good_to_print` is false while something is `left_out`.

- **A full `check` of an existing project will suddenly get new problems.** It adds a request [`apart:state`](ready.md) for the states that hold most: bodies without a way out, and short or unknown gaps met on the way out, one row per move; gaps above 0 beside a body never measured go to `measure_first` instead (most often flat contacts that slide, and gaps meant by design: say those as `Pair(…, "slides", …)`). A sealed housing drawn in one piece with parts inside is `blocked`. Nothing you checked before changed its answer. Settle each row: change the design, measure, or [say what the two are to each other](declare.md#how-two-bodies-part-anyway) in the new `Scene(pairs=…)`: `glued`, `slides`, `snaps`, and `accepted` with the `gap_mm` you keep (move here what you accepted in comments). A path of several moves that a request of yours declares is [a way out](ready.md).
- The first full run takes longer, seconds to a minute or more with dozens of bodies; later runs only judge what changed. Add `.cache/` to `.gitignore` if it is not there.
- New [`check --stage look|layout`](ready.md) for an early design: the answer says what was not checked.
- `disassemble` names `knots`, takes two bodies that hold each other together, and finds ways of [several moves](ready.md); a step may hold `moves` and `request`.
- The page of [`view`](picture.md) always carries the order of disassembly and says whether it is good to print; it can take as long as that part of `check` the first time.

## 27.12.2026: a base for one pair

- New [`Body(base_mm={ID: (mm, why)})`](declare.md#a-base-for-one-pair): where a long part touches another over a short place, the pair may count shrinkage over the length you name. Without it answers do not change. `check` and `disassemble` list the bases in `declared_bases`.

## 27.12.2026: the colour of the plastic

- New [`Body(print_color=...)`](model3d.md#bodies): where `color` only tells bodies apart in pictures, give the plastic's own, and `export 3mf` stops making a plate for every shade. `parts` counts by it.
- `rest` gives `by_material_g`; [`picture --cut`](picture.md) answers `cut_seen`.

## 27.12.2026: take the initiative

- The guide says what an agent offers the person and when, without waiting to be asked ([Take the initiative](initiative.md)). Copy the new line of [the block](../project-guide.md#the-block-for-a-projects-agentsmd) into the project's `AGENTS.md`.

## 27.12.2026: `export step`

- [`agent3d export step`](export.md#export-step) writes the solids of a state for another CAD; [who owns the shape after that](export.md#after-the-hand-over).
- Fixed the same day: of two moves of one solid (left and right hubcap) both came out under one name.

## 27.12.2026: `Body.process`

- `made="printed"` has always meant printed with filament; now `Body.process` says so: `"filament"`, the default. Nothing to change in a project. Another process is refused until the tool knows its rules.

## 27.12.2026: what a newcomer stumbled over

- `check` names the bodies that no state holds in `never_installed`: a lid left out of every state is no longer passed over in silence. The minimal `model3d.py` has a state with the lid on.
- `measure_not_needed` is gone from the answer and the report: it called a guessed body 0.2 mm from a wall "not needed".
- An error in `model3d.py` prints to stderr only the project's own lines that led to it; a refusal by agent3d prints the reason alone.
- `rest` and `export mujoco` ask for `mass_g` alone where a body is not printed.

## 27.12.2026: a model lost by the CAD kernel

- A full run no longer fails when the CAD kernel loses a shape (`Null TopoDS_Shape`), which it does now and then without a fault of the model: the model is built once more, and stderr says so. Volumes were the same in every build that went through.

## 27.12.2026: print settings and plates

- New [`Body(print_settings=PrintSettings(...))`](printing.md#print-settings-of-a-body), instead of `fill`: the mass in `rest`, `parts`, `drop` and `export mujoco` is counted from walls, solid layers and infill, and `export 3mf` puts them into the file for PrusaSlicer. Move to it what you set by hand in the slicer and in `fill`, and give such a body `print_down`.
- **Changed for every project:** [`export 3mf`](printing.md#export-3mf) into a folder (the default) now writes a file per plate, material and colour, laid out on the bed, not a file per part; one part alone: `--body NAME`. The folder of an earlier export holds other 3MF files and is refused: remove them or name another `--out`.
- `parts` lists identical parts of different `Body.color` on their own lines.

## 27.12.2026: the page of `view` on a phone

- [`view`](picture.md): on a narrow screen the list of bodies has a light background at once, not only after a touch. The idle list of face, edge and vertex is gone, and the panel of layers no longer covers the slider of the exploded view. A click or a tap on a body shows its name. Make the page again to get it.

## 27.12.2026: falls

- New [`drop`](drop.md): is there enough soft travel before anything hard meets the floor, whichever way it falls, and what g that gives. Declare `Scene(drop=Drop(..., soft=(Soft(...),)))`. It replaces reading the soft layer off sections by eye. Existing answers and fingerprints of bodies do not change.

## 27.12.2026: the masses in `rest`

- [`rest`](rest.md) lists `bodies`: mass, share, centre of mass and source of every body, also when some masses are unknown. A script of your own that prints them is no longer needed. Nothing else changes.

## 27.12.2026: seats judged more strictly

- **A move off a seat in `check`** is now `at_risk` also beside a rib or lip that the first version of this rule passed as `clear` ([what stays hidden](ready.md)). Run the full check again if you took bodies out of `excluded` or accepted such a move today.
- **[`disassemble`](disassemble.md) takes the screws out first:** a part is no longer pulled off a thread. The order of steps may change.
- With one state declared, `--state` may be left out also when the project has a `Screw`.

## 27.12.2026: fields of view

- New [`sight`](sight.md): whether a camera or sensor sees past your own bodies, where its spot lies on the floor and how much is left at a table edge. Declare `Scene(sights=(Sight(...),))`; `picture --sight` draws the fields. Existing answers and fingerprints of bodies do not change.

## 27.12.2026: the shape of a body in a state

- **[`State(shapes={ID: solid})`](model3d.md#a-bodys-shape-in-a-state):** the body as it stands in that state, such as a soft part squeezed or buckled. Where a soft part is in `excluded` because it gives way, give it its shape in that state and remove it from `excluded`. Models without `shapes` answer as before.

## 27.12.2026: seats a move leaves, `mated` on a path

- **A part lifted off its support is no longer `at_risk` with `gap_mm: 0`** on a straight path of `check` and in `disassemble`: the gap is measured once the move has left the seat ([how](ready.md)). Before you drop an accepted `at_risk` of such a seat, look at its row in `seats` (`check --request NAME`): `required_mm` says how low a lip or a rib beside the seat stays unseen ([limits](ready.md)); look for one in the model. Where a pair is still `at_risk`, its `gap_mm` is now a real shortage.
- **`mated` acts on straight paths of `check`** ([how](declare.md#overlaps-as-assembled-and-mated)): a pair that comes apart is free, one that drags through the other is `at_risk`, one whose overlap grows is `blocked`. Remove a body from `excluded` of a state where it was excluded only because its `mated` overlap locked a move. A screw moved alone comes out of its thread along its axis; anything else moved against a thread is `blocked`, as before. [`disassemble`](disassemble.md) takes a pair apart only when nothing new is passed at all (before: up to 1 % more than at rest). [`challenge`](challenge.md) does not challenge mated pairs.

## 27.12.2026: wires

- New [`cad.wire`](wires.md): a tube through your points as a body of the assembly; `check` answers `wire:ID` about bend and length and lists the lengths in `wires`; `parts` buys them; `picture --problem wire:ID` marks the place. If you drew wires as solids of your own, replace them and remove them from `excluded`: `disassemble` leaves them out by itself. Name connectors, not printed walls, as `ends`. Models without wires answer as before; the first `--since` after the update recalculates everything once.

## 27.12.2026: tolerance chains

- New [`stack`](stack.md): whether the deviations of several parts add up to a lid that does not close or a battery that rattles. Declare `Scene(chains=(Chain(...),))`; `Body(size_tol_mm=…)` gives your own ± of a part. The project names the bodies of each loop in order. Existing answers and fingerprints of bodies do not change.

## 27.12.2026: layers on the 3D page

- **[`strength --fields FILE.npz`](strength.md#the-stress-fields)** keeps the stress fields; [`picture --fields`](picture.md#a-stress-map) and `view --fields` draw them.
- **[`view --show REPORT`](picture.md#view-in-3d)** puts the findings of `check` and `strength` on the model and moves the bodies along the checked paths and the order of `disassemble`. The page has the explode button now.
- **[`view --show heat.json`](picture.md#temperatures)** colours the bodies by the temperatures of `heat --json`.
- Nothing existing changes. A report of `check` made before the update counts as older than the model until the next run.

## 27.12.2026: heat

- New [`heat`](heat.md): how warm the air in a housing and its hot bodies get, and what helps. Declare `power_w` and `max_c` of the bodies and `Scene(heat=Enclosure(...))`. Other answers do not change, but the new packages (`ht`, `fluids`) count as another tool: the first `--since` after the update recalculates everything once.

## 27.12.2026: the model for a simulator

- **[`agent3d export mujoco`](export.md)** writes the MuJoCo model of a state: rigid bodies, masses and inertia from the solids, contact shapes, and the hinges declared with `Hinge` in `Scene(hinges=…)`. Replace a hand-written description of bodies and masses for MuJoCo with an include of it; friction, motors and control stay in your own file. Nothing else changes.

## 27.12.2026: before printing

- New [`printing`, `export 3mf` and `parts`](printing.md). Declare `PRINTER = Printer(...)` in `model3d.py` if the bed or the nozzle is not 220×220×250 and 0.4, and add the line about printing to [the block in `AGENTS.md`](../project-guide.md#the-block-for-a-projects-agentsmd). Existing answers and reports do not change.

## 27.12.2026: the version of a body no longer changes by itself

- `geometry` in reports is now taken from the measured faces, edges and corners (to 0.00001 mm): the same model gives the same reports in every run, and `--since` carries its answers over. The first run after the update recalculates everything once; commit the reports after it.

## 27.12.2026: answers that could be read as a pass

- **`check --variant NAME` answers about the edited build,** as the other commands do: `summary`, `problems`, `results`, `measure_first` at the top, `variant` is the name, `changes` is against the ordinary build. Before, the top was about the ordinary build. A script that read `variant.summary`, `variant.problems` or `variant.results` reads them at the top now. A `--report` of a variant holds the edited build; `--since` carries nothing out of it.
- **`strength` names in `not_judged`** the bodies computed with a loaded group that no limit of the case names. Name them in `limits`: until then nobody has said whether they hold.
- A state that names not all bodies gave `KeyError` in `check`; its `assembled:` request is `unknown` now.
- A shortened option is refused: write it whole.

## 27.12.2026: the guide moved into pages

- The guide is in English, one page per command; [its entry](../project-guide.md) keeps the old path, links to the old sections no longer lead anywhere.
- Replace [the block in `AGENTS.md`](../project-guide.md#the-block-for-a-projects-agentsmd) with the new one, keeping your project's own rules.

## 27.12.2026: strength recalculated, no more extras

- **Install:** replace `agent3d[all]` (or another extra) in `pyproject.toml` with `agent3d`, then `uv lock --upgrade-package agent3d && uv sync`.
- **The strength calculation was rewritten (NGSolve): recalculate all earlier strength reports** (`uv run agent3d strength --report strength.json`). Do not trust earlier numbers for bodies with a stop: the force was applied at the point `at` (on a wide pad the error was a quarter, on a narrow support several times).
- **A stop between bodies needs no point:** `Joint(a, b, kind="stop")`, without `at`, `radius` and `gap_mm`. An old record is accepted if the declared gap (0 if not given) differs from the drawn one by at most 0.05 mm (`note` in the answer), otherwise `unknown`. Several stops of one pair of bodies are one record. A stop on the ground did not change.
- **A new strength verdict `at_risk`.** A script that counts everything but `exceeded` and `unknown` as a pass needs a fix. How far to trust the numbers: [accuracy](strength.md#accuracy).
- New `unknown`s where there was an answer before (bodies overlap as drawn, a contact is missed, no convergence, no memory, joints on one area): see [verdicts](strength.md#verdicts).

## 27.12.2026: sheets of pictures, drawings, turning

- [`SHEETS`](picture.md#sheets-of-several-views) in `model3d.py` and repeated `--from` put several labelled views on one sheet. Replace your own sheet scripts with them. `agent3d list` names the sheets in `sheets`.
- **The command `sheets` is now [`agent3d drawings`](drawings.md)**, so as not to confuse it with sheets of pictures. Change it in `AGENTS.md`, CI and scripts. The answer key `sheets` became `drawings`, the default folder `<model>-drawings`, the module `agent3d.drawings`.
- `Step` got `angle_deg`, `about`, `turn_axis`: [paths with turning](declare.md#paths-with-turning). Straight paths and their answers did not change.
- A wrong step of a path (bad axis, no travel, `about` without `angle_deg`) is now rejected when the project is read, naming the request, path and step number.
- In the answer over all models with `--report` the folder is named once, in `report`; `notes` no longer holds the reports of the models.
- The first run after an update computes everything again.

## 27.12.2026: the new command line

Several models in a project, `--params` in all commands, pictures and view. One move, step by step:

1. **Update the package** (no extras, see above).
2. **Change the commands** in `AGENTS.md`, CI and scripts. Old names do not work; the tool says what to type instead.

| Was | Now |
|---|---|
| `agent3d check --run-all …` | `agent3d check …` |
| `agent3d strength --run-all …` | `agent3d strength …` |
| `agent3d check --pattern 'service:*'` | `agent3d check --request 'service:*'` |
| `agent3d check --list` | `agent3d list` |
| `agent3d strength --list` | `agent3d list` |
| a loop over model files with a report each | `agent3d check --report reports/checks` |
| `agent3d disassemble closed` | `agent3d disassemble --state closed` |
| `agent3d rest closed` | `agent3d rest --state closed` |
| `agent3d sheets drawings` | `agent3d drawings --out drawings` |
| `agent3d picture view.png` | `agent3d picture --out view.png` |
| `agent3d picture view.png --only 'lid*'` | `agent3d picture --out view.png --body 'lid*'` |
| `agent3d view model.html` | `agent3d view --out model.html` |

Find what to change:

```sh
git grep -nE -e '--run-all|--pattern|--only|--list|agent3d (rest|disassemble|sheets|picture|view) |answers|not_clear|not_within_limit|disagreements|missed_faults|not_verified'
```

3. **Fix the reading of answers,** if a script reads them.

| Was in the answer | Now |
|---|---|
| `answers` (`check --request`) | `details` |
| `not_clear` (`check`) | `problems`; whole: `details` with `--request` |
| `not_within_limit` (`strength`) | `problems`; whole: `details` with `--case`, `--body` |
| `measure_not_needed` | only with `--request` and in the report |
| `measure_first`: `requests`, `spare_mm`, `towards`, `spare_of_both`, `overlap_as_modelled` | `helps_requests`, `may_grow_mm`, `towards_body`, `shared_with_other`, `already_overlaps_in` |
| all models: `not_clear`, `models.NAME` | `problems` with a `model` column, `models` a table, `changes`, `notes` |
| `challenge`: `disagreements`, `missed_faults`, `not_verified` | `problems` with `result` `disagreement`, `missed_fault`, `not_verified`; whole: `details` |
| `challenge`: `challenged` | `summary.challenged` (a number); per request: `details` |

- **A terminal now gets text,** not JSON; a pipe or a file still gets JSON, `--json` asks for it.
- **The answer is short:** `summary`, `problems`, the rest, `results` last. Evidence only with `--request` and in the report. The form of a `--report` file is the same (plus `measure_first` and `measure_not_needed`), `--since` reads earlier reports. `params` is in the answer only if given.
- **New keys:** `verdict` of `challenge` and `disassemble`, `without_faults` of `challenge`, `next`, `folder` of drawings, `hidden` of `view`, `position` in positions of `rest`, `compared_with_variant`. `strength` without declared cases has `note`.
- **`check`:** no `workers` key; `changes` only if there was something to compare with.
- **`strength`:** the answer about one pair has the same form as about all, `limitation` at the top instead of `note` in records. `--report` with `--case` and `--body` writes a report of the run. A pair that cannot be computed is `unknown` with code 0, not code 2.

4. **Several models** of one project: move the build into [`MODELS`](model3d.md#several-models) instead of identical files, remove `load()` and the wrapper files, replace the loop with one command with `--report FOLDER`. An earlier report `name.json` fits into that folder as is. Rename a module variable `MODELS` that meant something else.
5. **Recalculate reports:** all strength reports. Do not trust reports and answers of `--run-all --params` of the earlier version: they were about the build of `load()`, not of `--params`, and `--variant` edited the build of `load()` too. The `assembly` block is gone: to compare with the usual build, give its report to `--since`.
6. **Replace your own picture scripts** with [`picture` and `view`](picture.md).
7. **Replace the block in `AGENTS.md`** with [the current one](../project-guide.md#the-block-for-a-projects-agentsmd).

Also: `strength` got `--params` and [`--workers`](strength.md#running); all commands accept `--variant`, `--workers` and `--timeout`; `build()` returns a part from its cache file on the first build too.

## The move to agent3d

`model-assembly-checker` became `agent3d`: one package, one command. No old names remain.

| Was | Now |
|---|---|
| dependency `model-assembly-checker[…]`, repository `aadegtyarev/model-assembly-checker` | `agent3d`, repository `aadegtyarev/agent3d` |
| `from model_assembly_checker import …`, `model_assembly_checker.cad`, `.build`, `.boxes` | `from agent3d import …`, `agent3d.cad`, `.build`, `.boxes` |
| `model_assembly_checker.assembly.…` | `agent3d.checks.…` |
| `model_assembly_checker.sheet`, `.dimensions` | `agent3d.drawings.sheet`, `agent3d.drawings.dimensions` |
| the file `checks.py` | `model3d.py` |
| `assembly-check` with `--list`, `--run-all`, `--request`, `--pattern` | `agent3d check`, `agent3d list` |
| `assembly-check --disassemble STATE` | `agent3d disassemble --state STATE` |
| `assembly-check --challenge` | `agent3d challenge` |
| `assembly-check --rest STATE` | `agent3d rest --state STATE` |
| `assembly-check --drawings FOLDER` | `agent3d drawings --out FOLDER` |
| `strength-check` | `agent3d strength`, `agent3d list` |

From the root of the project:

1. Replace the dependency:

   ```sh
   uv remove --dev model-assembly-checker
   uv add --dev "agent3d @ git+https://github.com/aadegtyarev/agent3d"
   ```

2. Rename the project's file where it lies: `git mv checks.py model3d.py` (outside git, `mv`). Its contents (`load`, `assemble`, `PARAMETERS`, `VARIANTS`) do not change.
3. Find everything with old names and replace by the table (code, CI, scripts, documents). Leave records of past calculations (version, issue number, old command) alone:

   ```sh
   git grep -nE 'model[_-]assembly[_-]checker|assembly-check|strength-check|checks\.py|(from|import) checks\b'
   ```

   Replace `from checks import …` in your files with `from model3d import …`.
4. Replace the block about assembly checks in `AGENTS.md` with [the current one](../project-guide.md#the-block-for-a-projects-agentsmd).
5. Check: `uv run agent3d check --report checks.json`. Repeat for each project with its `--project` and report. The first run with an earlier report in `--since` computes everything again (`recalculated_all`); the cache of parts is built once more.

## Before the move

Names here are the current ones.

- **27.12.2026:** touching of turned bodies no longer gives `unknown` "the triangles overlap and the solids do not" (recalculate such reports and remove workaround gaps and turns); new [`rest`](rest.md), [`drawings`](drawings.md) and [`challenge`](challenge.md); `free` in strength now names every body without a rigid path to the ground, those held by stops only too.
- **26.12.2026:** do not trust earlier `clear`s for moving round or filleted bodies, check again: an old version could pass a body through a wall. New `assembled:` requests, `disassemble`, `measure_first` and the [`Screw`](declare.md#screws) record. To move to it, make a record per screw with its old ID and remove its body, its lines in `installed` and `mated`, its screwdriver access requests and its `Joint`s; keep it in `absent` of states where it is out. Describing by hand still works.
- **26.12.2026, strength:** joined bodies are computed together if one is joined to the ground, so declare everything that holds each body of the group; patches of joints are checked (patches of one body with common nodes are allowed only across the thickness of a layer, a support's patch must not reach joints and stops); a stop waits for its gap for one body too, so do not trust earlier `within_limit` for bodies with a stop; a gap that disagrees with the geometry is `unknown` and the direction of a stop comes from the faces (check `direction`); joints are in `joints`, the top-level `stop` and `gap` are gone.
- Take bought parts from [ready sets](parts.md#fasteners-and-bearings), screws with the full diameter of the shank.
