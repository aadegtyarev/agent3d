"""Tests for the picture sheets: SHEETS, a repeated --from, marks and overlay."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image

from agent3d import cad
from agent3d.cli import main
from agent3d.visual import compose

# A base and an arm on it: along X in one state, up in the other. A pin hides
# inside the base. load() counts its calls.
MODEL = '''
from pathlib import Path
from agent3d import Body, Label, Panel, Segment, Sheet, Scene, State, cad

def assemble(params):
    with open(Path(__file__).with_name("builds.txt"), "a") as log:
        log.write("x")
    size = params.get("size", 10)
    shapes = dict(base=cad.box(-size, size, -size, size, -size, 0), pin=cad.box(-2, 2, -2, 2, -8, -2),
                  flat=cad.box(0, 30, -2, 2, 0, 4), up=cad.box(-2, 2, -2, 2, 0, 30))
    parts = tuple(cad.solid("arm" if n in ("flat", "up") else n, s,
                            Body("bought_generic", "bought", color="#4e79a7"))
                  for n, s in shapes.items() if n != params.get("drop", "up"))
    return Scene("jig", parts), {"one": State("one", installed=("base", "pin", "arm"))}, {}

def load():
    return assemble({})


LINE = Segment((-20, 0, -5), (20, 0, -5), "Пол", "#ff0000")
SHEETS = {
    "views": Sheet(title="Лист: кириллица", columns=2, panels=[
        Panel("спереди", view="front", marks=(LINE,)),
        Panel("разрез", view="front", cut="Y=0", marks=(Label("штифт", "pin"),
                                                       Label("точка", (0, 0, 0)))),
        Panel("больше", params={"size": 20}, bodies="base"),
    ]),
    "poses": Sheet([Panel("обе", view="front", overlay=({"drop": "up"}, {"drop": "flat"}))]),
    "wrong": Sheet([Panel("ничего", marks=(Label("x", "nothing"),))]),
    "hidden": Sheet([Panel("сверху", view="top", marks=Label("штифт", "pin"))]),
    "outside": Sheet([Panel("мимо", view="top", frame=((20, 30), (-2, 2), (0, 4)),
                            marks=(Label("штифт", "pin"),))]),
    "tuple": Sheet([Panel("вид", view=(30, 45))]),
}
'''


def drawn(shapes, frame=None, view="iso"):
    """The pixels of one panel of these {ID: (solid, colour)}."""
    panel = dict(shapes=[(key, solid, colour, 1.0) for key, (solid, colour) in shapes.items()],
                 view=view, cut=None, frame=frame, marks=[])
    return np.array(compose._view(panel)[0])


class Seen(unittest.TestCase):
    """No body vanishes, whatever the size of the model or the frame."""

    def test_a_small_and_a_large_cube_fill_the_panel(self):
        for size in (100, 1000):
            for view in ("front", "iso"):
                cube = {"cube": (cad.box(0, size, 0, size, 0, size), "#4e79a7")}
                self.assertGreater((drawn(cube, view=view) != 255).any(axis=2).mean(), 0.4,
                                   (size, view))

    def test_a_lid_in_front_of_the_frame_covers_the_chip(self):
        shapes = {"chip": (cad.box(20, 30, 20, 30, 10, 14), "#00ff00"),
                  "lid": (cad.box(0, 120, 0, 60, 500, 504), "#ff0000")}
        image = drawn(shapes, frame=((15, 35), (15, 35), (9, 16)), view="top")
        r, g = image[:, :, 0].astype(int), image[:, :, 1].astype(int)
        self.assertGreater(((r > 90) & (g < 40)).mean(), 0.9)


class Sheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        (cls.folder / "model3d.py").write_text(MODEL, encoding="utf-8")

    def run_command(self, *args):
        (self.folder / "builds.txt").write_text("")
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([*args, "--project", str(self.folder)])
        return code, json.loads(out.getvalue())

    def picture(self, *args, name="out.png"):
        code, out = self.run_command("picture", "--out", str(self.folder / name), *args)
        self.assertEqual(code, 0, out)
        return out, np.array(Image.open(self.folder / name).convert("RGB"))

    def test_a_repeated_from_is_one_grid_of_one_build(self):
        out, image = self.picture("--from", "front", "--from", "top", "--from", "left", "--hide", "pin")
        self.assertEqual([p["view"] for p in out["panels"]], ["front", "top", "left"])
        self.assertEqual(out["panels"][0]["bodies"], ["base", "arm"])
        self.assertGreater(image.shape[1], 2 * compose.SIZE[0])
        self.assertGreater(image.shape[0], 2 * compose.SIZE[1])
        self.assertEqual((self.folder / "builds.txt").read_text(), "x")

    def test_a_sheet_answers_per_panel_and_builds_each_model_once(self):
        out, image = self.picture("--sheet", "views")
        panels = out["sheets"][0]["panels"]
        self.assertEqual([p["caption"] for p in panels], ["спереди", "разрез", "больше"])
        self.assertEqual(panels[1]["cut"], "Y=0")
        self.assertEqual(panels[2]["bodies"], ["base"])
        self.assertEqual(panels[2]["params"], {"size": 20})
        self.assertEqual((self.folder / "builds.txt").read_text(), "xx")
        # the segment runs through the base and is seen over it
        first = image[:image.shape[0] // 2, :compose.SIZE[0]]
        red = (first == (255, 0, 0)).all(axis=2)
        self.assertGreater(np.nonzero(red)[1].max() - np.nonzero(red)[1].min(), 0.6 * compose.SIZE[0])

    def test_overlay_keeps_what_is_the_same_solid(self):
        out, _ = self.picture("--sheet", "pos*")
        panel = out["sheets"][0]["panels"][0]
        self.assertEqual(panel["see_through"], ["arm"])
        self.assertEqual(sorted(panel["bodies"]), ["arm", "base", "pin"])
        self.assertEqual([one["params"] for one in panel["overlay"]], [{"drop": "up"}, {"drop": "flat"}])

    def test_several_sheets_go_into_a_folder(self):
        _, out = self.run_command("picture", "--sheet", "views", "--sheet", "poses", "--out",
                                  str(self.folder / "all"))
        self.assertEqual(sorted(p.name for p in (self.folder / "all").iterdir()),
                         ["poses.png", "views.png"])
        self.assertEqual(len(out["sheets"]), 2)

    def test_what_the_model_lacks_is_refused_with_sheet_and_panel(self):
        code, out = self.run_command("picture", "--sheet", "wrong")
        self.assertEqual((code, out["sheet"], out["panel"], out["body"]), (2, "wrong", 1, "nothing"))
        code, out = self.run_command("picture", "--sheet", "absent")
        self.assertEqual((code, out["sheet"]), (1, ["absent"]))
        code, out = self.run_command("picture", "--sheet", "views", "--from", "top")
        self.assertEqual((code, out["status"]), (2, "invalid_request"))

    def test_a_hidden_body_has_a_hollow_dot(self):
        out, image = self.picture("--sheet", "hidden")
        self.assertEqual(out["sheets"][0]["panels"][0]["hidden_labels"], ["штифт"])
        self.assertIn("panel 1", out["notes"][0])

    def test_mistakes_name_sheet_and_panel(self):
        code, out = self.run_command("picture", "--sheet", "outside")
        self.assertEqual((code, out["sheet"], out["panel"], out["label"]), (2, "outside", 1, "штифт"))
        code, out = self.run_command("picture", "--sheet", "tuple")
        self.assertEqual((code, out["sheet"], out["panel"]), (2, "tuple", 1))
        self.assertIn('view="30,45"', out["reason"])
        code, out = self.run_command("picture", "--sheet", "views", "--sheet", "poses", "--out",
                                     str(self.folder / "one.png"))
        self.assertEqual((code, out["status"]), (2, "invalid_request"))

    def test_the_old_command_of_the_drawings_names_the_new(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(["sheets", "--json"])
        self.assertIn("agent3d drawings", json.loads(out.getvalue())["reason"])

    def test_list_names_the_sheets(self):
        self.assertEqual(self.run_command("list")[1]["sheets"], ["hidden", "outside", "poses", "tuple", "views", "wrong"])

    def test_a_segment_is_outside_only_when_it_misses_the_panel(self):
        width, height = compose.SIZE
        self.assertTrue(compose._crosses((-10, 11), (11, -10)))  # it clips a corner
        self.assertTrue(compose._crosses((-100, 5), (width + 100, 5)))
        self.assertFalse(compose._crosses((-10, 9), (9, -10)))
        self.assertFalse(compose._crosses((5, height + 1), (50, height + 1)))

    def test_boxes_of_text_do_not_cover_each_other(self):
        taken = []
        boxes = [compose._place((80, 20), 100, 100, taken)[0] for _ in range(5)]
        for number, a in enumerate(boxes):
            for b in boxes[number + 1:]:
                self.assertTrue(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


if __name__ == "__main__":
    unittest.main()
