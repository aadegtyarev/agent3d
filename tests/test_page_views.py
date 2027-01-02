"""The page of `view`: the bodies as arrays the viewer decodes and which bodies each
button shows (visual/page.py) and how a tap goes through a see-through body (visual/views.js,
run by node with a stand-in viewer)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import base64
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from agent3d import Body, Instance, cad
from agent3d.visual import page

VIEWS = Path(__file__).parents[1] / "agent3d" / "visual" / "views.js"
BOX = (0, 1, 0, 1, 0, 1)


def parts(**bodies):
    return [Instance(name, BOX, body=body) for name, body in bodies.items()]


def views(shown):
    return {view["title"]: view for view in page.views(shown)}


BOUGHT = dict(material="bought_generic", made="bought")


def decoded(packed):
    return np.frombuffer(base64.b64decode(packed["buffer"]), packed["dtype"])


class Packed(unittest.TestCase):
    def test_a_solid_goes_to_the_page_as_arrays_the_viewer_decodes(self):
        shape = page._shape(cad.box(0, 10, 0, 20, 0, 30))
        corners = decoded(shape["vertices"]).reshape(-1, 3)
        self.assertEqual(shape["vertices"]["codec"], "b64")
        np.testing.assert_allclose([corners.min(0), corners.max(0)], [[0, 0, 0], [10, 20, 30]])
        triangles = decoded(shape["triangles"])
        self.assertEqual((len(triangles), triangles.max()), (3 * sum(shape["triangles_per_face"]),
                                                             len(corners) - 1))
        self.assertEqual(len(decoded(shape["normals"])), corners.size)
        self.assertEqual(len(decoded(shape["edges"])), 6 * sum(shape["segments_per_edge"]))


class Views(unittest.TestCase):
    def test_housing_is_what_is_made_for_the_product(self):
        found = views(parts(lid=Body("petg", "printed"), plate=Body("al", "machined"),
                            nut=Body(**BOUGHT), room=None))
        self.assertEqual(list(found), ["All", "See-through", "No housing"])
        self.assertEqual(found["See-through"]["ghost"], ["lid", "plate"])
        self.assertEqual(found["No housing"]["off"], ["lid", "plate"])

    def test_no_button_that_would_change_nothing(self):
        self.assertEqual(page.views(parts(a=Body("petg", "printed"), b=Body("petg", "printed"))), [])
        self.assertEqual(page.views(parts(nut=Body(**BOUGHT), ball=Body(**BOUGHT))), [])
        self.assertEqual(page.views(parts(board=Body("pcb_fr4", "bought"))), [])

    def test_electronics_is_told_by_what_is_declared(self):
        wire = cad.wire("lead", [(0, 0, 0), (20, 0, 0)], ("a", "b"), 1.0)
        found = views([wire, *parts(
            board=Body("pcb_fr4", "bought"), kicad=Body(source="x.kicad_pcb", **BOUGHT),
            motor=Body(power_w=(0, 2), **BOUGHT), led=Body(power_w=0.1, **BOUGHT),
            camera=Body(electronics=True, power_w=0, **BOUGHT),
            nut=Body(power_w=0, **BOUGHT), bearing=Body(**BOUGHT),
            shim=Body(electronics=False, power_w=1, **BOUGHT),
            tank=Body("petg", "printed", power_w=5), clip=Body("petg", "printed", electronics=True),
            room=None)])["Electronics"]
        self.assertEqual(found["off"], ["bearing", "nut", "room", "shim"])
        self.assertEqual(found["ghost"], ["tank"])  # the housing stays, see-through
        # the nut and the bearing: nothing says what they are
        self.assertTrue(found["note"].startswith("Not shown, unmarked bought bodies: 2."))
        self.assertIn("Body(electronics=True)", found["note"])

    def test_the_mark_is_no_part_of_a_version(self):
        marked = Body(electronics=True, **BOUGHT)
        self.assertEqual((repr(marked), marked), (repr(Body(**BOUGHT)), Body(**BOUGHT)))
        with self.assertRaises(ValueError):
            Body(electronics="no")


# The viewer: two bodies with their eyes; a pick takes the first whose is open.
STUB = """
const seen = { "/m/lid": true, "/m/board": true };
const groups = Object.fromEntries(Object.keys(seen).map((path) => [path, { front: { material: {
  get visible() { return seen[path]; } } }, edgeMaterial: {} }]));
