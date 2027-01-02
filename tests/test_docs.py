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
import tomllib
import unittest
from pathlib import Path

import agent3d
from agent3d import cli
from agent3d.options import GONE, OPTIONS

HISTORY = {"--stage": 0, "--run-all": 0, "--pattern": 0}
"""options of `check` that the updates tell of"""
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


def whole(code):
    """A block that is a model3d.py by itself."""
    return bool(re.search(r"^(def load\(|MODELS = )", code, re.M))


def step_files(folder):
    """The STEP files of the product that the example of the entry is about."""
    from build123d import Pos, export_step
    from agent3d import cad
    holes = ((8, 8), (52, 32))
    tray = cad.box(0, 60, 0, 40, 0, 20) - cad.box(2, 58, 2, 38, 2, 21)
    lid = cad.box(0, 60, 0, 40, 20, 22)
    for x, y in holes:
        tray += Pos(x, y, 0) * cad.cylinder(7, 2, 20)
        tray -= Pos(x, y, 0) * cad.cylinder(2.5, 10, 20)
        lid -= Pos(x, y, 0) * cad.cylinder(3.4, 20, 22)
    folder.mkdir()
    for name, shape in dict(tray=tray, lid=lid, board=cad.box(14, 46, 8, 32, 2, 3.6)).items():
        export_step(shape, str(folder / f"{name}.step"))


def commands(path):
    """Every `agent3d …` command line of a page, in blocks and in the text."""
    prose, blocks = split(path)
    found = [line.strip() for _, code in blocks for line in code.splitlines()]
    for line in prose:
        if path.name == "updates.md" and line.startswith("|"):
            line = line.split("|")[-2]  # the column of the current names
        found += re.findall(r"`((?:uv run )?agent3d [^`]*)`", line)
    found = [line.removeprefix("uv run ") for line in found]
    if path.name == "updates.md":  # the history names the command that is gone
        found = [line for line in found if not line.startswith("agent3d check")]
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


