"""The guide and the README: the commands parse with the real parser, a whole
model3d.py of an example runs, and the links between the pages lead somewhere."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent3d import cli

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "agent3d/project-guide.md"
PAGES = [ENTRY, *sorted((ROOT / "agent3d/guide").glob("*.md")), ROOT / "README.md"]


def split(path):
    """(prose lines, [(language, code)]) of a page."""
    prose, blocks, block = [], [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        fence = line.strip()
        if block is None and fence.startswith("```"):
            block = (fence[3:], [])
        elif block and fence == "```":
            blocks.append((block[0], "\n".join(block[1])))
            block = None
        elif block:
            block[1].append(line)
        else:
            prose.append(line)
    return prose, blocks


def commands(path):
    """Every `agent3d …` command line of a page, in blocks and in the text."""
    prose, blocks = split(path)
    found = [line.strip() for _, code in blocks for line in code.splitlines()]
    for line in prose:
        if path.name == "updates.md" and line.startswith("|"):
            line = line.split("|")[-2]  # the column of the current names
        found += re.findall(r"`((?:uv run )?agent3d [^`]*)`", line)
    found = [line.removeprefix("uv run ") for line in found]
    return [line for line in found if line.startswith("agent3d ") and "…" not in line and "COMMAND" not in line]


def anchors(path):
    """The anchors GitHub makes of the headings of a page."""
    found = []
    for line in split(path)[0]:
        if re.match("#+ ", line):
            title = line.lstrip("#").strip().lower()
            slug = re.sub(r"[^\w\- ]", "", title).replace(" ", "-")
            found.append(f"{slug}-{found.count(slug)}" if slug in found else slug)
    return found


class Documents(unittest.TestCase):
    def test_every_command_parses(self):
        names = set(cli.COMMANDS)
        lines = [(path.name, line) for path in PAGES for line in commands(path)]
        self.assertGreater(len(lines), 40)
        for page, line in lines:
            words = shlex.split(line, comments=True)[1:]
            with self.subTest(page=page, line=line):
                self.assertIn(words[0], names)
                # A command named alone, or its help.
                if words[1:] not in ([], ["--help"]):
                    args, unknown = cli.parser().parse_known_args(words)
                    self.assertEqual(unknown, [])
                    if args.params:
                        self.assertIsInstance(json.loads(args.params), dict)

    def test_every_whole_model3d_of_the_guide_runs(self):
        files = [code for path in PAGES for language, code in split(path)[1]
                 if language == "python" and re.search(r"^(def load\(|MODELS = )", code, re.M)]
        self.assertEqual(len(files), 2)
        for code in files:
            with self.subTest(code.splitlines()[0]), tempfile.TemporaryDirectory() as folder:
                Path(folder, "model3d.py").write_text(code, encoding="utf-8")
                run = subprocess.run([sys.executable, "-m", "agent3d.cli", "check",
                                      "--project", folder], capture_output=True, text=True,
                                     cwd=ROOT)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual(json.loads(run.stdout).get("failed", []), [])

    def test_every_link_and_anchor_resolves(self):
        for path in PAGES:
            for target in re.findall(r"\]\(([^)\s]+)\)", "\n".join(split(path)[0])):
                if "://" in target:
                    continue
                file, _, anchor = target.partition("#")
                page = (path.parent / file).resolve() if file else path
                with self.subTest(page=path.name, link=target):
                    self.assertTrue(page.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(page))

    def test_the_entry_is_short_and_links_every_page(self):
        text = ENTRY.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 200)
        for page in (ROOT / "agent3d/guide").glob("*.md"):
            with self.subTest(page.name):
                self.assertIn(f"(guide/{page.name}", text)


if __name__ == "__main__":
    unittest.main()
