"""One record of a screw and what the tool makes of it."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import types
import unittest
from argparse import Namespace
from dataclasses import replace

from agent3d import Joint, Load, Operation, Scene, Screw, State, Step, project
from agent3d.checks import runner
from agent3d.checks.apart import disassemble
from agent3d.boxes import along
from agent3d.commands.moves import state_of

from agent3d import cad

SCREW = Screw("s", thread_mm=3, length_mm=8, head_mm=(5.5, 3), at=(10, 5, 12), axis="-Z",
              through={"lid": 2}, into="box", tool_mm=(6, 40), state="open")


def lidded(screw=SCREW, hole=3.4, tapped=2.5, wall=None, loads=()):
    """A project: a lid screwed to a box, perhaps with a wall above."""
    box = cad.box(0, 20, 0, 10, 0, 10)
    if tapped:
        box -= cad.cylinder(tapped, 2, 10).moved(cad.cad.Location((10, 5, 0)))
    lid = cad.box(0, 20, 0, 10, 10, 12) - cad.cylinder(hole, 10, 12).moved(
        cad.cad.Location((10, 5, 0)))
    parts = [cad.solid("lid", lid), cad.solid("box", box)]
    if wall:
        parts.append(cad.solid("wall", cad.box(0, 20, 0, 10, wall, wall + 2)))
    names = tuple(part.id for part in parts)
    states = {"open": State("open", installed=names),
              "bare": State("bare", installed=tuple(n for n in names if n != "lid"),
                            absent={"lid": "off"})}
    scene = Scene("m", tuple(parts), loads=loads, screws=(screw,))
    return types.SimpleNamespace(load=lambda: (scene, states, {}))


def results(module):
    run = runner.run("m", *project.read(module), workers=1)
    return {name: record["result"] for name, record in run["results"].items()}


def tilted(module, degrees=15, about=(1, 0, 0)):
    """The whole product turned: faces and screws are along none of the axes."""
    scene, states, requests = module.load()
    turn = cad.cad.Location((0, 0, 0), about, degrees)

    def point(at):
        found = cad.cad.Vertex(*at).moved(turn)
        return found.X, found.Y, found.Z

    scene = replace(scene, instances=tuple(cad.solid(part.id, part.shape.moved(turn), part.body)
                                           for part in scene.instances),
                    screws=tuple(replace(one, at=point(one.at), axis=point(along(one.axis, 1)))
                                 for one in scene.screws))
    return types.SimpleNamespace(load=lambda: (scene, states, requests))


class Screws(unittest.TestCase):
    def test_tilting_the_whole_product_changes_no_answer(self):
        for case in (dict(), dict(wall=30), dict(hole=2.5),
                     dict(loads=(Load("push", "lid", ((1, 1, 12), 2), (0, 0, -1)),))):
            upright = results(lidded(**{**case, "loads": ()}))
            for degrees, about in ((15, (1, 0, 0)), (40, (1, 1, 0))):
                self.assertEqual(results(tilted(lidded(**{**case, "loads": ()}), degrees, about)),
                                 upright, (case, degrees))

    def test_a_tilted_screw_is_taken_out_along_its_axis(self):
        scene, states, requests = project.read(tilted(lidded()))
        steps, stuck, _ = disassemble(scene, states["open"], [], requested=project.declared(requests),
                                      workers=1)
        self.assertEqual(([step["bodies"] for step in steps], stuck), ([["s"], ["lid"]], {}))
        way, = steps[0]["moves"]
        for said, expected in zip(way[0], (0, -0.258819, 0.965926)):
            self.assertAlmostEqual(said, expected, 5)

    def test_a_part_of_a_tilted_face_leaves_the_way_its_screw_does(self):
        # A display in a pocket of a body, under a frame held by one screw.
        hole = lambda diameter, z0, z1: cad.cylinder(diameter, z0, z1).moved(
            cad.cad.Location((5, 20, 0)))
        parts = (cad.solid("body", cad.box(0, 60, 0, 40, 0, 20) - cad.box(10, 50, 10, 30, 15, 20)
                           - hole(2.5, 6, 24)),
                 cad.solid("display", cad.box(10.7, 49.3, 10.7, 29.3, 15, 20)),
                 cad.solid("frame", cad.box(0, 60, 0, 40, 20, 22) - cad.box(14, 46, 14, 26, 20, 22)
                           - hole(3.4, 18, 24)))
        screw = replace(SCREW, at=(5, 20, 22), thread_mm=3, length_mm=10, through={"frame": 2},
                        into="body", tool_mm=(6, 50))
        states = {"open": State("open", installed=tuple(part.id for part in parts))}
        module = types.SimpleNamespace(load=lambda: (Scene("m", parts, screws=(screw,)),
                                                     states, {}))
        for product in (module, tilted(module), tilted(module, 67, (1, 2, 1))):
            scene, states_, _ = project.read(product)
            steps, stuck, _ = disassemble(scene, states_["open"], [], workers=2)
            self.assertEqual(([step["bodies"] for step in steps], stuck),
                             ([["s"], ["frame"], ["display"]], {}))

    def test_a_vector_along_an_axis_is_that_axis(self):
        self.assertEqual(replace(SCREW, axis=(0, 0, -7.5)).axis, "-Z")

    def test_a_screw_that_goes_nowhere_is_refused(self):
        for axis in ((0, 0, 0), "up", (1, 0), None, 5, (True, 0, 0), [0, "a", 1]):
            with self.assertRaisesRegex(ValueError, "invalid axis"):
                project.read(lidded(replace(SCREW, axis=axis)))

    def test_one_record_gives_the_body_the_states_the_thread_the_request_and_the_joint(self):
        loads = (Load("push", "lid", ((1, 1, 12), 2), (0, 0, -1)),)
        scene, states, requests = project.read(lidded(loads=loads))
        self.assertEqual([part.id for part in scene.instances], ["lid", "box", "s"])
        self.assertEqual(scene.instances[-1].bounds[4:], (4.0, 15.0))
        self.assertIn("s", states["open"].installed)
        self.assertEqual(states["open"].mated, {("s", "box"): "thread"})
        self.assertIn("lid", states["bare"].absent["s"])
        self.assertEqual(sorted(requests), ["apart:open", "assembled:bare", "assembled:open", "screw:s"])
        joint, = scene.joints
        self.assertEqual((joint.a, joint.b, joint.at), ("lid", "box", ((10, 5, 10), 2.75)))
        self.assertEqual(project.read(lidded())[0].joints, ())
        self.assertEqual(set(results(lidded()).values()), {"clear"})

    def test_a_wall_above_blocks_the_tool(self):
        self.assertEqual(results(lidded(wall=30))["screw:s"], "blocked")
        self.assertEqual(results(lidded(wall=56))["screw:s"], "clear")

    def test_a_hole_too_narrow_for_the_shank_is_found(self):
        self.assertEqual(results(lidded(hole=2.5))["assembled:open"], "blocked")

    def test_the_screw_comes_out_first_and_then_the_lid(self):
        scene, states, _ = project.read(lidded())
        steps, _, _ = disassemble(scene, states["open"], [], workers=1)
        # The box does not come off the thread, so the lid is next, not the box.
        self.assertEqual([(step["bodies"], step["axis"]) for step in steps],
                         [(["s"], "+Z"), (["lid"], "+Z")])

    def test_the_state_of_a_screw_is_not_one_of_the_project(self):
        scene, states, _ = project.read(lidded())
        one = {name: states[name] for name in ("open", "screw:s")}
        self.assertEqual(state_of(Namespace(state=None), "rest", scene, one).name, "open")

    def test_a_screw_leaves_along_its_axis_and_still_holds_and_locks(self):
        def moved(group, axis):
            scene, states, _ = lidded().load()
            request = dict(state="open", group=group, limit_mm3=0,
                           paths=[Operation(axis, (Step(axis, 20),))])
            module = types.SimpleNamespace(load=lambda: (scene, states, {"move": request}))
            return results(module)["move"]
        self.assertEqual(moved(("s",), "+Z"), "clear")
        self.assertEqual(moved(("lid",), "+Z"), "blocked")  # the head holds it
        self.assertEqual(moved(("box",), "-Z"), "blocked")  # a screwed-on part stays
        self.assertEqual(moved(("lid", "s"), "+Z"), "blocked")  # and so does lid with screw
        self.assertEqual(moved(("box", "lid"), "+X"), "blocked")  # sideways off the screw

    def test_a_moved_screw_is_checked_again(self):
        first = runner.run("m", *project.read(lidded()), workers=1)
        same = runner.run("m", *project.read(lidded()), base=first, workers=1)
        self.assertEqual(len(same["carried_over"]), 4)
        moved = lidded(replace(SCREW, at=(10.5, 5, 12)))
        again = runner.run("m", *project.read(moved), base=first, workers=1)
        self.assertEqual(again["carried_over"], ["assembled:bare"])

    def test_a_wrong_record_is_refused(self):
        for change, why in (({"into": "nope"}, "no such body"), ({"id": "lid"}, "taken"),
                            ({"axis": "Z"}, "invalid axis"), ({"length_mm": 2}, "too short"),
                            ({"state": "bare"}, "not installed")):
            with self.subTest(change), self.assertRaisesRegex(ValueError, why):
                project.read(lidded(replace(SCREW, **change)))
        for change in ({"head_mm": (5, 3)}, {"length_mm": 7}, {"thread_mm": 2.5}):
            with self.subTest(change), self.assertRaisesRegex(ValueError, "its shape is"):
                pin = cad.cylinder(3, -8, 0) + cad.cylinder(5.5, 0, 3)
                project.read(lidded(replace(SCREW, shape=pin, **change)))
        scene, states, _ = lidded().load()
        own = replace(scene, screws=(replace(SCREW, id="t"),))
        request = dict(state="open", group=("lid",), limit_mm3=0, scene=own,
                       paths=[Operation("up", (Step("+Z", 5),))])
        with self.assertRaisesRegex(ValueError, "declared once"):
            project.read(types.SimpleNamespace(load=lambda: (scene, states, {"up": request})))

    def test_a_screw_longer_than_the_tool_needs_its_whole_way_out(self):
        short = replace(SCREW, tool_mm=(6, 2))  # the wall is within 8 mm, not within 2
        self.assertEqual(results(lidded(short, wall=19))["screw:s"], "blocked")
        self.assertEqual(results(lidded(short, wall=24))["screw:s"], "clear")

    def test_a_screw_that_does_not_sit_is_not_clear(self):
        for change, hole, why in (
                ({"at": (10, 5, 17)}, {}, "does not rest"),
                ({"through": {"lid": 0.5}}, {}, "thickness does not fit"),
                ({}, {"tapped": 4}, "holds nothing"),
                ({}, {"tapped": 0}, "no hole")):
            with self.subTest(why):
                module = lidded(replace(SCREW, **change), **hole)
                run = runner.run("m", *project.read(module), workers=1)
                record = run["results"]["screw:s"]
                self.assertEqual(record["result"], "blocked")
                self.assertIn(why, " ".join(row["reason"] for row in record["witnesses"]))

    def test_a_nut_and_a_countersunk_head_sit_right(self):
        lid, box = (part.shape for part in lidded().load()[0].instances)
        axis = cad.cad.Location((10, 5, 0))
        nut = cad.cylinder(5.5, -2.4, 0) - cad.cylinder(3, -2.4, 0)
        sink = cad.cad.Cone(1.7, 2.75, 1.05).moved(cad.cad.Location((10, 5, 11.475)))
        flat = cad.cylinder(3, -8, 0) + cad.cad.Cone(1.5, 2.75, 1.25).moved(
            cad.cad.Location((0, 0, -0.625)))
        for name, parts, screw in (
                ("nut", {"lid": lid, "box": nut.moved(axis).moved(cad.cad.Location((0, 0, 10)))},
                 SCREW),
                ("countersunk", {"lid": lid - sink, "box": box},
                 replace(SCREW, shape=flat, head_mm=(5.5, 1.3)))):
            with self.subTest(name):
                scene = Scene("m", tuple(cad.solid(*item) for item in parts.items()),
                              screws=(screw,))
                states = {"open": State("open", installed=("lid", "box"))}
                module = types.SimpleNamespace(load=lambda: (scene, states, {}))
                self.assertEqual(set(results(module).values()), {"clear"})

    def test_the_joint_of_the_project_wins(self):
        loads = (Load("push", "lid", ((1, 1, 12), 2), (0, 0, -1)),)
        scene, states, _ = lidded(loads=loads).load()
        own = Joint("box", "lid", at=((10, 5, 10), 4))
        scene = replace(scene, joints=(own,))
        module = types.SimpleNamespace(load=lambda: (scene, states, {}))
        self.assertEqual(project.read(module)[0].joints, (own,))

    def test_an_own_shape_is_placed_along_its_axis(self):
        pin = cad.cylinder(2, -8, 0) + cad.cylinder(4, 0, 1)
        screw = replace(SCREW, shape=pin, axis="+X", at=(0, 5, 5), through={})
        scene, _, _ = project.read(lidded(screw))
        self.assertEqual([round(v, 3) for v in scene.instances[-1].bounds],
                         [-1, 8, 3, 7, 3, 7])
