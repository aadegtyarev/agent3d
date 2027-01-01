"""Each finding of `ready` ends with the command that checks its fix (R-RUN-006): run, it
reports the same finding."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
import shlex
import unittest

from tests.test_ask import model_file, say

PLUGIN = '''"""Says plate2 is narrow."""
def check(model, *args):
    return ["plate2 is narrow"]
'''
MODEL = """
def load():
    case = cad.box(0, 40, 100, 130, 0, 20) - cad.box(2, 38, 102, 128, 2, 30) + cad.box(2, 3, 102, 128, 15, 16)
    plate = cad.box(0, 20, 200, 220, 0, 3) - cad.cylinder(3.4, -1, 4).moved(cad.cad.Location((10, 210, 0)))
    block = cad.box(0, 20, 200, 220, -12, 0) - cad.cylinder(2.5, -6, 1).moved(cad.cad.Location((10, 210, 0)))
    screw = Screw("s", thread_mm=3, length_mm=11, head_mm=(5.5, 2), at=(10, 210, 3), axis="-Z",
                  through={"plate": 3}, into="block", tool_mm=(6, 60), state="s")
    tee = cad.box(300, 305, 0, 20, 0, 20) + cad.box(290, 315, 0, 20, 20, 24)
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("b", cad.box(9, 19, 0, 10, 0, 10)),
             cad.solid("wall", cad.box(0, 30, 50, 80, 0, 0.5)),
             cad.solid("case", case), cad.solid("core", cad.box(2.4, 37.6, 102.4, 127.6, 2, 12)),
             cad.solid("plate", plate), cad.solid("block", block),
             cad.solid("plate2", cad.box(100, 110, 0, 10, 0, 10)),
             cad.solid("tee", tee, Body(material="petg", made="printed", print_down="-Z")))
    held = (Pair("wall", "plate2", "held", "a latch"),) * HELD
    return Scene("t", parts, pairs=(Pair("core", "case", "snaps", "a clip"), *held), screws=(screw,)), \\
        {"s": State("s", tuple(p.id for p in parts))}, {}
"""
SAME = {  # source -> does the answer of the check hold the finding that names `body`
    "overlaps": lambda out, body: any(body in (row["a"], row["b"]) for row in out["rows"]),
    "thin": lambda out, body: any(row["body"] == body for row in out["rows"]),
    "screws": lambda out, body: any(row["screw"] == body and row["faults"] for row in out["rows"]),
    "printing": lambda out, body: any(row["body"] == body for row in out["problems"]),
    "held": lambda out, body: any(body in row["bodies"] for row in out.get("not_held", ())),
    "snaps": lambda out, body: any(body in one["bodies"] for step in out["steps"]
                                   for one in step.get("snapped", ())),
    "ways": lambda out, body: body in out["stuck"],
    "width": lambda out, body: any(body in one for one in out["findings"]),
}
WORDS = {"overlaps": "a", "thin": "wall", "screws": "s", "printing": "tee", "held": "wall",
         "snaps": "core", "ways": "a", "width": "plate2"}


def ready(test, held=0):
    folder = model_file(test, MODEL.replace("HELD", str(held)))
    (folder / "plugins").mkdir()
    (folder / "plugins" / "width.py").write_text(PLUGIN)
    return folder, json.loads(say("ready", "--project", str(folder), "--json")[1])["findings"]


class Check(unittest.TestCase):
    def test_the_command_of_each_finding_reports_that_finding(self):
        folder, found = ready(self)
        seen = {row["source"]: row for row in found if row.get("check") and
                re.search(rf"\b{WORDS[row['source']]}\b", row["what"])}
        self.assertEqual(set(seen), set(SAME), sorted(seen))
        for source, row in seen.items():
            with self.subTest(source):
                command = shlex.split(row["check"].split("; agent3d origin")[0])  # a finding with a point also has its `origin`
                self.assertEqual(command[0], "agent3d")
                if source in ("held", "snaps"):  # the bodies of the line, not the whole state
                    self.assertIn(WORDS[source], command[command.index("--body") + 1:], row["check"])
                code, text = say(command[1], "--json", *command[2:])  # the --json of `run` goes before the name
                self.assertTrue(SAME[source](json.loads(text), WORDS[source]), (row["check"], text[:500]))

    def test_the_text_line_ends_with_the_command(self):
        folder, found = ready(self)
        lines = say("ready", "--project", str(folder))[1].splitlines()
        row = next(row for row in found if row["source"] == "thin")
        self.assertTrue(any(line.startswith(f"thin: {row['what']} \u2192 {row['check']}") for line in lines), lines)

    def test_the_check_of_a_knot_asks_for_its_bodies_only(self):
        _, found = ready(self)
        row = next(row for row in found if row["source"] == "ways" and row["what"].startswith("unknown a:"))
        self.assertEqual(shlex.split(row["check"])[-4:], ["--state", "s", "--body", "a"])

    def test_a_held_part_that_is_declared_is_no_finding_of_the_check_either(self):
        folder, found = ready(self, held=1)
        self.assertFalse([row for row in found if row["source"] == "held" and row["what"].startswith("wall")])
        out = json.loads(say("disassemble", "--project", str(folder), "--state", "s", "--json")[1])
        self.assertNotIn("wall", [body for row in out.get("not_held", ()) for body in row["bodies"]])


HELD_STATES = """
def load():
    big = cad.solid("big", cad.box(0, 100, 0, 100, 0, 10))
    parts = (big, cad.solid("b", cad.box(200, 210, 0, 10, 0, 10)), cad.solid("c", cad.box(300, 310, 0, 10, 0, 10)))
    return Scene("t", parts), {"full": State("full", tuple(p.id for p in parts)),
                               "part": State("part", ("big", "b"))}, {}
"""
SPACED = """
def load():
    parts = (cad.solid("left side", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("-right", cad.box(9, 19, 0, 10, 0, 10)))
    return Scene("t", parts), {"s1": State("s1", ("left side", "-right")), "s2": State("s2", ("left side", "-right"))}, {}
"""


class Several(unittest.TestCase):
    def test_disassemble_and_ready_agree_on_what_nothing_holds(self):
        folder = model_file(self, HELD_STATES)
        held = {body for row in json.loads(say("ready", "--project", str(folder), "--json")[1])["findings"]
                if row["source"] == "held" for body in re.findall(r"^(\w+)", row["what"])}
        out = {state: json.loads(say("disassemble", "--project", str(folder), "--state", state, "--json")[1])
               for state in ("full", "part")}
        self.assertEqual(held, {"b", "c"})
        self.assertEqual({body for row in out["full"]["not_held"] for body in row["bodies"]}, held)
        self.assertNotIn("not_held", out["part"])  # bodies are taken off: ready does not ask

    def test_a_name_with_a_space_or_a_dash_is_quoted_and_a_finding_of_two_states_has_a_command_each(self):
        folder = model_file(self, SPACED)
        row, = [row for row in json.loads(say("ready", "--project", str(folder), "--json")[1])["findings"]
                if row["source"] == "overlaps"]
        self.assertEqual(row["states"], ["s1", "s2"])
        commands = row["check"].split("; ")
        self.assertEqual(len(commands), 2, commands)
        for command, state in zip(commands, ("s1", "s2")):
            words = shlex.split(command)
            self.assertIn("left side", words)
            self.assertEqual(words[words.index("--state") + 1], state)
            out = json.loads(say(words[1], "--json", *words[2:])[1])
            self.assertEqual({out["rows"][0]["a"], out["rows"][0]["b"]}, {"left side", "-right"})
