"""A KiCad board as bodies (R-KICAD-*): small boards written by hand, so that
every place is known without the code."""
import contextlib
import http.client
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import build123d as bd

from agent3d import cad, kicad
from agent3d.kicad.listing import brief, describe
from agent3d.part_key import Unfollowable, part_key
from tests.faults.kicad_fixture import board, footprint, line, pad, rectangle

ROOT = Path(__file__).resolve().parent.parent
PLAIN = ("0 0 0", "1 1 1", "0 0 0")
BRICK = "brick.step"
"""a model with x 0..4, y 0..1, z 0..2: no turn of it looks like another"""


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "3d").mkdir()
        bd.export_step(cad.box(0, 4, 0, 1, 0, 2), self.folder / "3d" / BRICK)
        self.said = ""

    def read(self, text, **kwargs):
        path = self.folder / "board.kicad_pcb"
        path.write_text(text)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            found = kicad.read_board("main", path, **{"models": [self.folder / "3d"], **kwargs})
        self.said = said.getvalue()
        return found

    def part(self, found, id):
        return next(part for part in found.instances if part.id == id)

    def assertBox(self, found, expected, places=3):
        for got, wanted in zip(found, expected, strict=True):
            self.assertAlmostEqual(got, wanted, places, f"{found} is not {expected}")