const viewer = { rendered: { nestedGroup: { groups } }, update() {},
  setState(path, [face]) { seen[path] = !!face; } };
const DATA = { views: [] };
let picked;
const pick = () => { picked = Object.keys(seen).find((path) => seen[path]); };
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Tap(unittest.TestCase):
    def js(self, code):
        done = subprocess.run(["node", "-e", STUB + VIEWS.read_text(encoding="utf-8") + code
                               + "console.log(JSON.stringify([picked, seen]));"],
                              capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def test_a_tap_takes_what_is_behind_a_see_through_body(self):
        picked, seen = self.js('show({ ghost: ["lid"] }); pickThrough(pick);')
        self.assertEqual((picked, seen), ("/m/board", {"/m/lid": True, "/m/board": True}))

    def test_with_nothing_behind_it_takes_the_see_through_body(self):
        picked, _ = self.js('show({ ghost: ["lid"] }); viewer.setState("/m/board", [0, 0]);'
                            'pickThrough(pick);')
        self.assertEqual(picked, "/m/lid")

    def test_a_tap_opens_no_eye_that_was_closed(self):
        _, seen = self.js('show({ ghost: ["lid"] }); viewer.setState("/m/lid", [0, 0]);'
                          'pickThrough(pick);')
        self.assertFalse(seen["/m/lid"])
        _, seen = self.js('show({ off: ["lid"] }); pickThrough(pick); show({});')
        self.assertTrue(seen["/m/lid"], "All opens every eye")


if __name__ == "__main__":
    unittest.main()


class Phone(unittest.TestCase):
    """What the page promises a finger and a dark screen (checked in a browser at 390 px and at
    desktop width: the size of every target, the theme, the word beside the explode button)."""

    def test_the_page_has_big_targets_a_dark_theme_and_no_toolbar_of_the_library(self):
        text = (VIEWS.parent / "page.html").read_text(encoding="utf-8")
        self.assertIn("@media (pointer: coarse), (max-width: 700px)", text)
        self.assertIn('theme: "browser"', text)
        self.assertIn("@media (prefers-color-scheme: dark)", text)
        self.assertIn("explodeTool: false", text)
        hidden = text[text.index(".tcv_cad_toolbar,"):text.index("{ display: none !important; }", text.index(".tcv_cad_toolbar,"))]
        for name in ("tcv_toggle_tools_wrapper", "tcv_toggle_info_wrapper"):
            self.assertIn(name, hidden)

    def test_the_column_of_tools_has_a_titled_button_for_view_cut_parts_and_axes(self):
        text = (VIEWS.parent / "tools.js").read_text(encoding="utf-8")
        for title in ('"Cut"', '"Parts"', '"Axes and grid"', "View: Isometric"):
            self.assertIn(title, text)
        self.assertIn("aria-label", text)
        self.assertIn('tool("measure", "Measure"', text)  # the sixth: the library's distance tool
        self.assertIn('display.setTool("distance"', text)
        self.assertIn("measureTools: true", (VIEWS.parent / "page.html").read_text(encoding="utf-8"))
        self.assertIn(".tcv_distance_measurement_panel", (VIEWS.parent / "page.html").read_text(encoding="utf-8"))
        self.assertIn("tr:nth-child(n+3):not(:nth-child(5))", (VIEWS.parent / "page.html").read_text(encoding="utf-8"))  # the angle row stays
        layers = (VIEWS.parent / "layers.js").read_text(encoding="utf-8")
        self.assertIn('dock("Take apart", "take", () => apart?.draw(), "apart")', layers)  # the fifth button
        page_text = (VIEWS.parent / "page.html").read_text(encoding="utf-8")
        self.assertIn("#bar { position: fixed;", page_text)  # the views: one line of chips
        self.assertIn("overflow-x: auto", page_text)
        self.assertIn("height: 32px", page_text)
        self.assertIn("@TOOLS@", (VIEWS.parent / "page.html").read_text(encoding="utf-8"))

    def test_the_findings_are_one_line_per_body_and_the_bodies_are_tinted(self):
        text = (VIEWS.parent / "layers.js").read_text(encoding="utf-8")
        for word in ("function byBody(", "function bodyRow(", "function tintBodies(", 'className: "bodyline"'):
            self.assertIn(word, text)
