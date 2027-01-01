"""`agent3d rules`: the rules for every agent that works on the model, kept in the project's AGENTS.md."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
from importlib import metadata
from pathlib import Path

from agent3d.answer import BAD_REQUEST, Refusal

TEXT = Path(__file__).parent.parent / "rules.md"
BLOCK = re.compile(r"<!-- agent3d rules (\S+) -->\r?\n(?:(?!<!-- agent3d rules ).)*?<!-- /agent3d rules -->(?:\r?\n)?", re.S)
"""a block: never across another start marker, so a lone one left in the file costs no text"""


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


def _read(file):
    """The text as it is, line ends kept."""
    with open(file, encoding="utf-8", newline="") as text:
        return text.read()


def stale(project):
    """None when the agents' file holds the rules of this version (or cannot be read); else the
    line that says what to do."""
    file = agent_file(project)
    try:
        found = BLOCK.search(_read(file)) if file.is_file() else None
    except (OSError, UnicodeDecodeError):
        return None
    if found and found.group(1) == _version():
        return None
    return (f"{file.name}: the rules of agent3d for agents are {f'of {found.group(1)}' if found else 'missing'}"
            " → uv run agent3d rules --write")


def write(project):
    """Put the rules into the agents' file, in place of an older block; the rest stays. The file."""
    file = agent_file(project)
    try:
        old = _read(file) if file.is_file() else ""
        end = "\r\n" if "\r\n" in old else "\n"  # the file's own line ends
        text = block().replace("\n", end)
        new = (BLOCK.sub(lambda _: text, old, count=1) if BLOCK.search(old)
               else old.rstrip("\r\n") + end * 2 * bool(old) + text)
        with open(file, "w", encoding="utf-8", newline="") as out:
            out.write(new)
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(BAD_REQUEST, f"{file}: the rules cannot be written ({error})") from None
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
