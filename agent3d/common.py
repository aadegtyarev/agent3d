"""What the commands share: the asked build, a selection by name or pattern,
and the commands an answer suggests."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import json
import shlex
from fnmatch import fnmatch

from . import project
from .answer import BAD_REQUEST, NOT_FOUND, Refusal  # noqa: F401 (callers)
from .checks import runner, variants
from . import forking
from .forking import WORKERS



def options(args):
    """What runner takes from the command line."""
    return dict(workers=args.workers or WORKERS, timeout=args.timeout or runner.TIMEOUT)


def build(module, args):
    """(scene, states, requests) of the asked build, --variant applied. The command reads the model
    once: what `args` (and the copies of it) already built for the same asking is given again."""
    asking = (getattr(module, "__file__", None), args.params, args.model, args.variant)
    if getattr(args, "built", (None,))[0] == asking:
        return args.built[1]
    scene, states, requests = project.read(module, args.params, args.model)
    if args.variant is not None:
        edits = variants.edits(module, args.variant)
        scene = variants.apply(scene, edits)
        states = variants.apply_to_states(states, edits)
        requests = variants.apply_to_requests(requests, edits)
    if forking.ESTIMATING == "build":  # the model is built: what follows is counted
        forking.ESTIMATING = "count"
    args.built = asking, (scene, states, requests)
    return scene, states, requests


def select(names, wanted, what, commas=False):
    """The names that are asked for, all when none is. A name that matches
    exactly wins over a pattern; with `commas` a comma list is each item apart (not
    inside [...]); what matches nothing is a mistake."""
    if not wanted:
        return list(names)
    chosen, missing = set(), []
    for one in (item for text in wanted for item in (
            re.split(r",(?![^\[]*\])", text) if commas and text not in names else [text])):
        found = [one] if one in names else [name for name in names if fnmatch(name, one)]
        chosen.update(found)
        if not found:
            missing.append(one)
    if missing:
        raise Refusal(NOT_FOUND, f"no {what} of this project matches", **{what: missing})
    return [name for name in names if name in chosen]


def one_model(module, args, *options):
    """Refuse what is of one model when all MODELS are asked."""
    given = [option for option in options if getattr(args, option)]
    if given:
        raise Refusal(BAD_REQUEST, f"--{given[0]} is of one model: name it with --model",
                      models=sorted(module.MODELS))


def _option(flag, value):
    """One option as typed; a value that begins with a dash must be attached."""
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def command_line(args, command, *options, rest=()):
    """A command about the same build, ready to run; options are (flag, value), rest the
    positional words after them (`--` first when one begins with a dash)."""
    build_of = (("--project", None if args.project == "." else args.project),
                ("--model", args.model),
                ("--params", json.dumps(args.params) if args.params else None),
                ("--variant", args.variant))
    words = [word for flag, value in (*build_of, *options) if value is not None
             for word in _option(flag, value)]
    dash = ["--"] * any(word.startswith("-") for word in rest)
    return shlex.join(["agent3d", *command.split(), *words, *dash, *rest])
