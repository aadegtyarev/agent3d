# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
"""Commands answer in text; most tests read JSON, so what they run asks for it once, here:
`--json` is added after the command of every run of agent3d.cli unless the test says --text, --json or --help."""
import atexit
import os
import shutil
import subprocess
import tempfile

from agent3d import cli

_TEXT = {"--json", "--text", "--help", "-h"}


def _with_json(argv):
    """--json right after the command (what follows the NAME of `run` is the plugin's)."""
    argv = list(argv)
    first = argv.index("agent3d.cli") + 1 if "agent3d.cli" in argv else 0
    return argv if _TEXT & set(argv) or first >= len(argv) else [*argv[:first + 1], "--json", *argv[first + 1:]]


_main, _run = cli.main, subprocess.run
cli.main = lambda argv=None: _main(None if argv is None else _with_json(argv))
subprocess.run = lambda args, *rest, **kw: _run(
    _with_json(args) if isinstance(args, list) and "agent3d.cli" in args else args, *rest, **kw)

# The lock of heavy runs (forking.py) is in the user cache: a test never waits for another run.
_CACHE, _RUN = tempfile.mkdtemp(prefix="agent3d-test-cache-"), os.getpid()
os.environ["XDG_CACHE_HOME"] = _CACHE
# Removed when the run ends; not by a forked child that exits normally.
atexit.register(lambda: os.getpid() == _RUN and shutil.rmtree(_CACHE, ignore_errors=True))
