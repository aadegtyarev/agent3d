"""What picture and view lay over a model: the stress fields of strength, the
findings and the paths of reports."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from agent3d import Operation, Step
from agent3d.cli import main
from agent3d.strength import fields
from agent3d.visual import findings

# A cantilever under a load, and a lid that turns into a post.
MODEL = '''
from agent3d import Body, Instance, Joint, Load, Operation, Scene, State, Step
from agent3d.scene import Pair

PETG = Body(material="petg", made="printed", hole=False)
FORCE = -5

def load():
    parts = (Instance("beam", (0, 60, 100, 110, 0, 10), body=PETG),
             Instance("lid", (0, 60, 0, 40, 8, 12), body=PETG),
             Instance("post", (20, 40, -10, -4, 0, 40), body=PETG))
    scene = Scene("layers", parts,
                  joints=(Joint(a="beam", kind="support", at=((0, 105, 5), 8)),),
                  loads=(Load(case="push", on="beam", at=((60, 105, 5), 8),
                              force_n=(0, 0, FORCE), source="by hand"),),
                  limits={"push": (12.0, ("beam",))},
                  pairs=(Pair("beam", "lid", "held", "a jig"), Pair("post", "lid", "held", "a jig")))
    states = {"all": State("all", installed=("beam", "lid", "post"))}
    turn = Operation("open", (Step(angle_deg=100, about=(0, 0, 8), turn_axis="+X"),))
    return scene, states, {"open": dict(state="all", group=("lid",), paths=[turn],
                                        limit_mm3=0.0)}
'''

# A carriage that slides on a rail with an accepted gap, and a pin shut in a case.
SHUT = '''
from agent3d import Body, Operation, Scene, State, Step, cad
from agent3d.scene import Pair

PETG = Body(material="petg", made="printed", hole=False)

def load():
    case = cad.box(50, 70, 0, 20, 0, 20) - cad.box(55, 65, 5, 15, 5, 15)
    parts = (cad.solid("rail", cad.box(0, 40, 0, 10, 0, 2), PETG),
             cad.solid("carriage", cad.box(0, 10, 0, 10, 2.2, 5), PETG),
             cad.solid("case", case, PETG),
             cad.solid("pin", cad.box(58, 62, 8, 12, 8, 12), PETG))
    scene = Scene("shut", parts,
                  pairs=(Pair("carriage", "rail", "accepted", "a sliding fit", gap_mm=0.2),))
    slide = Operation("slide", (Step("+X", 20),))
    return scene, {"all": State("all", installed=("rail", "carriage", "case", "pin"))}, {
        "slide": dict(state="all", group=("carriage",), paths=[slide], limit_mm3=0.0)}
'''

# A pin shut in a case that leaves a house only with it; the cover and the
# board under it are a group of a request.
TOGETHER = '''
from agent3d import Body, Operation, Scene, State, Step, cad

P = Body(material="petg", made="printed", hole=False, measured=True)

def load():
    house = cad.box(0, 60, 0, 60, 0, 50) - cad.box(5, 55, 5, 55, 5, 51)
    case = cad.box(20, 40, 20, 40, 10, 30) - cad.box(25, 35, 25, 35, 15, 25)
    ring = cad.box(-3, 63, -3, 63, -3, 53) - cad.box(0, 60, 0, 60, 0, 50) - cad.box(5, 55, 5, 55, 5, 54)
    parts = (cad.solid("case", case, P), cad.solid("pin", cad.box(28, 32, 28, 32, 18, 22), P),
             cad.solid("house", house, P), cad.solid("frame", ring, P),
             cad.solid("cover", cad.box(7, 17, 7, 17, 40, 45), P),
             cad.solid("board", cad.box(7, 17, 7, 17, 32, 41), P))  # in the cover
    out = Operation("lift", (Step("+Z", 60),))
    return Scene("together", parts), {"all": State(
        "all", installed=("case", "pin", "house", "frame", "cover", "board"))}, {
        "both": dict(state="all", group=("cover", "board"), paths=[out], limit_mm3=0.0)}
'''

# A cup with its cover leaves a house as a group, then is taken apart itself.
WITHIN = '''
from agent3d import Body, Operation, Scene, State, Step, cad

P = Body(material="petg", made="printed", hole=False, measured=True)

def load():
    house = cad.box(0, 40, 0, 40, 0, 40) - cad.box(5, 35, 5, 35, 5, 41)
    cup = cad.box(10, 30, 10, 30, 8, 30) - cad.box(12, 31, 12, 28, 10, 28)  # open to +X
    parts = (cad.solid("house", house, P), cad.solid("cup", cup, P),
             cad.solid("cover", cad.box(13, 29.5, 13, 27, 11, 27), P),
             # holds the house from all sides, so that the house stays
             cad.solid("frame", cad.box(-3, 43, -3, 43, -3, 43) - cad.box(0, 40, 0, 40, 0, 40)
                       - cad.box(5, 35, 5, 35, 5, 44), P))
    out = Operation("lift", (Step("+Z", 50),))
    return Scene("within", parts), {"all": State("all", installed=("house", "cup", "cover", "frame"))}, {
        "both": dict(state="all", group=("cup", "cover"), paths=[out], limit_mm3=0.0)}
'''


class Layers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.write_model(MODEL)
        cls.npz, cls.report = cls.folder / "stress.npz", cls.folder / "strength.json"
        cls.checks = cls.folder / "check.json"
        cls.solved = cls.run_command("strength", "--mesh-mm", "5", "--fields", str(cls.npz),
                                     "--report", str(cls.report))[1]
        cls.run_command("ready", "--report", str(cls.checks))
        cls.run_command("disassemble")  # the page only draws an order that is kept

    @classmethod
    def write_model(cls, text):
        (cls.folder / "model3d.py").write_text(text, encoding="utf-8")

    @classmethod
    def run_command(cls, command, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([command, "--project", str(cls.folder), *args])
        return code, json.loads(out.getvalue())

    def view(self, *args):
        code, out = self.run_command("view", "--out", str(self.folder / "out.html"), *args)
        self.assertEqual(code, 0, out)
        page = (self.folder / "out.html").read_text(encoding="utf-8")
        data = page.split("\nconst DATA = ")[1].split(";\n")[0]
        return out, json.loads(data)

    def test_the_field_is_of_the_answer_and_its_surface_is_outward(self):
        entry = fields.read(self.npz)["push/beam"]
        self.assertEqual(self.solved["results"]["push/beam"],
                         self.run_command("strength", "--mesh-mm", "5")[1]["results"]["push/beam"])
        a, b, c = (entry["xyz"][entry["tri"][:, i]].astype(float) for i in range(3))
        volume = np.einsum("ij,ij->", a - a[0], np.cross(b - a[0], c - a[0])) / 6
        self.assertAlmostEqual(volume / 6000, 1, delta=0.01)
        self.assertEqual(len(entry["mpa"]), len(entry["xyz"]))
        self.assertLessEqual(entry["mpa"].max(), entry["peak_mpa"] + 0.01)

    def test_a_carried_pair_keeps_its_field(self):
        before = fields.read(self.npz)["push/beam"]["mpa"]
        out = self.run_command("strength", "--mesh-mm", "5", "--since", str(self.report),
                               "--fields", str(self.npz))[1]
        self.assertEqual(out["carried_over"], 1, out)
        np.testing.assert_array_equal(fields.read(self.npz)["push/beam"]["mpa"], before)
        out = self.run_command("strength", "--mesh-mm", "5", "--since", str(self.report),
                               "--fields", str(self.folder / "new.npz"))[1]
        self.assertEqual(out["checked"], 1, "a pair without its field is computed")

    def test_the_page_and_the_picture_show_the_fields(self):
        out, data = self.view("--fields", str(self.npz), "--show", str(self.report))
        self.assertEqual(out["layers"], ["stress, push", "displacement, push"])
        stress = data["layers"][0]
        self.assertEqual((stress["top"], list(stress["bodies"])), (12.0, ["beam"]))
        self.assertIn("push/beam", data["surfaces"])
        code, out = self.run_command("picture", "--fields", str(self.npz),
                                     "--out", str(self.folder / "map.png"))
        self.assertEqual((code, out["case"]), (0, "push"), out)
        self.assertIn("12 MPa, beam", out["peaks"][0])

    def test_findings_and_paths_of_a_check_report(self):
        out, data = self.view("--show", str(self.checks))
        self.assertEqual(out["paths"], ["open: open, blocked", "order, all: good to print"])
        found, = data["findings"]
        self.assertIn("lid / post", found["text"])
        self.assertLess(found["at"][1], 0, "where the lid meets the post")
        poses = data["paths"][0]["moves"][0]["poses"]
        self.assertGreaterEqual(len(poses), 101)
        turned = np.radians(100)
        np.testing.assert_allclose(poses[-1][3:], [np.sin(turned / 2), 0, 0, np.cos(turned / 2)],
                                   atol=1e-4)

    def test_an_accepted_gap_is_apart_and_a_shut_body_says_what_holds_it(self):
        self.write_model(SHUT)
        self.addCleanup(self.write_model, MODEL)
        report = str(self.folder / "shut.json")
        self.run_command("ready", "--report", report)
        self.run_command("disassemble")
        _, data = self.view("--show", report)
        accepted, = [one for one in data["findings"] if one["result"] == "accepted"]
        self.assertIn("a sliding fit", accepted["text"])
        order, = [path for path in data["paths"] if "held" in path]
        self.assertEqual(order["held"]["pin"], ["case"], order)
        self.assertEqual([move["bodies"] for move in order["moves"] if "pin" in move["bodies"]], [])

    def test_bodies_that_leave_together_and_a_group_are_one_move(self):
        self.write_model(TOGETHER)
        self.addCleanup(self.write_model, MODEL)
        self.run_command("disassemble")
        _, data = self.view("--hide", "cover")
        order, = [path for path in data["paths"] if "held" in path]
        moves = [sorted(move["bodies"]) for move in order["moves"]]
        self.assertIn(["case", "pin"], moves)
        self.assertIn(["board", "cover"], moves, "a hidden body keeps its name")
        self.assertIn("pin", order["held"])

    def test_a_group_that_is_out_is_taken_apart_within(self):
        self.write_model(WITHIN)
        self.addCleanup(self.write_model, MODEL)
        self.run_command("disassemble")
        _, data = self.view()
        order, = [path for path in data["paths"] if "held" in path]
        inner, = [move for move in order["moves"] if move["within"]]
        self.assertEqual(sorted(inner["within"]), ["cover", "cup"])
        self.assertIn(["cover", "cup"], [sorted(move["bodies"]) for move in order["moves"]])

    def test_what_is_older_than_the_model_says_so(self):
        self.write_model(MODEL.replace("FORCE = -5", "FORCE = -6").replace("40, 8, 12",
                                                                           "41, 8, 12"))
        self.addCleanup(self.write_model, MODEL)
        code, out = self.run_command("picture", "--fields", str(self.npz))
        self.assertEqual((code, out["older_than_the_model"]), (2, ["push/beam"]), out)
        out, data = self.view("--show", str(self.checks), "--show", str(self.report))
        self.assertTrue(all("older than the model" in one["text"] for one in data["findings"]))
        self.assertIn("older than the model", out["paths"][0])

    def test_a_slash_in_a_name_keeps_its_field(self):
        self.write_model(MODEL.replace('"beam"', '"arm/beam"').replace('a="beam"', 'a="arm/beam"')
                         .replace('on="beam"', 'on="arm/beam"').replace('("beam",)', '("arm/beam",)')
                         .replace('"beam", "lid"', '"arm/beam", "lid"'))
        self.addCleanup(self.write_model, MODEL)
        npz = str(self.folder / "slash.npz")
        self.run_command("strength", "--mesh-mm", "5", "--fields", npz)
        _, data = self.view("--fields", npz)
        self.assertEqual(list(data["layers"][0]["bodies"]), ["arm|beam"])
        code, out = self.run_command("picture", "--fields", npz, "--case", "push",
                                     "--out", str(self.folder / "slash.png"))
        self.assertEqual((code, len(out["peaks"])), (0, 1), out)

    def test_an_old_report_without_findings_still_says_it_is_old(self):
        report = json.loads(self.report.read_text(encoding="utf-8"))
        for record in report["results"].values():
            record["status"] = "within_limit"
        passed = self.folder / "passed.json"
        passed.write_text(json.dumps(report), encoding="utf-8")
        self.write_model(MODEL.replace("FORCE = -5", "FORCE = -6"))
        self.addCleanup(self.write_model, MODEL)
        out, data = self.view("--show", str(passed))
        self.assertEqual(data["findings"], [])
        self.assertIn("older than the model", out["notes"][0])

    def test_no_fingerprint_is_never_fresh(self):
        entries = fields.read(self.npz)
        for entry in entries.values():
            entry.update(case="gone", fingerprint=None)
        fields.write(self.folder / "none.npz", entries)
        code, out = self.run_command("picture", "--fields", str(self.folder / "none.npz"))
        self.assertEqual((code, out["older_than_the_model"]), (2, ["push/beam"]), out)
        report = json.loads(self.report.read_text(encoding="utf-8"))
        report["fingerprints"] = dict.fromkeys(report["fingerprints"])
        for record in report["results"].values():
            record["case"] = "gone"
        (self.folder / "none.json").write_text(json.dumps(report), encoding="utf-8")
        self.assertIn("older than the model",
                      self.view("--show", str(self.folder / "none.json"))[0]["notes"][0])

    def test_a_wrong_file_of_fields_is_refused_in_our_words(self):
        code, out = self.run_command("picture", "--fields", str(self.report))
        self.assertEqual(code, 2, out)
        self.assertIn("strength --fields", out["reason"])

    def test_a_heat_answer_gives_layers_and_marks(self):
        answer = dict(model="layers", ambient_c=[18, 30],
                      options=[dict(option="as_built"), dict(option="fan")],
                      temperatures_c=[dict(body="lid", as_built=[40, 70], fan=[30, 50]),
                                      dict(body="air", as_built=[30, 60], fan=[28, 40])],
                      problems=[dict(body="lid", status="at_risk", max_c=60,
                                     typical_c=[40, 70], peak_c=[50, 90])])
        path = self.folder / "heat.json"
        path.write_text(json.dumps(answer), encoding="utf-8")
        out, data = self.view("--show", str(path))
        self.assertEqual(out["layers"], ["temperature, as_built", "temperature, fan"])
        first, second = data["layers"]
        self.assertEqual((first["bottom"], first["top"], second["top"]), (18, 70, 70))
        self.assertEqual(second["bodies"], {"lid": {"v": 50}})
        self.assertEqual(data["findings"][0]["at"], [30.0, 20.0, 10.0])
        self.assertIn("no version", out["notes"][0])

    def test_a_straight_path_ends_at_its_stroke(self):
        way = Operation("out", (Step("+X", 7), Step("-Z", 3)))
        self.assertEqual(findings._poses(way)[-1][:3], [7.0, 0.0, -3.0])


if __name__ == "__main__":
    unittest.main()
