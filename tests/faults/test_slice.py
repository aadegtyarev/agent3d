"""`agent3d slice`: one thing wrong in the sliced file, though the program ended
with exit code 0; the sound twin is accepted."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from tests.test_slice import Prusa, Sliced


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


if __name__ == "__main__":
    unittest.main()
