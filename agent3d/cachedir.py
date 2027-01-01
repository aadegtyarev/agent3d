"""Where the cache of a model folder lives: `.cache/` beside model3d.py, and in a linked git
worktree the `.cache/` of the same folder in the main checkout, so that a fresh worktree is not
cold. What is kept there is keyed by content, except the journal, which stays in the worktree."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
from pathlib import Path


def cache_of(folder):
    """The cache folder of a model folder. The local one when the folder is not in a linked
    worktree, the main checkout is bare or missing, or its cache cannot be written."""
    folder = Path(folder).resolve()
    local = folder / ".cache"
    for root in (folder, *folder.parents):
        git = root / ".git"
        if git.is_file():
            shared = _main(git, root, folder)
            return shared or local
        if git.exists():
            break
    return local


def shared(folder):
    """May another worktree use the cache of the folder: it is one, or the main checkout has some?"""
    folder = Path(folder).resolve()
    if cache_of(folder) != folder / ".cache":
        return True
    return any((root / ".git" / "worktrees").is_dir() and any((root / ".git" / "worktrees").iterdir())
               for root in (folder, *folder.parents))


def _main(git, root, folder):
    """The cache of the folder in the main worktree of a linked one, or None."""
    try:
        gitdir = Path(git.read_text(encoding="utf-8").split("gitdir:", 1)[1].strip())
        gitdir = (root / gitdir).resolve()
        common = (gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()).resolve()
        if common.name != ".git" or not common.is_dir():  # bare, or not the common folder
            return None
        cache = common.parent / folder.relative_to(root) / ".cache"
        cache.mkdir(parents=True, exist_ok=True)
        return cache if os.access(cache, os.W_OK) else None
    except (OSError, IndexError, ValueError):
        return None
