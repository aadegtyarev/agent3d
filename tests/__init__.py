# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
"""Commands answer in text; most tests read JSON, so what they run asks for it once, here:
`--json` is added to every run of agent3d.cli unless the test says --text, --json or --help."""
import subprocess

from agent3d import cli

_TEXT = {"--json", "--text", "--help", "-h"}


def _with_json(argv):
    argv = list(argv)
    return argv if _TEXT & set(argv) or argv[-1:] == ["agent3d.cli"] else [*argv, "--json"]


_main, _run = cli.main, subprocess.run
cli.main = lambda argv=None: _main(None if argv is None else _with_json(argv))
subprocess.run = lambda args, *rest, **kw: _run(
    _with_json(args) if isinstance(args, list) and "agent3d.cli" in args else args, *rest, **kw)