class Versions(unittest.TestCase):
    def test_one_version_in_the_package_the_plugin_and_the_top_of_the_updates(self):
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        top = re.search(r"^## (\S+) \(", (ROOT / "agent3d/guide/updates.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(plugin["version"], version)
        # A MINOR has its section; a PATCH (fixes only) has none, so the top is the same X.Y
        minor = lambda v: v.rsplit(".", 1)[0]
        self.assertEqual(minor(top[1]), minor(version), "a new MINOR heads its section in updates.md")
        self.assertLessEqual(int(top[1].rsplit(".", 1)[1]), int(version.rsplit(".", 1)[1]))
        self.assertTrue(cli.version().startswith(f"agent3d {version}"), cli.version())


class Documents(unittest.TestCase):
    def test_every_command_parses(self):
        names = set(cli.COMMANDS)
        lines = [(path.name, line) for path in PAGES for line in commands(path)]
        self.assertGreater(len(lines), 40)
        for page, line in lines:
            words = shlex.split(line, comments=True)[1:]
            with self.subTest(page=page, line=line):
                self.assertIn(words[0], names | {"--version"})
                # A command named alone, or its help.
                if words[1:] not in ([], ["--help"]):
                    args, unknown = cli.parser().parse_known_args(words)
                    self.assertEqual(unknown, [])
                    if args.params:
                        self.assertIsInstance(json.loads(args.params), dict)

    def test_every_option_named_in_the_text_exists(self):
        for path in PAGES:
            # The updates name the options that are gone.
            known = {*OPTIONS, "--help", *({*GONE, *HISTORY} if path.name == "updates.md" else ())}
            for flag in re.findall(r"`(--[a-z][\w-]*)", "\n".join(split(path)[0])):
                with self.subTest(page=path.name, option=flag):
                    self.assertIn(flag, known)

    def test_a_fragment_of_python_runs_with_stub_names(self):
        ran = 0
        for path in PAGES:
            for language, code in split(path)[1]:
                # bd_warehouse is the project's dependency, not ours.
                if language == "python" and not whole(code) and "bd_warehouse" not in code:
                    ran += 1
                    with self.subTest(page=path.name, code=code.splitlines()[0]):
                        names = {name: getattr(agent3d, name) for name in dir(agent3d)}
                        exec(code, dict(names, MODEL="m", instances=()))
        self.assertGreater(ran, 6)

    def test_every_whole_model3d_of_the_guide_runs(self):
        files = [code for path in PAGES for language, code in split(path)[1]
                 if language == "python" and whole(code)]
        # The product of STEP files, the falling block, the cart of the export, the cup on a
        # cushion, the two models, the cart with a sensor, the box of the chain, the
        # beam, the lamp with its wires.
        expected = [[], [], [], [], [("tight", "apart:closed", "unknown")], [],
                    [(None, "apart:closed", "at_risk")], [],
                    [(None, "wire:led_lead", "blocked"), (None, "wire:battery_lead", "at_risk")]]
        self.assertEqual(len(files), len(expected))
        for code, rows in zip(files, expected):
            with self.subTest(code.splitlines()[0]), tempfile.TemporaryDirectory() as folder:
                Path(folder, "model3d.py").write_text(code, encoding="utf-8")
                if "import_step" in code:
                    step_files(Path(folder, "bodies"))
                run = subprocess.run([sys.executable, "-m", "agent3d.cli", "ready", "--json",
                                      "--project", folder], capture_output=True, encoding="utf-8",
                                     cwd=ROOT)
                self.assertIn(run.returncode, (0, 3), run.stdout + run.stderr)
                answer = json.loads(run.stdout)
                self.assertEqual([(row.get("model"), row["request"], row["result"])
                                  for row in answer["requests"]], rows)
                self.assertNotIn("model", [row["source"] for row in answer["findings"]])
                if "chains=" in code:
                    stack = subprocess.run(
                        [sys.executable, "-m", "agent3d.cli", "stack", "--project", folder],
                        capture_output=True, encoding="utf-8", cwd=ROOT)
                    one = json.loads(stack.stdout)["chains"][0]
                    self.assertEqual((one["result"], one["worst_case_mm"], one["rss_mm"]),
                                     ("at_risk", [2.34, 4.34], [2.7236, 3.9564]), stack.stdout)
                if "drop=" in code:
                    drop = subprocess.run(
                        [sys.executable, "-m", "agent3d.cli", "drop", "--project", folder],
                        capture_output=True, encoding="utf-8", cwd=ROOT)
                    one = json.loads(drop.stdout)
                    self.assertEqual((one["result"], one["least_travel_mm"]), ("enough", 7),
                                     drop.stdout)
                if "sights=" in code:
                    sight = subprocess.run(
                        [sys.executable, "-m", "agent3d.cli", "sight", "--project", folder],
                        capture_output=True, encoding="utf-8", cwd=ROOT)
                    one = json.loads(sight.stdout)["sights"][0]
                    self.assertEqual((one["result"], len(one["edge"])), ("clear", 5), sight.stdout)
                if "loads=" in code:
                    strength = subprocess.run(
                        [sys.executable, "-m", "agent3d.cli", "strength", "--project", folder,
                         "--mesh-mm", "5"], capture_output=True, encoding="utf-8", cwd=ROOT)
                    answer = json.loads(strength.stdout)
                    self.assertEqual(sum(answer["summary"].values()), 1, strength.stdout)
                    self.assertNotIn("unknown", answer["summary"])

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

    def test_the_skill_is_short_and_the_help_names_every_command(self):
        text = (ROOT / "skills/agent3d/SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 25)
        listed = {line.split()[0] for line in cli.start().splitlines() if line.startswith("  ")
                  and len(line.split()) > 2}
        self.assertEqual(set(cli.COMMANDS) - listed, set())

    def test_the_help_groups_the_commands_by_cost_and_the_skill_has_the_work_order(self):
        groups, group = {}, None
        for line in cli.start().splitlines():
            if line.endswith(":") and not line.startswith(" "):
                group = line.split(",")[0].rstrip(":")
            elif line.startswith("  ") and group:
                groups.setdefault(group, set()).add(line.split()[0])
        self.assertEqual(groups["Quick"] >= {"quick", "overlaps", "thin", "fit", "screws", "sweep", "near", "section",
                                             "holes", "list", "printing"}, True)
        self.assertEqual(groups["Heavy"], {"ready", "challenge", "disassemble", "strength", "drop", "heat"})
        skill = (ROOT / "skills/agent3d/SKILL.md").read_text(encoding="utf-8")
        rules = (ROOT / "agent3d/rules.md").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual([line for line in rules if line not in skill], [])  # the same rules, one text
        self.assertIn("After each edit run `uv run agent3d quick`", skill)

    def test_the_package_carries_every_file_of_its_own(self):
        listed = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        patterns = listed["tool"]["setuptools"]["package-data"]["agent3d"]
        package = ROOT / "agent3d"
        carried = {path for pattern in patterns for path in package.glob(pattern)}
        own = {path for path in package.rglob("*") if path.is_file()
               and path.suffix != ".py" and "__pycache__" not in path.parts}
        self.assertEqual(own - carried, set())


if __name__ == "__main__":
    unittest.main()
