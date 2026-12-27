"""`agent3d export mujoco`, read back by the real MuJoCo."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mujoco
import numpy as np
from build123d import Cylinder, Pos, Rot

from agent3d import Body, Hinge, Scene, State, cad, mjcf, project, rest
from agent3d.answer import Refusal

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "agent3d" / "guide" / "export.md"


def heavy(mass_g):
    return Body(material="petg", made="printed", mass_g=mass_g)


def disc(radius, width, y):
    return Pos(0, y, 0) * Rot(90, 0, 0) * Cylinder(radius, width)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def export(self, parts, hinges=(), mated=None):
        """parts: {ID: (solid, grams)}."""
        scene = Scene("t", tuple(cad.solid(key, shape, heavy(grams))
                                 for key, (shape, grams) in parts.items()), hinges=hinges)
        state = State("s", installed=tuple(parts), mated=mated or {})
        return scene, mjcf.write(scene, state, self.folder / "out")

    def load(self, world=""):
        """MuJoCo's model of the export included in a file of a "project"."""
        file = self.folder / "scene.xml"
        file.write_text(f'<mujoco><include file="out/model.xml"/><worldbody>{world}'
                        "</worldbody></mujoco>")
        model = mujoco.MjModel.from_xml_path(str(file))
        data = mujoco.MjData(model)
        mujoco.mj_forward(model, data)
        return model, data


def whole(model, data):
    """(kg, centre, tensor about it) of the robot as MuJoCo holds it."""
    mass = model.body_mass[1:].sum()
    centre = data.subtree_com[1]
    tensor = np.zeros((3, 3))
    for i in range(1, model.nbody):
        axes, arm = data.ximat[i].reshape(3, 3), data.xipos[i] - centre
        tensor += axes @ np.diag(model.body_inertia[i]) @ axes.T
        tensor += model.body_mass[i] * ((arm @ arm) * np.eye(3) - np.outer(arm, arm))
    return mass, centre, tensor


def of_boxes(boxes):
    """The same of boxes [(bounds in mm, grams)], by the formulas of a cuboid."""
    boxes = [(np.reshape(b, (3, 2)) / 1000, g / 1000) for b, g in boxes]
    mass = sum(m for _, m in boxes)
    centre = sum(m * b.mean(axis=1) for b, m in boxes) / mass
    tensor = np.zeros((3, 3))
    for bounds, m in boxes:
        size, arm = bounds[:, 1] - bounds[:, 0], bounds.mean(axis=1) - centre
        tensor += m / 12 * np.diag((size ** 2).sum() - size ** 2)
        tensor += m * ((arm @ arm) * np.eye(3) - np.outer(arm, arm))
    return mass, centre, tensor


class Masses(Case):
    def test_mass_centre_and_inertia_are_those_of_the_solids(self):
        boxes = {"a": ((0, 80, 0, 20, 0, 10), 100), "b": ((60, 80, 20, 70, 10, 40), 60),
                 "c": ((-30, -10, -20, 0, -15, 0), 25)}
        scene, said = self.export(
            {key: (cad.box(*bounds), grams) for key, (bounds, grams) in boxes.items()},
            hinges=(Hinge("arm", ("c",), (-10, 0, 0), "+X"),))
        model, data = self.load()
        for expected, got in zip(of_boxes(boxes.values()), whole(model, data)):
            np.testing.assert_allclose(got, expected, rtol=1e-6, atol=1e-12)
        self.assertAlmostEqual(said["mass_g"], 185)
        self.assertEqual(list(said["bodies"]), ["root", "arm"])

    def test_an_unknown_mass_writes_nothing(self):
        part = cad.solid("a", cad.box(0, 1, 0, 1, 0, 1), Body(material="petg", made="printed"))
        said = mjcf.write(Scene("t", (part,)), State("s", installed=("a",)), self.folder / "out")
        self.assertEqual(said, dict(result="unknown", without_mass={"a": "needs mass_g or fill"}))
        self.assertFalse((self.folder / "out").exists())

    def test_a_model_of_another_hand_is_not_replaced(self):
        (self.folder / "out").mkdir()
        (self.folder / "out" / "model.xml").write_text("<mujoco/>")
        with self.assertRaises(Refusal):
            self.export({"a": (cad.box(0, 9, 0, 9, 0, 9), 1)})


class Falls(Case):
    """Dropped tilted on a floor, a body comes to one of the positions of `rest`."""

    def fall(self, parts, tilt):
        scene, said = self.export(parts)
        positions = rest.rest(list(scene.instances))["positions"]
        floor = said["lowest_z_m"] - 0.2
        model, data = self.load(f'<geom type="plane" size="1 1 .1" pos="0 0 {floor}"/>')
        mujoco.mju_axisAngle2Quat(data.qpos[3:7], np.array([0.8, 0.6, 0.0]), np.radians(tilt))
        model.dof_damping[:] = [0.02, 0.02, 0.02, 2e-5, 2e-5, 2e-5]  # it has to stop
        for _ in range(4000):
            mujoco.mj_step(model, data)
        down = data.xmat[1].reshape(3, 3).T @ np.array([0, 0, -1.0])
        height = (data.xipos[1][2] - floor) * 1000
        found = [p for p in positions
                 if np.degrees(np.arccos(np.clip(down @ p["down"], -1, 1)))
                 <= p.get("free_deg", 0) + 3 and abs(height - p["com_height_mm"]) < 0.5]
        self.assertTrue(found, (down.round(3), round(height, 2), positions))

    def test_a_box(self):
        self.fall({"a": (cad.box(0, 60, 0, 40, 0, 20), 50)}, 40)

    def test_a_cylinder(self):
        self.fall({"a": (cad.cylinder(30, 0, 60), 50)}, 70)

    def test_two_bodies_as_one(self):
        self.fall({"a": (cad.box(0, 60, 0, 30, 0, 10), 20),
                   "b": (cad.box(0, 15, 0, 30, 10, 50), 60)}, 110)


