#!/usr/bin/env python3
"""Check SDD spec front matter and the artifact map before publishing.

Usage: python3 check_specs.py [--root .] [--specs specs] [--map specs/artifacts.yaml]

- every Markdown spec (README.md and templates/ skipped) starts with front matter
  that parses as YAML and has id, title, status, area and artifact;
- status is one of draft, agreed, implemented, verified;
- every source in the artifact map exists, and a Markdown source's
  artifact.section and artifact.title match the map;
- every spec is in the map.
Needs PyYAML. Exit code 1 on any error.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import re
import sys
from pathlib import Path

import yaml

STATUSES = {"draft", "agreed", "implemented", "verified"}
REQUIRED = ("id", "title", "status", "area", "artifact")


def front_matter(path):
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or text.count("---\n") < 2:
        raise ValueError("no front matter")
    meta = yaml.safe_load(text.split("---\n", 2)[1])
    if not isinstance(meta, dict):
        raise ValueError("front matter is not a mapping")
    missing = [k for k in REQUIRED if not meta.get(k)]
    if missing:
        raise ValueError("missing " + ", ".join(missing))
    if meta["status"] not in STATUSES:
        raise ValueError(f"unknown status {meta['status']!r}")
    return meta


def _twice(specs):
    """An id of a requirement or a decision defined more than once: two parallel branches took the same."""
    seen, errors = {}, []
    for path in sorted(specs.rglob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found = re.match(r"- \[([RD]-[A-Z0-9-]+)\]", line)
            if found and found[1] in seen:
                errors.append(f"{path.name}:{number}: {found[1]} is defined again (first {seen[found[1]]})")
            elif found:
                seen[found[1]] = f"{path.name}:{number}"
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--specs", default="specs")
    ap.add_argument("--map", default="specs/artifacts.yaml")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    errors, metas = [], {}
    for path in sorted((root / args.specs).rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        if path.name == "README.md" or "templates" in path.parts:
            continue
        try:
            metas[rel] = front_matter(path)
        except (ValueError, yaml.YAMLError) as e:
            errors.append(f"{rel}: {e}")

    amap = yaml.safe_load((root / args.map).read_text(encoding="utf-8")) or {}
    mapped = set()
    for item in amap.get("artifacts", []):
        src = item.get("source", "")
        mapped.add(src)
        if not (root / src).exists():
            errors.append(f"{args.map}: {src} does not exist")
            continue
        meta = metas.get(src)
        if meta is None and src.endswith(".md"):
            try:
                meta = front_matter(root / src)
            except (ValueError, yaml.YAMLError) as e:
                errors.append(f"{src}: {e}")
        art = (meta or {}).get("artifact") or {}
        if meta and (art.get("section"), art.get("title")) != (item.get("section"), item.get("title")):
            errors.append(f"{args.map}: section or title of {src} differs from its front matter")
    errors += [f"{src}: not in {args.map}" for src in sorted(set(metas) - mapped)]
    errors += _twice(root / args.specs)

    print("\n".join(errors) or "ok")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
