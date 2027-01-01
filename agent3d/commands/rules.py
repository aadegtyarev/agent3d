"""`agent3d rules`: the rules for every agent that works on the model, kept in the project's AGENTS.md."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
from importlib import metadata
from pathlib import Path

TEXT = Path(__file__).parent.parent / "rules.md"
BLOCK = re.compile(r"<!-- agent3d rules (\S+) -->\n.*?<!-- /agent3d rules -->\n?", re.S)


def _version():
    try:
        return metadata.version("agent3d")
    except metadata.PackageNotFoundError:  # run from the sources
        return "source"


def block():
    """The rules between markers that name the version of the tool."""
    return f"<!-- agent3d rules {_version()} -->\n{TEXT.read_text(encoding='utf-8')}<!-- /agent3d rules -->\n"


def agent_file(project):
    """The file the agents of the project read: the nearest AGENTS.md (else CLAUDE.md) from the
    project's folder up to the root of its repository; none: AGENTS.md at that root."""
    folder = Path(project).resolve()
    folder = folder if folder.is_dir() else folder.parent
    for one in (folder, *folder.parents):
        for name in ("AGENTS.md", "CLAUDE.md"):
            if (one / name).is_file():
                return one / name
        if (one / ".git").exists():
            return one / "AGENTS.md"
    return folder / "AGENTS.md"


def stale(project):
    """None when the agents' file holds the rules of this version; else the line that says what to do."""
    file = agent_file(project)
    found = BLOCK.search(file.read_text(encoding="utf-8")) if file.is_file() else None
    if found and found.group(1) == _version():
        return None
    return (f"{file.name}: the rules of agent3d for agents are {f'of {found.group(1)}' if found else 'missing'}"
            " → uv run agent3d rules --write")


def write(project):
    """Put the rules into the agents' file, in place of an older block; the rest stays. The file."""
    file = agent_file(project)
    old = file.read_text(encoding="utf-8") if file.is_file() else ""
    new = (BLOCK.sub(lambda _: block(), old, count=1) if BLOCK.search(old)
           else old.rstrip("\n") + "\n\n" * bool(old) + block())
    file.write_text(new, encoding="utf-8")
    return file


def rules(args):
    """Answers: the rules that every agent working on the model follows (mandatory; a brief for a
    sub-agent carries them). --write puts them into the project's AGENTS.md: the nearest AGENTS.md,
    else CLAUDE.md, from the project up to the root of its repository (none: a new AGENTS.md
    there), between markers that name the version, in place of an older block; the rest of the
    file stays. `quick` and `ready` say when the block is missing or older than the tool."""
    if args.write:
        return {"wrote": str(write(args.project))}
    args.brief = lambda record: record["rules"]
    return {"file": str(agent_file(args.project)), "rules": block()}
