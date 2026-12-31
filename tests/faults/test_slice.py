"""`agent3d slice`: one thing wrong in the sliced file, though the program ended
with exit code 0; the sound twin is accepted."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import subprocess
import sys
import unittest

from tests.slicer_fixture import MODEL
from tests.test_slice import ROOT, Prusa, Sliced

WARNS = "It seems object NAME has floating regions."
LEDGE = ("cad.box(i * 30, i * 30 + 10, 0, 20, 0, 5) + cad.box(i * 30, i * 30 + 20, 0, 20, 3, 5)")


class SlicedFile(unittest.TestCase):
    def test_another_bed_another_printer_or_a_body_missing(self):
        case = Sliced()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.assertEqual(case.run_slice()[0], 0)
        for env, said in (
                ({"FAKE_SAYS": '{"printable_area": "0x0,99x0,99x100,0x100"}'}, "printable_area"),
                ({"FAKE_SAYS": '{"printer_settings_id": "Toy 0.6"}'}, "'Toy 0.6'"),
                ({"FAKE_DROPS": "1"}, "bodies {'крышка': 1}")):
            with self.subTest(said):
                code, out = case.run_slice(**env)
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])

    def test_a_warning_says_where_printing_finds_the_place(self):
        case = Sliced()
        case.setUp()
        self.addCleanup(case.doCleanups)
        code, out = case.run_slice()  # the sound twin: no warning, no row
        self.assertEqual((code, out["problems"]), (0, []))
        code, out = case.run_slice(FAKE_WARNS=WARNS)  # a body with nothing in the air
        self.assertIn("printing finds no unsupported place", out["problems"][0]["places"]["крышка"])
        case.model(MODEL.format().replace("cad.box(i * 30, i * 30 + 20, 0, 20, 0, 5)", LEDGE))
        code, out = case.run_slice(FAKE_WARNS=WARNS)  # a ledge: the place of `printing`
        found = subprocess.run(
            [sys.executable, "-m", "agent3d.cli", "printing", "--project", str(case.folder), "--json"],
            capture_output=True, encoding="utf-8", cwd=ROOT)
        row = next(r for r in json.loads(found.stdout)["problems"]
                   if r["body"] == "крышка" and r["kind"] == "overhang")
        self.assertIn(f"overhang {row['value_mm']:g} mm at {', '.join(f'{v:g}' for v in row['at'])}",
                      out["problems"][0]["places"]["крышка"])

    def test_prusaslicer_as_well(self):
        case = Prusa()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.printers()
        self.assertEqual(case.run_slice()[0], 0)
        for env, said in (({"FAKE_SAYS": '{"filament_settings_id": "PLA"}'}, "'PLA'"),
                          ({"FAKE_DROPS": "1"}, "bodies {'крышка': 1}")):
            with self.subTest(said):
                code, out = case.run_slice(**env)
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])

    def test_extrusion_off_the_bed(self):
        for make, options in ((Sliced, ()), (Prusa, ("--printer", "file"))):
            case = make()
            case.setUp()
            self.addCleanup(case.doCleanups)
            if make is Prusa:
                case.printers()
            self.assertEqual(case.run_slice(*options, FAKE_AT="99 Y10")[0], 0)
            code, out = case.run_slice(*options, FAKE_AT="101 Y10")
            self.assertEqual(code, 2, out)
            self.assertIn("outside the bed", out["reason"])


if __name__ == "__main__":
    unittest.main()
