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
                  limits={"push": (12.0, ("beam",))})
    states = {"all": State("all", installed=("beam", "lid", "post"))}
    turn = Operation("open", (Step(angle_deg=100, about=(0, 0, 8), turn_axis="+X"),))
    return scene, states, {"open": dict(state="all", group=("lid",), paths=[turn],
                                        limit_mm3=0.0)}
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
        cls.run_command("check", "--report", str(cls.checks))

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
        self.assertEqual(out["paths"], ["open: open, blocked"])
        found, = data["findings"]
        self.assertIn("lid / post", found["text"])
        self.assertLess(found["at"][1], 0, "where the lid meets the post")
        poses = data["paths"][0]["moves"][0]["poses"]
        self.assertGreaterEqual(len(poses), 101)
        turned = np.radians(100)
        np.testing.assert_allclose(poses[-1][3:], [np.sin(turned / 2), 0, 0, np.cos(turned / 2)],
                                   atol=1e-4)

    def test_what_is_older_than_the_model_says_so(self):
        self.write_model(MODEL.replace("FORCE = -5", "FORCE = -6").replace("40, 8, 12",
                                                                           "41, 8, 12"))
        self.addCleanup(self.write_model, MODEL)
        code, out = self.run_command("picture", "--fields", str(self.npz))
        self.assertEqual((code, out["older_than_the_model"]), (2, ["push/beam"]), out)
        out, data = self.view("--show", str(self.checks), "--show", str(self.report))
        self.assertTrue(all("older than the model" in one["text"] for one in data["findings"]))
        self.assertIn("older than the model", out["paths"][0])

    def test_a_straight_path_ends_at_its_stroke(self):
        way = Operation("out", (Step("+X", 7), Step("-Z", 3)))
        self.assertEqual(findings._poses(way)[-1][:3], [7.0, 0.0, -3.0])


if __name__ == "__main__":
    unittest.main()