def around(x, y, angle, points):
    """(x0, x1, y0, y1) of points turned by angle about (x, y), seen from above."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    turned = [(x + c * px - s * py, y + s * px + c * py) for px, py in points]
    xs, ys = zip(*turned)
    return min(xs), max(xs), min(ys), max(ys)


class Outline(Folder):
    def test_arcs_and_cut_outs(self):
        k = 5 * (1 - math.sqrt(0.5))
        corners = "".join(
            f'(gr_arc (start {a}) (mid {m}) (end {b}) (layer "Edge.Cuts"))'
            for a, m, b in (("100 105", f"{100 + k} {100 + k}", "105 100"),
                            ("135 100", f"{140 - k} {100 + k}", "140 105")))
        outline = (corners + line((105, 100), (135, 100)) + line((140, 105), (140, 130))
                   + line((140, 130), (100, 130)) + line((100, 130), (100, 105))
                   + '(gr_circle (center 110 115) (end 114 115) (layer "Edge.Cuts"))'
                   + rectangle(125, 110, 135, 120))
        found = self.read(board(outline=outline))
        self.assertBox(found.size, (40, 30, 1.6))
        area = 40 * 30 - 2 * (25 - math.pi * 25 / 4) - math.pi * 16 - 100
        self.assertAlmostEqual(cad.volume(found.instances[0].shape), area * 1.6, 3)

    def test_an_island_in_a_cut_out_is_board(self):
        outline = (rectangle(100, 100, 140, 130) + rectangle(105, 105, 135, 125)
                   + rectangle(110, 110, 120, 120))
        found = self.read(board(outline=outline))
        self.assertAlmostEqual(cad.volume(found.instances[0].shape), (1200 - 600 + 100) * 1.6, 3)

    def test_an_oval_drill_of_one_size_is_round(self):
        found = self.read(board(footprint("H1", (110, 120, 0),
                                          pads=pad("np_thru_hole", drill="oval 3"))))
        self.assertEqual([d for _, d in found.holes], [3])

    def test_an_open_outline_is_refused(self):
        with self.assertRaisesRegex(ValueError, "open at"):
            self.read(board(outline=line((100, 100), (140, 100)) + line((140, 100), (140, 130))))

    def test_holes_are_drilled_and_vias_are_not(self):
        hole = footprint("H1", (110, 120, 0), pads=pad("np_thru_hole", size=(3, 3), drill=3))
        wide = footprint("H2", (130, 110, 90), pads=pad("thru_hole", (5, 0), drill=2.5))
        lead = footprint("J1", (120, 110, 0), pads=pad("thru_hole", drill=1))
        via = '(via (at 105 105) (size 4) (drill 3) (layers "F.Cu" "B.Cu"))'
        found = self.read(board(hole, wide, lead, via), heights={"J1": 0})
        self.assertEqual(sorted((tuple(round(v, 3) for v in at), d) for at, d in found.holes),
                         [((10, 10, 0), 3), ((30, 25, 0), 2.5)])


class Places(Folder):
    CORNERS = [(1 + x, 2 + y) for x in (0, 4) for y in (0, 1)]

    def test_a_turned_part_with_an_offset_model(self):
        model = (BRICK, "1 2 0.5", "1 1 1", "0 0 0")
        found = self.read(board(footprint("U1", (110, 120, 30), models=[model])), own=("U1",))
        # The footprint is 10 right of the left edge and 10 above the lower one.
        self.assertBox(self.part(found, "main.U1").bounds,
                       (*around(10, 10, 30, self.CORNERS), 2.1, 4.1))

    def test_on_the_bottom(self):
        model = (BRICK, "1 2 0.5", "1 1 1", "0 0 0")
        found = self.read(board(footprint("U1", (110, 120, 30), "B", models=[model])),
                          own=("U1",))
        # The model is flipped about the X axis: its y and z change sign.
        self.assertBox(self.part(found, "main.U1").bounds,
                       (*around(10, 10, 30, [(x, -y) for x, y in self.CORNERS]), -2.5, -0.5))

    def test_the_rotation_and_the_scale_of_a_model(self):
        model = (BRICK, "0 0 0", "2 1 1", "0 0 90")
        found = self.read(board(footprint("U1", (110, 120, 0), models=[model])), own=("U1",))
        self.assertBox(self.part(found, "main.U1").bounds, (10, 11, 2, 10, 1.6, 3.6))

    def test_at_moves_the_board_and_its_holes(self):
        hole = footprint("H1", (110, 120, 0), pads=pad("np_thru_hole", drill=3))
        found = self.read(board(hole), at=bd.Location((5, 6, 7), (0, 0, 90)))
        self.assertBox(found.instances[0].bounds, (-25, 5, 6, 46, 7, 8.6))
        self.assertBox(found.holes[0][0], (-5, 16, 7))


class Components(Folder):
    def test_large_parts_stand_alone_and_small_ones_merge_by_side(self):
        small = (BRICK, "0 0 0", "1 1 0.25", "0 0 0")
        found = self.read(board(footprint("R1", (110, 110, 0), models=[small]),
                                footprint("R2", (120, 110, 0), models=[small]),
                                footprint("R3", (120, 120, 0), "B", models=[small]),
                                footprint("J1", (130, 110, 0), models=[(BRICK, "0 0 0", "1 1 3", "0 0 0")])))
        self.assertEqual(found.ids, ("main", "main.J1", "main.bottom", "main.top"))
        self.assertEqual(found.merged, {"main.top": ("R1", "R2"), "main.bottom": ("R3",)})
        self.assertEqual({(p.part, p.to, p.kind) for p in found.pairs},
                         {(id, "main", "glued") for id in found.ids[1:]})
        self.assertIs(found.instances[0].body.measured, False)
        self.assertEqual(found.instances[0].body.source, "board.kicad_pcb")

    def test_what_has_no_model_is_named_and_a_height_closes_it(self):
        parts = board(footprint("C3", (110, 110, 0), pads=pad(size=(2, 2))),
                      footprint("LOGO", (120, 110, 0), pads=""),
                      footprint("C4", (130, 110, 0), attr="smd dnp"),
                      footprint("C5", (130, 120, 0), models=[("${NO}/gone.step", *PLAIN)]))
        found = self.read(parts)
        self.assertEqual(sorted(found.missing), ["C3", "C5"])
        self.assertIn("gone.step", found.missing["C5"])
        self.assertEqual(found.not_fitted, ("C4",))
        self.assertIn("C3 is NOT in the model", self.said)
        self.assertEqual(found.instances[0].body.undrawn, ("C3", "C5"))
        closed = self.read(parts, heights={"C3": 11, "C5": 0})
        self.assertEqual(closed.missing, {})
        self.assertBox(self.part(closed, "main.C3").bounds, (9, 11, 19, 21, 1.6, 12.6))

    def test_a_small_part_beside_the_board_keeps_what_hangs(self):
        bd.export_step(cad.box(-2, 2, -1, 1, -1, 1.5), self.folder / "3d" / "mid.step")
        found = self.read(board(footprint("J1", (100, 110, 0), models=[("mid.step", *PLAIN)])))
        self.assertBox(self.part(found, "main.J1").bounds, (-2, 2, 19, 21, 0.6, 3.1))
        self.assertAlmostEqual(cad.volume(self.part(found, "main.J1").shape), 4 * 2 * 2.5 - 2 * 2 * 1)  # less the board

    def test_one_lost_model_of_several_is_named(self):
        parts = board(footprint("U1", (110, 110, 0),
                                models=[(BRICK, *PLAIN), ("gone.step", *PLAIN)]))
        found = self.read(parts)
        self.assertEqual(found.merged, {"main.top": ("U1",)})
        self.assertIn("gone.step", found.missing["U1"])
        self.assertIn("U1 is PARTLY in the model", self.said)
        self.assertIsNone(found.instances[0].body.undrawn)

    def test_a_broken_model_is_missing_and_the_rest_is_read(self):
        step = (self.folder / "3d" / BRICK).read_bytes()
        (self.folder / "3d" / "half.step").write_bytes(step[:len(step) // 2])
        (self.folder / "3d" / "odd.wrl").write_text("point [ 0 0 e ]")
        found = self.read(board(
            footprint("U1", (110, 110, 0), models=[("half.step", *PLAIN)]),
            footprint("U2", (115, 110, 0), models=[("odd.wrl", *PLAIN)]),
            footprint("U3", (120, 110, 0), models=[("", *PLAIN)]),
            footprint("U4", (125, 110, 0), models=[("${KIPRJMOD}/", *PLAIN)]),
            footprint("U5", (130, 110, 0), models=[(BRICK, *PLAIN)])))
        self.assertEqual(sorted(found.missing), ["U1", "U2", "U3", "U4"])
        self.assertIn("not readable: half.step", found.missing["U1"])
        self.assertEqual(found.merged, {"main.top": ("U5",)})

    def test_a_damaged_model_is_taken_as_its_box(self):
        # A real one (USB4105-GF-A.stp, "Not manifold") is not ours to keep here, and the
        # kernel repairs what it writes itself: the pair check's refusal is stood in.
        bd.export_step(cad.box(0, 4, 0, 1, 0, 2) - cad.box(0, 3, 0, 1, 1, 2),
                       self.folder / "3d" / "torn.step")
        with mock.patch("agent3d.checks.triangles.mesh", side_effect=ValueError("Not manifold")):
            found = self.read(board(footprint("J1", (110, 110, 0), models=[("torn.step", *PLAIN)])),
                              own=("J1",))
        self.assertEqual(found.damaged, {"J1": ("torn.step",)})
        self.assertBox(self.part(found, "main.J1").bounds, (10, 14, 20, 21, 1.6, 3.6))
        self.assertAlmostEqual(cad.volume(self.part(found, "main.J1").shape), 8)  # not 5
        self.assertIn("J1 is damaged, taken as its box", self.said)

    def test_a_comment_in_vrml_is_not_read(self):
        (self.folder / "3d" / "led.wrl").write_text("# scale each\npoint [ 0 0 0, 1 1 1 ]")
        found = self.read(board(footprint("D1", (110, 110, 0), models=[("led.wrl", *PLAIN)])),
                          own=("D1",))
        self.assertBox(self.part(found, "main.D1").bounds, (10, 12.54, 20, 22.54, 1.6, 4.14))

    def test_the_scale_of_a_vrml_is_not_put_on_the_step_beside_it(self):
        model = ("brick.wrl", "0 0 0", ".3937 .3937 .3937", "0 0 0")
        found = self.read(board(footprint("U1", (110, 110, 0), models=[model])), own=("U1",))
        self.assertBox(self.part(found, "main.U1").bounds, (10, 14, 20, 21, 1.6, 3.6))

    def test_every_entry_works_or_is_refused(self):
        parts = board(footprint("U1", (110, 110, 0), models=[(BRICK, *PLAIN)]),
                      footprint("C2", (120, 110, 0), attr="smd dnp"),
                      footprint("H1", (130, 110, 0), pads=pad("np_thru_hole", drill=1)))
        found = self.read(parts, bodies={"U*": {"power_w": 2}})
        self.assertEqual(self.part(found, "main.U1").body.power_w, 2)
        self.assertEqual(found.skipped, ("H1",))
        self.assertIn("not drawn: H1", self.said)
        for wrong, why in (
                (dict(bodies={"U1": {"power_w": 1}}, heights={"U1": 0}), "height is 0"),
                (dict(bodies={"H1": {"power_w": 1}}), "no pads to solder"),
                (dict(own=("H1",)), "no pads to solder"),
                (dict(own=("C*",)), "not populated"),
                (dict(heights={"C2": 3}), "not populated"),
                (dict(bodies={"bottom": {"power_w": 1}}), "no small components")):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, why):
                self.read(parts, **wrong)

    def test_a_model_far_from_its_footprint_is_said(self):
        found = self.read(board(footprint("U1", (110, 110, 0),
                                          models=[(BRICK, "9 0 0", "1 1 1", "0 0 0")])))
        self.assertAlmostEqual(found.misplaced["U1"], 10.5, 1)
        self.assertIn("outside its footprint", self.said)

    def test_leads_stay_and_what_sinks_into_the_board_goes(self):
        through = (BRICK, "0 0 -3", "1 1 3", "0 0 0")  # z from -1.4 to 4.6
        found = self.read(board(footprint("J1", (110, 110, 0), models=[through])))
        solids = self.part(found, "main.J1").shape.solids()
        self.assertEqual(sorted((round(s.bounding_box().min.Z, 3), round(s.bounding_box().max.Z, 3))
                                for s in solids), [(-1.4, 0), (1.6, 4.6)])

    def test_vrml_is_a_box_in_tenths_of_an_inch_and_step_is_taken_first(self):
        (self.folder / "3d" / "led.wrl").write_text("point [ 0 0 0, 1 2 0.5 ]")
        lib = "${KICAD8_3DMODEL_DIR}/x.3dshapes/"
        found = self.read(board(footprint("D1", (110, 110, 0), models=[(lib + "led.wrl", *PLAIN)]),
                                footprint("D2", (120, 110, 0), models=[(lib + "brick.wrl", *PLAIN)])),
                          own=("D*",))
        self.assertBox(self.part(found, "main.D1").bounds, (10, 12.54, 20, 25.08, 1.6, 2.87))
        self.assertBox(self.part(found, "main.D2").bounds, (20, 24, 20, 21, 1.6, 3.6))

    def test_the_fields_of_a_body_and_the_weighed_mass(self):
        small = (BRICK, "0 0 0", "1 1 0.25", "0 0 0")
        found = self.read(board(footprint("U1", (110, 110, 0), models=[small])),
                          bodies={"U1": {"power_w": 1, "max_c": 85}}, mass_g=10)
        self.assertEqual(self.part(found, "main.U1").body.power_w, 1)
        self.assertAlmostEqual(sum(part.body.mass_g for part in found.instances), 10)

    def test_a_reference_the_board_does_not_have_is_refused(self):
        parts = board(footprint("C3", (110, 110, 0)))
        for wrong in (dict(own=("J9",)), dict(heights={"C4": 1}), dict(bodies={"U1": {}})):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "no component"):
                self.read(parts, **wrong)
        with self.assertRaisesRegex(ValueError, "has no body"):
            self.read(parts, bodies={"C3": {"power_w": 1}})

    def test_an_older_file_is_refused(self):
        for old in (board(version=20171130), board("(module R (layer F.Cu))")):
            with self.assertRaisesRegex(ValueError, "save it in KiCad 6 or newer"):
                self.read(old)


class Cache(Folder):
    def test_a_changed_board_or_model_is_noticed(self):
        model = (BRICK, "0 0 0", "1 1 1", "0 0 0")
        first = self.read(board(footprint("U1", (110, 110, 0), models=[model])), own=("U1",))
        self.assertBox(self.part(first, "main.U1").bounds, (10, 14, 20, 21, 1.6, 3.6))
        moved = self.read(board(footprint("U1", (111, 110, 0), models=[model])), own=("U1",))
        self.assertBox(self.part(moved, "main.U1").bounds, (11, 15, 20, 21, 1.6, 3.6))
        bd.export_step(cad.box(0, 4, 0, 1, 0, 5), self.folder / "3d" / BRICK)
        taller = self.read(board(footprint("U1", (111, 110, 0), models=[model])), own=("U1",))
        self.assertBox(self.part(taller, "main.U1").bounds, (11, 15, 20, 21, 1.6, 6.6))

    def test_a_part_that_reads_a_board_is_not_cached_by_build(self):
        def tray():
            return kicad.read_board("main", "board.kicad_pcb")
        with self.assertRaisesRegex(Unfollowable, "read_board"):
            part_key(tray)


class Library(Folder):
    PATH = "${KICAD8_3DMODEL_DIR}/a.3dshapes/a.wrl"

    def library(self, answer, path=PATH, **kwargs):
        calls = []

        def urlopen(url, timeout):
            calls.append(url)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)
        with mock.patch("urllib.request.urlopen", urlopen):
            found = self.read(board(footprint("U1", (110, 110, 0), models=[(path, *PLAIN)])),
                              own=("U1",), **kwargs)
        return found, calls

    def setUp(self):
        super().setUp()
        self.step = (self.folder / "3d" / BRICK).read_bytes()
        # The kept models go beside the file that calls: keep them out of the repository.
        kept = mock.patch("agent3d.kicad.models.KEPT", str(self.folder / "kicad-library"))
        kept.start()
        self.addCleanup(kept.stop)

    def test_the_net_is_asked_only_by_the_switch_and_only_once(self):
        found, calls = self.library(self.step)
        self.assertEqual(calls, [])
        self.assertIn("library=True downloads it", found.missing["U1"])
        found, calls = self.library(self.step, library=True)
        self.assertEqual(found.missing, {})
        self.assertEqual([url.partition("/master/")[2] for url in calls], ["a.3dshapes/a.step"])
        found, calls = self.library(self.step)  # kept in the project
        self.assertEqual((found.missing, calls), ({}, []))

    def test_what_is_not_a_model_is_missing(self):
        for answer in (TimeoutError(), b"<!DOCTYPE html>",
                       urllib.error.HTTPError("u", 404, "no", {}, None)):
            with self.subTest(answer):
                found, calls = self.library(answer, library=True)
                self.assertEqual((len(calls), list(found.missing)), (1, ["U1"]))
        found, calls = self.library(self.step, library=True)  # after the 404: not asked again
        self.assertEqual(calls, [])

    def test_a_failed_download_says_why_and_is_asked_once(self):
        two = board(*(footprint(f"U{n}", (105 + 5 * n, 110, 0), models=[(self.PATH, *PLAIN)])
                      for n in (1, 2)))
        for answer, why in (
                (urllib.error.HTTPError("u", 429, "no", {}, None), "HTTP 429"),
                (urllib.error.HTTPError("u", 500, "no", {}, None), "HTTP 500"),
                (http.client.IncompleteRead(b"x"), "cut short"),
                (TimeoutError(), "not reached"),
                (self.step[:len(self.step) // 2], "not a STEP model"),
                (urllib.error.HTTPError("u", 404, "no", {}, None), "not in KiCad's library")):
            with self.subTest(why):
                calls = []

                def urlopen(url, timeout):
                    calls.append(url)
                    if isinstance(answer, Exception):
                        raise answer
                    return io.BytesIO(answer)
                with mock.patch("urllib.request.urlopen", urlopen):
                    found = self.read(two, library=True)
                self.assertEqual(len(calls), 1)
                self.assertTrue(all(why in found.missing[r] for r in ("U1", "U2")), found.missing)
                self.assertEqual([p.name for p in self.folder.rglob("a.step*")
                                  if not p.name.endswith(".absent")], [])

    def test_only_paths_of_a_kicad_variable_without_dots(self):
        for path in ("${HOME}/a.step", "lib/a.step", "${KICAD8_3DMODEL_DIR}/../../a.step",
                     "${KICAD8_3DMODEL_DIR}//etc/a.step"):
            with self.subTest(path):
                self.assertEqual(self.library(self.step, path, library=True)[1], [])


class Listing(Folder):
    def test_what_is_on_the_board(self):
        small = (BRICK, "0 0 0", "1 1 0.25", "0 0 0")
        path = self.folder / "board.kicad_pcb"
        path.write_text(board(
            footprint("R1", (110, 110, 0), value="10k", models=[small]),
            footprint("U1", (120, 110, 90), value="TPS62", pads=pad(net="VCC"),
                      extra='(property "MPN" "TPS62A02") (property "Datasheet" "") '),
            footprint("C9", (130, 110, 0), value="NA(0R)", attr="smd dnp")))
        record = describe(path, [self.folder / "3d"], False, self.folder)
        rows = {row["reference"]: row for row in record["components"]}
        self.assertEqual(list(rows), ["U1", "C9", "R1"])  # what may heat first
        self.assertEqual((rows["U1"]["value"], rows["U1"]["fields"], rows["U1"]["nets"]),
                         ("TPS62", {"MPN": "TPS62A02"}, {"1": "VCC"}))
        self.assertEqual((rows["U1"]["x_mm"], rows["U1"]["y_mm"], rows["U1"]["no_model"]),
                         (20, 20, "the footprint has no 3D model"))
        self.assertEqual((rows["R1"]["size_mm"], rows["R1"]["height_mm"]), ([4, 1], 0.5))
        self.assertEqual(rows["R1"]["box_mm"], {"x": [10, 14], "y": [20, 21], "z": [1.6, 2.1]})
        self.assertTrue(rows["C9"]["not_fitted"])
        short = brief(record)
        self.assertEqual(short["small_passives"], {"R": 1})
        self.assertEqual(short["components"],
                         ["U1 | TPS62 | U1_case | top | no model | MPN=TPS62A02",
                          "C9 | NA(0R) | C9_case | top | no model | NOT FITTED"])

    def test_the_command_needs_no_model3d(self):
        path = self.folder / "board.kicad_pcb"
        path.write_text(board(footprint("U1", (110, 110, 0))))
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", "board", "--pcb", str(path),
                              "--project", str(self.folder)],
                             capture_output=True, encoding="utf-8", cwd=ROOT)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(json.loads(run.stdout)["size_mm"], [40, 30])


class Example(unittest.TestCase):
    def test_the_example_project_passes(self):
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", "check", "--project",
                              "examples/kicad-board"], capture_output=True, encoding="utf-8",
                             cwd=ROOT)
        answer = json.loads(run.stdout)
        self.assertEqual((answer["summary"], answer.get("not_held")), ({"clear": 2}, None),
                         run.stdout + run.stderr)


class Heat(unittest.TestCase):
    def test_heat_names_the_components_without_power(self):
        self.assertEqual(self.heat("")["no_power_within"], {"main": ["Q1"], "main.top": ["R1"]})

    def test_power_of_the_board_does_not_cover_what_it_does_not_draw(self):
        answer = self.heat(', "board": {"power_w": 1}')
        self.assertEqual(answer["no_power"], ["main.top"])
        self.assertEqual(answer["no_power_within"], {"main": ["Q1"], "main.top": ["R1"]})

    def heat(self, more):
        model = '''
from agent3d import Body, Enclosure, Scene, State, cad, kicad

MAIN = kicad.read_board("main", "board.kicad_pcb", heights={"R*": 1, "U1": 1},
                        bodies={"U1": {"power_w": 1, "max_c": 85}MORE})

def load():
    wall = cad.box(-5, 45, -5, 35, -8, 14) - cad.box(-3, 43, -3, 33, -6, 12)
    box = cad.solid("box", wall, Body(material="petg", made="printed"))
    scene = Scene("m", (*MAIN.instances, box), heat=Enclosure(bodies=("box",)))
    return scene, {"s": State("s", (*MAIN.ids, "box"))}, {}
'''
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(model.replace("MORE", more))
            Path(folder, "board.kicad_pcb").write_text(board(
                footprint("U1", (110, 110, 0)), footprint("R1", (120, 110, 0)),
                footprint("Q1", (130, 110, 0))))
            run = subprocess.run([sys.executable, "-m", "agent3d.cli", "heat", "--project", folder],
                                 capture_output=True, encoding="utf-8", cwd=ROOT)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            answer = json.loads(run.stdout)
            return answer


if __name__ == "__main__":
    unittest.main()
