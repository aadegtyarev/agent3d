"""`agent3d slice` against a stand-in program; with Bambu Studio where it is."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from agent3d.answer import Refusal
from agent3d.printing import bambuslice
from tests.slicer_fixture import MODEL, install

ROOT = Path(__file__).resolve().parents[1]


class Sliced(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.program = install(self.folder / "studio")
        self.model(MODEL.format())

    def model(self, text):
        (self.folder / "model3d.py").write_text(text, encoding="utf-8")

    def run_slice(self, **env):
        run = subprocess.run(
            [sys.executable, "-m", "agent3d.cli", "slice", "--project", str(self.folder),
             "--out", str(self.folder / "out")], capture_output=True, encoding="utf-8", cwd=ROOT,
            env={**os.environ, bambuslice.ENV: str(self.program), **env})
        return run.returncode, json.loads(run.stdout)

    def test_a_file_per_plate_that_a_later_run_replaces(self):
        for _ in range(2):
            code, out = self.run_slice(FAKE_WARNS="It seems object NAME has floating regions.")
            self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], {"at_risk": 1})
        self.assertEqual(out["problems"][0]["bodies"], ["крышка"])
        row, = out["files"]
        self.assertEqual((row["time_min"], row["grams"], row["layers"]), (10.0, 4.2, 7))
        self.assertGreater(row["estimated_g"], 0)
        with zipfile.ZipFile(row["file"]) as made:
            self.assertIn(b'value="T1"', made.read("Metadata/slice_info.config"))
        self.assertEqual(sorted(p.name for p in (self.folder / "out").iterdir()),
                         ["petg-1.gcode.3mf", "plates"])

    def test_what_is_wrong_is_refused_by_name(self):
        text = MODEL.format()
        for old, new, said in (
                ('profile="Toy 0.4"', 'profile="Toy 04"', "nearest: ['Toy 0.4']"),
                ('"PETG toy"', '"PETG far"', "for 'Toy 0.4'; nearest: ['PETG toy']"),
                ('{"petg":', '{"pla":', "no filament for material ['petg']"),
                ("(100, 100, 100)", "(90, 100, 100)", "bed_mm is (90.0, 100.0, 100.0)"),
                (', filaments={"petg": "PETG toy"}', "", "declare the printer")):
            with self.subTest(new):
                self.model(text.replace(old, new))
                code, out = self.run_slice()
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])
        self.model(text)
        self.assertIn("is not found", self.run_slice(**{bambuslice.ENV: "nothing"})[1]["reason"])

    def test_the_excluded_corner_stays_empty(self):
        machine = self.folder / "studio/resources/profiles/BBL/machine/1.json"
        data = json.loads(machine.read_text())
        machine.write_text(json.dumps(dict(data, bed_exclude_area=["0x0", "18x0", "18x28"])))
        code, out = self.run_slice()
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(self.folder / "out/plates/petg-1.3mf") as plate:
            items = re.findall(r'<item [^>]*transform="([^"]+)"',
                               plate.read("3D/3dmodel.model").decode())
        self.assertEqual(min(float(one.split()[9]) for one in items), 23.0)

    def test_a_part_larger_than_the_bed_and_a_refused_run(self):
        self.assertEqual(self.run_slice()[0], 0)
        self.model(MODEL.format().replace("i * 30 + 20", "i * 30 + 120"))
        code, out = self.run_slice()
        self.assertEqual(code, 2, out)
        self.assertIn("larger than", out["reason"])
        self.assertIn("крышка", out["reason"])
        self.assertEqual(list((self.folder / "out").glob("*.gcode.3mf")), [])

    def test_what_printing_finds_is_not_clear(self):
        self.model(MODEL.format().replace(
            "cad.box(i * 30, i * 30 + 20, 0, 20, 0, 5)",
            "cad.box(i * 30, i * 30 + 20, 0, 20, 0, 2) + "
            "cad.box(i * 30 + 5, i * 30 + 5.3, 0, 20, 2, 5)").replace(
            "filaments=", "wall_mm=0.15, filaments="))
        code, out = self.run_slice()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], {"at_risk": 1})
        self.assertIn("lost_wall", out["problems"][0]["what"])
        self.assertIn("ends at 2 mm", self.run_slice(FAKE_TOP="2")[1]["reason"])

    def test_old_versions_go_and_a_broken_image_is_said(self):
        old = self.folder / "cache/agent3d/bambu-studio-1-2"
        other = self.folder / "cache/agent3d/bambu-studio-mine-keep"
        for folder in (old, other):
            folder.mkdir(parents=True)
        image = self.folder / "Studio.AppImage"
        image.write_text("#!/bin/sh\nmkdir squashfs-root\n")
        image.chmod(0o755)
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.folder / "cache")):
            bambuslice._unpacked(image)
            self.assertEqual((old.exists(), other.exists()), (False, True))
            image.write_text("#!/bin/sh\necho broken >&2; exit 1\n")
            with self.assertRaisesRegex(Refusal, "cannot be unpacked.*broken"):
                bambuslice._unpacked(image)

    def test_an_app_image_is_unpacked_once(self):
        image = self.folder / "Studio.AppImage"
        image.write_text("#!/bin/sh\nmkdir -p squashfs-root && echo x >> " +
                         f"{self.folder}/times\n")
        image.chmod(0o755)
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.folder / "cache")):
            first, second = bambuslice._unpacked(image), bambuslice._unpacked(image)
        self.assertEqual((first, first.name), (second, "AppRun"))
        self.assertEqual((self.folder / "times").read_text(), "x\n")


@unittest.skipUnless(shutil.which(os.environ.get(bambuslice.ENV) or "bambu-studio"),
                     "Bambu Studio is not installed")
class Installed(unittest.TestCase):
    """The trap that made the command: a profile file as it lies."""

    def test_a_profile_without_what_it_inherits_is_caught(self):
        from agent3d import PrintSettings, cad
        from agent3d.printing import orient, threemf
        program, root = bambuslice.find()
        printer = "Bambu Lab P2S 0.4 nozzle"
        if printer not in bambuslice._index(root / "machine"):
            self.skipTest(f"no profile {printer}")
        whole = dict(
            machine=bambuslice.profile(root, "machine", printer, "profile"),
            process=bambuslice.profile(root, "process", "0.20mm Standard @BBL P2S", "process"),
            filament=bambuslice.profile(root, "filament", "Generic PETG @BBL P2S", "filaments"))
        files = {kind: bambuslice._index(root / kind)[one["name"]] for kind, one in whole.items()}
        mesh = orient.mesh(cad.solid("a", cad.box(0, 10, 0, 10, 0, 2)))[0].to_mesh64()
        item = dict(name="a", vertices=mesh.vert_properties[:, :3], faces=mesh.tri_verts,
                    material="petg", color="#808080", count=1, settings=PrintSettings())
        with tempfile.TemporaryDirectory() as folder:
            plate = Path(folder, "petg-1.3mf")
            threemf.write(plate, [item], (256, 256, 256), places=[(100, 100)], plate=True)
            made = Path(folder, "a.gcode.3mf")
            row = bambuslice.sliced(program, whole, "Textured PEI Plate", "N7", plate, {"a": 1},
                                    made, ("a", 2.0))
            self.assertEqual(row["layers"], 10)
            # The same names, each file as it lies: the program ends well all the same.
            for kind, one in files.items():
                Path(folder, f"{kind}.json").write_text(json.dumps(one), encoding="utf-8")
            code, said = bambuslice._run(
                [program, "--load-settings", "machine.json;process.json", "--load-filaments",
                 "filament.json", "--arrange", "0", "--slice", "0", "--export-3mf",
                 "raw.gcode.3mf", "--outputdir", folder, plate], folder)
            self.assertEqual(code, 0, said)
            with self.assertRaisesRegex(Refusal, "printable_area"):
                bambuslice._checked(Path(folder, "raw.gcode.3mf"), whole, {"a": 1},
                                    ("a", 2.0))


if __name__ == "__main__":
    unittest.main()
