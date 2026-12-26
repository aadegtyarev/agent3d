"""What both commands return: exit codes, refusals and the JSON on stdout."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import traceback

ANSWERED = 0
"""the request was answered"""
NOT_FOUND = 1
"""there is no such request or variant"""
BAD_REQUEST = 2
"""the request or the run is wrong"""
DOUBTED = 3
"""a second check did not confirm the answers (assembly-check --challenge)"""

_STATUS = {NOT_FOUND: "not_found", BAD_REQUEST: "invalid_request"}


class Refusal(Exception):
    """A request the command does not answer, with the reason for the agent."""

    def __init__(self, code, reason, **fields):
        super().__init__(reason)
        self.code = code
        self.record = dict(fields, status=_STATUS[code], reason=reason)


def emit(record):
    print(json.dumps(record, ensure_ascii=False, indent=2))


def run_command(command, args):
    """The exit code of a command. Whatever goes wrong, stdout is an answer:
    a failure says so in JSON, its traceback goes to stderr."""
    try:
        code = command(args)
    except Refusal as refusal:
        emit(refusal.record)
        return refusal.code
    except (Exception, SystemExit) as error:
        traceback.print_exc()
        emit(dict(status=_STATUS[BAD_REQUEST], reason=f"{type(error).__name__}: {error}"))
        return BAD_REQUEST
    return code or ANSWERED
