"""What the commands share: the asked build, a selection by name or pattern,
and the commands an answer suggests."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import shlex
from fnmatch import fnmatch

from . import project
from .answer import BAD_REQUEST, NOT_FOUND, Refusal
from .checks import variants

SOURCE = "git+https://github.com/aadegtyarev/agent3d"


def build(module, args):
    """(scene, states, requests) of the asked build, --variant applied."""
    scene, states, requests = project.read(module, args.params, args.model)
    if args.variant is not None:
        edits = variants.edits(module, args.variant)
        scene = variants.apply(scene, edits)
        requests = variants.apply_to_requests(requests, edits)
    return scene, states, requests


def select(names, wanted, what):
    """The names that are asked for, all when none is. A name that matches
    exactly wins over a pattern; what matches nothing is a mistake."""
    if not wanted:
        return list(names)
    chosen, missing = set(), []
    for one in wanted:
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


def command_line(args, command, *more, variant=True):
    """A command about the same build, ready to run."""
    build_of = (("--project", None if args.project == "." else args.project),
                ("--model", args.model),
                ("--params", json.dumps(args.params) if args.params else None),
                ("--variant", args.variant if variant else None))
    words = [word for flag, value in build_of if value is not None for word in (flag, value)]
    return shlex.join(["agent3d", command, *words, *more])


def extra(command, name, error):
    """The refusal of a command whose libraries are not installed."""
    return Refusal(BAD_REQUEST, f"{command} needs the extra [{name}]: {error}",
                   next=[shlex.join(["uv", "add", "--dev", f"agent3d[{name}] @ {SOURCE}"])])