class Hinges(Case):
    PARTS = {"base": (cad.box(-10, 10, -5, 5, -10, 10), 10),
             "arm": (cad.box(10, 40, 20, 24, 3, 7), 5),
             "tip": (cad.box(40, 50, 20, 24, 3, 7), 5)}
    HINGES = (Hinge("hand", ("tip",), (40, 22, 5), "+Y", on="shoulder"),
              Hinge("shoulder", ("arm",), (10, 22, 5), "+Y", range_deg=(-30, 90)))

    def test_it_turns_about_its_axis_by_the_right_hand(self):
        self.export(self.PARTS, self.HINGES)
        model, data = self.load()
        self.assertEqual(data.ncon, 0)
        data.joint("shoulder").qpos = np.pi / 2
        mujoco.mj_forward(model, data)
        # About +Y the +X of the arm goes down; what it carries goes with it.
        np.testing.assert_allclose(data.geom("arm").xpos, (0.010, 0.022, -0.010), atol=1e-6)
        np.testing.assert_allclose(data.geom("tip").xpos, (0.010, 0.022, -0.030), atol=1e-6)
        np.testing.assert_allclose(model.joint("shoulder").range, np.radians((-30, 90)))
        data.joint("hand").qpos = -np.pi / 2
        mujoco.mj_forward(model, data)
        np.testing.assert_allclose(data.geom("tip").xpos, (0.015, 0.022, -0.025), atol=1e-6)

    def test_a_wrong_hinge_is_refused(self):
        part = cad.solid("a", cad.box(0, 1, 0, 1, 0, 1), heavy(1))
        for wrong in (Hinge("w", ("b",), (0, 0, 0), "+Y"), Hinge("w", ("a",), None, "+Y"),
                      Hinge("w", ("a",), (0, 0, 0), "up"), Hinge("root", ("a",), (0, 0, 0), "+Y"),
                      Hinge("w", ("a",), (0, 0, 0), "+Y", on="w")):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "hinge"):
                project._check_scene(Scene("t", (part,), hinges=(wrong,)), {})


class Shapes(Case):
    def test_a_tyre_round_its_hub_is_a_cylinder(self):
        tyre = disc(30, 10, 0) - disc(20, 12, 0)
        _, said = self.export({"tyre": (tyre, 20), "hub": (disc(20, 10, 0), 10),
                               "base": (cad.box(-5, 5, 10, 20, -5, 5), 5)},
                              hinges=(Hinge("wheel", ("tyre", "hub"), (0, 0, 0), "+Y"),))
        told = said["shapes"]["tyre"]
        self.assertEqual((told["shape"], told["filled_by"]), ("cylinder", ["hub"]))
        self.assertLess(told["extra_mm"] + told["missing_mm"], 0.1)
        self.assertEqual(said["start_overlaps"], [])

    def test_a_bore_on_the_axle_of_the_carrier_and_ribs_do_not_break_a_wheel(self):
        ribs = [Rot(0, angle, 0) * Pos(0, 0, -29.5) * cad.box(-1, 1, -5, 5, -0.7, 0.7)
                for angle in range(0, 360, 15)]
        tyre = (disc(29, 10, 0) - disc(5, 12, 0)).fuse(*ribs)
        _, said = self.export({"tyre": (tyre, 20), "axle": (disc(4.95, 20, 5), 5),
                               "base": (cad.box(-5, 5, 15, 25, -5, 5), 5)},
                              hinges=(Hinge("wheel", ("tyre",), (0, 0, 0), "+Y"),))
        self.assertEqual(said["shapes"]["tyre"]["shape"], "cylinder")

    def test_a_hollow_stays_open(self):
        cup = cad.box(-30, 30, -30, 30, 0, 40) - cad.box(-25, 25, -25, 25, 5, 41)
        _, said = self.export({"cup": (cup, 50)})
        told = said["shapes"]["cup"]
        self.assertEqual(told["shape"], "pieces")
        self.assertLess(told["extra_mm"], 2)
        # A ball of the project's own file falls to the bottom of the cup, not onto its rim.
        model, data = self.load('<body name="ball" pos="0 0 0.1"><freejoint/>'
                                '<geom size="0.01" mass="0.01"/></body>'
                                '<geom type="plane" size="1 1 .1"/>')
        for _ in range(1000):
            mujoco.mj_step(model, data)
        self.assertLess(data.body("ball").xpos[2] - data.body("root").xpos[2], 0.02)


class Command(Case):
    def test_the_example_of_the_guide_runs(self):
        model3d, robot, run = [block for language, block in re.findall(
            r"```(python|xml)\n(.*?)```", GUIDE.read_text(), re.S)
            if "Hinge(\"wheel_l\", (\"tyre_l\", \"hub_l\")" not in block]
        for name, text in (("model3d.py", model3d), ("robot.xml", robot), ("run.py", run)):
            (self.folder / name).write_text(text)
        done = subprocess.run([sys.executable, "-m", "agent3d.cli", "export", "mujoco",
                               "--project", str(self.folder), "--out",
                               str(self.folder / "robot-mujoco")],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = json.loads(done.stdout)
        self.assertEqual((said["result"], said["lowest_z_m"], said["start_overlaps"]),
                         ("written", -0.03, []))
        done = subprocess.run([sys.executable, "run.py"], capture_output=True, text=True,
                              cwd=self.folder)
        self.assertGreater(float(done.stdout.split()[-1]), 0.1, done.stderr)


if __name__ == "__main__":
    unittest.main()
