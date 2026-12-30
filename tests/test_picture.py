"""Tests for `agent3d picture` and `agent3d view`: what is seen, checked by the
colour of pixels."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image

from agent3d import Body, Instance, Scene
from agent3d.visual import page
from agent3d.checks.incremental import versions
from agent3d.cli import main
from agent3d.visual import picture

# A 3 mm hexagon on a wheel disc, between two marks that hold the frame; a
# hollow box; two bars that overlap by 1 mm.
MODEL = '''
from agent3d import Body, Operation, Scene, State, Step, cad
import build123d as b

def load():
    disc = b.Rot(90, 0, 0) * b.Cylinder(42, 10)
    cap = b.Pos(0, 6.5, 0) * b.Rot(90, 0, 0) * b.extrude(b.RegularPolygon(14, 6), 1.5, both=True)
    shapes = dict(disc=(disc, "#0000ff"), cap=(cap, "#ff0000"),
                  low=(cad.box(-45, -44, -5, -4, -45, -44), "#00ff00"),
                  high=(cad.box(44, 45, 9, 9.5, 44, 45), "#00ff00"),
                  shell=(cad.box(100, 140, -20, 20, -20, 20) - cad.box(108, 132, -12, 12, -12, 12),
                         "#ff0000"),
                  bar=(cad.box(200, 221, -5, 5, -5, 5), "#888888"),
                  peg=(cad.box(220, 240, -5, 5, -5, 5), "#888888"))
    parts = tuple(cad.solid(n, s, Body("bought_generic", "bought", color=c))
                  for n, (s, c) in shapes.items())
    states = {"all": State("all", installed=tuple(shapes))}
    requests = {"free": dict(state="all", group=("high",), limit_mm3=0,
                             paths=[Operation("off", (Step("+Z", 9),))])}
    return Scene("wheel", parts), states, requests
'''


def red(image):
    """The mask of the pixels of a red body; the legend corner is left out."""
    r, g, b = (image[:, :, i].astype(int) for i in range(3))
    mask = (r > 60) & (g < 30) & (b < 30)
    mask[:400, :450] = False
    return mask


class CutSeen(unittest.TestCase):
    def test_the_answer_names_the_side_and_the_half(self):
        said = lambda cut, view: picture.seen(picture.plane(cut), picture.camera(view)[0])
        self.assertEqual(said("Y=0", "front"), "seen from -Y, kept y > 0")
        self.assertEqual(said("Z=2.5", "iso"), "seen from +X -Y +Z, kept z < 2.5")


class Seen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        (cls.folder / "model3d.py").write_text(MODEL, encoding="utf-8")

    def run_command(self, command, name, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([command, "--out", str(self.folder / name), "--project", str(self.folder), *args])
        return code, json.loads(out.getvalue())

    def picture(self, *args):
        code, out = self.run_command("picture", "out.png", *args)
        self.assertEqual(code, 0, out)
        return out, np.array(Image.open(self.folder / "out.png").convert("RGB"))

    def test_a_cap_on_a_disc_is_seen_whole(self):
        args = ["--from", "25,140", "--body", "cap", "--body", "low", "--body", "high"]
        alone = red(self.picture(*args)[1]).sum()
        on_disc = red(self.picture(*args, "--body", "disc")[1]).sum()
        self.assertGreater(alone, 1000)
        self.assertAlmostEqual(on_disc / alone, 1, delta=0.02)

    def test_a_section_is_filled_and_coloured(self):
        image = self.picture("--body", "shell", "--cut", "Y=0", "--from", "front")[1]
        section = (image == (153, 0, 0)).all(axis=2)  # 0.6 of the colour, unlit
        rows, columns = np.nonzero(section)
        top, middle = rows.min(), (columns.min() + columns.max()) // 2
        wall = (rows.max() - top) // 5  # 8 mm of 40
        self.assertTrue(section[top + wall // 2, middle])
        self.assertFalse(section[top + wall * 5 // 2, middle], "the hollow is not a cut face")

    def test_bodies_are_hidden_and_chosen(self):
        out, _ = self.picture("--body", "?a*", "--hide", "bar")
        self.assertEqual(sorted(out["bodies"]), ["cap"])
        self.assertIn("disc", out["hidden"])
        code, out = self.run_command("picture", "out.png", "--hide", "nothing")
        self.assertEqual((code, out["status"]), (1, "not_found"))

    def test_a_problem_marks_the_overlap(self):
        out, image = self.picture("--problem", "assembled:all")
        self.assertEqual(sorted(out["problem"]["bodies"]), ["bar", "peg"])
        self.assertAlmostEqual(out["problem"]["what"]["overlap_mm3"], 100)
        r, g, b = (image[:, :, i].astype(int) for i in range(3))
        self.assertGreater(((r > 90) & (g > 70) & (b < 60)).sum(), 100)
        code, out = self.run_command("picture", "out.png", "--problem", "free")
        self.assertEqual((code, out["result"]), (2, "clear"))

    def test_it_draws_without_a_display_and_says_only_json(self):
        for display in (None, ":987"):
            env = {key: value for key, value in os.environ.items() if key != "DISPLAY"}
            if display:
                env["DISPLAY"] = display
            done = subprocess.run(
                [sys.executable, "-m", "agent3d.cli", "picture", "--out", str(self.folder / "x.png"),
                 "--project", str(self.folder)], capture_output=True, text=True, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["model"], "wheel")

    def test_the_page_holds_every_body_and_needs_no_network(self):
        code, out = self.run_command("view", "out.html")
        self.assertEqual(code, 0, out)
        page = (self.folder / "out.html").read_text(encoding="utf-8")
        for name in out["bodies"]:
            self.assertIn(f'"name":"{name}"', page)
        self.assertEqual(len(out["bodies"]), 7)
        for link in ('<script src', '<link ', 'src="http', 'href="http', "@import"):
            self.assertNotIn(link, page)

    def test_the_names_of_the_viewer_that_the_page_uses_are_there(self):
        library = (Path(page.__file__).parent / "vendor" / "three-cad-viewer.min.js").read_text(
            encoding="utf-8")
        for name in ("setExplode", "removeLastBbox", "nestedGroup", "rendered", "vector3",
                     "setCameraTarget", "getCameraTarget", "setCameraZoom", "getCameraZoom",
                     "collapseNodes", "showToolsPanel", "resizeCadView", "animationMode",
                     "tcv_button_", "tcv_cad_toolbar", "tcv_status_line", "tcv_shape_filter",
                     '"b64"', '"dtype"'):
            self.assertIn(name, library)

    def test_a_colour_changes_no_answer(self):
        def scene(body):
            return Scene("m", (Instance("a", (0, 1, 0, 1, 0, 1), body=body),))
        self.assertEqual(versions(scene(Body(material="pla"))),
                         versions(scene(Body(material="pla", color="#ff0000"))))


if __name__ == "__main__":
    unittest.main()
