"""Print settings of a body: the mass counted from them against numbers from
PrusaSlicer 2.9.4 runs (tools/print_mass), the file for the slicer, the plates."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
from lib3mf import Lib3MF

from agent3d import Body, PrintSettings, cad, rest
from agent3d.printing import fill, orient, threemf
from tools.print_mass.compare import SETTINGS, SHAPES

ROOT = Path(__file__).resolve().parents[1]

SLICER_MM3 = {  # (shape, number of the settings): filament the slicer used
    ("block", 0): 4680, ("block", 1): 9550, ("block", 3): 17680, ("dome", 1): 2760,
    ("dome", 0): 1190, ("thin box", 1): 5150, ("fins", 2): 3720, ("roof", 2): 3820,
    ("clip", 1): 390, ("plate", 3): 6540, ("bracket", 1): 3490,
}


class Estimate(unittest.TestCase):
    def test_close_to_the_slicer(self):
        for (name, number), theirs in SLICER_MM3.items():
            body = Body("pla", "printed", print_settings=SETTINGS[number], print_down="-Z")
            with self.subTest(name, settings=number + 1):
                ours = fill.of(cad.solid(name, SHAPES[name], body))
                self.assertLess(abs(ours / theirs - 1), 0.16 if number == 0 else 0.07)

    def test_the_side_printed_counts_and_a_weighed_mass_overrides(self):
        settings = PrintSettings(walls=1, top=10, bottom=10, infill=0.05)
        plate = cad.box(0, 40, 0, 40, 0, 4)
        of = lambda **said: rest.mass_of(cad.solid("plate", plate, Body("pla", "printed", **said)))
        self.assertIn("print_down", of(print_settings=settings))
        flat = of(print_settings=settings, print_down="-Z")  # 4 mm is all solid layers
        self.assertAlmostEqual(flat, 6.4 * 1.24, delta=0.1)
        self.assertLess(of(print_settings=settings, print_down="+X"), 0.5 * flat)
        self.assertEqual(of(print_settings=settings, mass_g=3), 3)
        with self.assertRaisesRegex(ValueError, "nothing to print"):
            PrintSettings(walls=0, top=0, bottom=0, infill=0)

    def test_nonsense_and_two_sources_are_refused(self):
        for wrong in (dict(walls=-1), dict(walls=2.5), dict(infill=15), dict(pattern="honeycomb"),
                      dict(layer_mm=0.5), dict(line_mm=0), dict(supports="yes")):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "PrintSettings"):
                PrintSettings(**wrong)
        for said in (dict(fill=0.5), dict(made="bought"), dict(print_settings=0.2)):
            with self.subTest(said), self.assertRaisesRegex(ValueError, "Body"):
                Body("pla", **{"print_settings": PrintSettings(), **said})


class Supports(unittest.TestCase):
    def test_the_keys_of_both_slicers(self):
        from agent3d.printing import bambustudio, prusaslicer
        for supports, bambu, prusa in (("tree", "tree(auto)", "organic"), ("normal", "normal(auto)", "grid")):
            with self.subTest(supports):
                settings = PrintSettings(supports=supports)
                got = bambustudio.keys(settings, 40)
                self.assertEqual({key: got[key] for key in ("enable_support", "support_type", "bridge_no_support",
                                                            "support_threshold_angle")},
                                 dict(enable_support=1, support_type=bambu, bridge_no_support=0,
                                      support_threshold_angle=50))
                got = prusaslicer.keys(settings)  # the default 45 deg from the vertical
                self.assertEqual({key: got[key] for key in ("support_material", "support_material_auto",
                                                            "support_material_style", "dont_support_bridges",
                                                            "support_material_threshold")},
                                 dict(support_material=1, support_material_auto=1, support_material_style=prusa,
                                      dont_support_bridges=0, support_material_threshold=45))
        for keys in (bambustudio.keys(PrintSettings()), prusaslicer.keys(PrintSettings())):
            self.assertFalse([key for key in keys if "support" in key])


MODEL = '''
from agent3d import Body, PrintSettings, Printer, Scene, State, cad

PRINTER = Printer(bed_mm=(100, 100, 100))


def load():
    clip = Body("petg", "printed", print_settings=PrintSettings(walls=3, infill=0.3),
                print_down="-Z")
    pad = Body("tpu", "printed", color="#ff0000", print_settings=PrintSettings(walls=1))
    red = Body("petg", "printed", color="#ff0000", fill=0.5)
    parts = [cad.solid(f"clip{i}", cad.box(i * 50, i * 50 + 40, 0, 30, 0, 5), clip)
             for i in range(7)]
    parts.append(cad.solid("pad", cad.box(0, 20, 50, 70, 0, 3), pad))
    parts.append(cad.solid("base", cad.box(0, 99, 80, 179, 0, 2),
                           Body("petg", "printed", fill=0.5)))
    parts.append(cad.solid("twin", cad.box(150, 249, 80, 179, 0, 2), red))
    ids = tuple(part.id for part in parts)
    return Scene("demo", tuple(parts)), {"all": State("all", installed=ids)}, {}
'''


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        Path(cls.folder.name, "model3d.py").write_text(MODEL, encoding="utf-8")
        cls.plates = cls.run_command(
            "export", "3mf", "--out", str(Path(cls.folder.name, "plates")))

    @classmethod
    def run_command(cls, *words):
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", *words, "--project",
                              cls.folder.name], capture_output=True, encoding="utf-8", cwd=ROOT)
        assert run.returncode == 0, run.stdout + run.stderr
        return json.loads(run.stdout)

    def test_a_plate_per_material_and_colour_within_the_bed(self):
        self.assertEqual(self.plates["plates"], 5)
        self.assertEqual([(one["material"], one["color"], one["parts"])
                          for one in self.plates["files"]],
                         [("petg", None, {"clip0": 4}), ("petg", None, {"clip0": 3}),
                          ("petg", None, {"base": 1}), ("tpu", "#ff0000", {"pad": 1}),
                          ("petg", "#ff0000", {"twin": 1})])
        self.assertEqual(self.plates["without_settings"], ["base", "twin"])
        for one in self.plates["files"]:
            boxes = placed(one["file"])
            for n, (low, high) in enumerate(boxes):
                self.assertTrue((low >= 0).all() and (high <= 100).all(), (one["file"], low, high))
                for other_low, other_high in boxes[:n]:
                    self.assertTrue((low >= other_high).any() or (other_low >= high).any())

    def test_every_copy_carries_its_settings(self):
        with zipfile.ZipFile(self.plates["files"][0]["file"]) as packed:
            config = ElementTree.fromstring(packed.read("Metadata/Slic3r_PE_model.config"))
            model = ElementTree.fromstring(packed.read("3D/3dmodel.model"))
            self.assertIn(b'Extension="config"', packed.read("[Content_Types].xml"))
            bambu = ElementTree.fromstring(packed.read("Metadata/model_settings.config"))
            # Not marked as Bambu Studio's own: the profiles stay the person's.
            self.assertNotIn(b"BambuStudio-", packed.read("3D/3dmodel.model"))
            self.assertNotIn("Metadata/project_settings.config", packed.namelist())
        space = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
        ids = [one.get("id") for one in model.iterfind("m:resources/m:object", space)]
        self.assertEqual([one.get("objectid") for one in model.iterfind("m:build/m:item", space)],
                         ids)
        self.assertEqual([one.get("id") for one in config], ids)
        for one in config:
            said = {m.get("key"): m.get("value") for m in one.findall("metadata")}
            self.assertEqual((said["name"], said["perimeters"], said["fill_density"],
                              said["top_solid_layers"]), ("clip0", "3", "30%", "5"))
        self.assertEqual([one.get("id") for one in bambu], ids)
        for one in bambu:
            said = {m.get("key"): m.get("value") for m in one.findall("metadata")}
            self.assertEqual((said["name"], said["wall_loops"], said["sparse_infill_density"],
                              said["top_shell_layers"], said["layer_height"]),
                             ("clip0", "3", "30%", "5", "0.2"))
        with zipfile.ZipFile(self.plates["files"][2]["file"]) as plain:
            self.assertNotIn("Metadata/Slic3r_PE_model.config", plain.namelist())
            self.assertNotIn("Metadata/model_settings.config", plain.namelist())

    def test_a_plate_asks_for_one_filament(self):
        data = cad.box(0, 10, 0, 10, 0, 2)
        mesh = orient.mesh(cad.solid("a", data))[0].to_mesh64()
        items = [dict(name=name, vertices=mesh.vert_properties[:, :3], faces=mesh.tri_verts,
                      material="petg", color=colour, count=1,
                      settings=PrintSettings(pattern="rectilinear"))
                 for name, colour in (("крышка/верх", "#112233"), ("b", "#445566"))]
        path = Path(self.folder.name, "one-colour.3mf")
        threemf.write(path, items, (100, 100, 100), plate=True)
        with zipfile.ZipFile(path) as packed:
            model = packed.read("3D/3dmodel.model").decode()
            bambu = ElementTree.fromstring(packed.read("Metadata/model_settings.config"))
        self.assertEqual(set(re.findall(r'displaycolor="(#\w+)"', model)), {"#112233FF"})
        said = {m.get("key"): m.get("value") for m in bambu[0].findall("metadata")}
        self.assertEqual((said["name"], said["sparse_infill_pattern"]), ("крышка/верх", "zig-zag"))

    def test_a_later_export_removes_its_own_plates_only(self):
        folder = str(Path(self.folder.name, "again"))
        self.run_command("export", "3mf", "--out", folder)
        self.assertEqual(self.run_command("export", "3mf", "--out", folder, "--body",
                                          "pad")["plates"], 1)
        self.assertEqual([p.name for p in Path(folder).iterdir()], ["tpu-ff0000-1.3mf"])
        self.run_command("export", "3mf", "--out", str(Path(folder, "mine.3mf")))
        with self.assertRaisesRegex(AssertionError, "not plates"):
            self.run_command("export", "3mf", "--out", folder)
        self.assertEqual(len(list(Path(folder).iterdir())), 2)

    def test_the_answers_say_the_mass_is_an_estimate(self):
        answer = self.run_command("rest")
        self.assertIn("estimate", answer["mass_estimate"])
        self.assertIn("print_down", answer["without_mass"]["pad"])
        self.assertEqual({row["body"]: row["mass_from"] for row in answer["bodies"]}["clip0"],
                         "print_settings")
        table = self.run_command("parts", "--out", str(Path(self.folder.name, "parts.csv")))
        self.assertIn("walls 3", table["print"][0]["print_settings"])
        self.assertIn("mass_estimate", table)


def placed(path):
    """[(low x y, high x y)] of every build item."""
    wrapper = Lib3MF.Wrapper()
    model = wrapper.CreateModel()
    model.QueryReader("3mf").ReadFromFile(path)
    items, found = model.GetBuildItems(), []
    while items.MoveNext():
        item = items.GetCurrent()
        mesh = model.GetMeshObjectByID(item.GetObjectResourceID())
        corners = np.array([[v.Coordinates[0], v.Coordinates[1]] for v in mesh.GetVertices()])
        shift = item.GetObjectTransform().Fields
        corners = corners + [shift[3][0], shift[3][1]]
        found.append((corners.min(axis=0), corners.max(axis=0)))
    return found


if __name__ == "__main__":
    unittest.main()
