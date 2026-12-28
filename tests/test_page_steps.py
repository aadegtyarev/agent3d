"""The order of disassembly as the page of `view` walks it (visual/steps.js):
pure functions, run by node."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import shutil
import subprocess
import unittest
from pathlib import Path

STEPS = Path(__file__).parents[1] / "agent3d" / "visual" / "steps.js"

# A rear cover, a cup behind it, a battery behind both, and a cap of its own.
ORDER = dict(moves=[dict(bodies=[name], poses=[0, 1, 2], after=after) for name, after in
                    (("rear", []), ("cup", ["rear"]), ("battery", ["cup"]), ("cap", []))],
             held={}, hide=[])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Steps(unittest.TestCase):
    def js(self, expression):
        code = (f"const s = require({json.dumps(str(STEPS))});"
                f"const {{ moves }} = s.stepsOf({json.dumps(ORDER)});"
                f"console.log(JSON.stringify({expression}));")
        done = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def track(self, off, part=""):
        return self.js(f"s.track(moves, new Set({off}), {part or 'undefined'})")

    def test_a_part_takes_only_what_it_waits_for(self):
        self.assertEqual(self.track([], 2), dict(left=[], right=[[0, True], [1, True], [2, True]]))
        self.assertEqual(self.track([0], 1), dict(left=[], right=[[1, True]]))
        self.assertEqual(self.track([], 3), dict(left=[], right=[[3, True]]))

    def test_a_part_that_is_out_goes_back_alone(self):
        self.assertEqual(self.track([0, 1, 2], 2), dict(left=[[2, False]], right=[]))
        # the rear and the cup were put back meanwhile: they come off first
        self.assertEqual(self.track([2], 2),
                         dict(left=[[0, True], [1, True], [2, False]], right=[]))

    def test_the_whole_goes_both_ways(self):
        self.assertEqual(self.track([]), dict(left=[], right=[[k, True] for k in range(4)]))
        self.assertEqual(self.track([0, 3]),
                         dict(left=[[3, False], [0, False]], right=[[1, True], [2, True]]))
        # the battery is out, the rear and the cup are on: off again, in, back
        self.assertEqual(self.track([2])["left"],
                         [[0, True], [1, True], [2, False], [1, False], [0, False]])

    def test_the_slider_places_every_move_and_half_way_goes_to_the_nearer_end(self):
        way = "s.track(moves, new Set([0]))"
        self.assertEqual(self.js(f"s.stops(moves, {way})"), [0, 2, 4, 6, 8])
        self.assertEqual(self.js(f"s.place(moves, new Set([0]), {way}, 0).at"), [0, 0, 0, 0])
        self.assertEqual(self.js(f"s.place(moves, new Set([0]), {way}, 5)"),
                         dict(at=[2, 2, 1, 0], current=[2, True]))
        self.assertEqual(self.js("[...s.offAt(moves, [2, 2, 1, 0])]"), [0, 1])

    def test_a_group_goes_as_one_and_is_waited_for_by_any_of_it(self):
        moves = [dict(bodies=["rear", "switch"], after=[], poses=[0, 1]),
                 dict(bodies=["battery"], after=["switch"], poses=[0, 1])]
        self.assertEqual(self.js(f"s.track({json.dumps(moves)}, new Set(), 1).right"),
                         [[0, True], [1, True]])

    def test_a_part_of_a_group_needs_the_group_out_and_adds_to_its_travel(self):
        way = [[0, 0, 0, 0, 0, 0, 1], [0, 0, 10, 0, 0, 0, 1]]
        side = [[0, 0, 0, 0, 0, 0, 1], [-4, 0, 0, 0, 0, 0, 1]]
        moves = [dict(bodies=["cup", "lid"], after=[], poses=way),
                 dict(bodies=["lid"], after=[], within=["cup", "lid"], poses=side)]
        read = f"s.stepsOf({{ moves: {json.dumps(moves)}, held: {{}}, hide: [] }}).moves"
        track = lambda off, part: self.js(f"s.track({read}, new Set({off}), {part})")
        self.assertEqual(track([], 1)["right"], [[0, True], [1, True]])
        self.assertEqual(track([0, 1], 1)["left"], [[1, False]])
        self.assertEqual(track([0, 1], 0)["left"], [[1, False], [0, False]],
                         "a group goes back with its part in it")
        self.assertEqual(track([1], 1)["left"], [[0, True], [1, False]])
        self.assertEqual(self.js(f"s.moved({read}, [1, 1])"), dict(cup=[0, 0, 10], lid=[-4, 0, 10]))
        boxes = dict(cup=[[0, 0, 0], [10, 10, 10]], lid=[[1, 1, 1], [9, 9, 9]])
        ends = self.js(f"s.moved(s.spread({read}, {json.dumps(boxes)}, 1), [1, 11])")
        self.assertLessEqual(ends["lid"][0] + 9, -1 + 1e-9, "clear of the rest of its group")

    def test_what_is_out_ends_clear_of_the_product_and_of_the_others(self):
        boxes = dict(shell=[[0, 0, 0], [10, 10, 10]], board=[[2, 2, 2], [8, 8, 8]],
                     body=[[10, 0, 0], [30, 10, 10]])
        moves = [dict(bodies=[name], after=[], poses=[[0, 0, 0, 0, 0, 0, 1], [-12, 0, 0, 0, 0, 0, 1]])
                 for name in ("shell", "board")]
        ends = self.js(f"s.spread({json.dumps(moves)}, {json.dumps(boxes)}, 1)"
                       ".map((move) => move.poses[move.poses.length - 1][0])")
        # the board's checked way is enough; the shell left first and ends beyond it
        self.assertEqual(ends, [-21, -12])

    def test_what_leaves_first_ends_furthest_and_nothing_is_driven_through(self):
        # on one axis: a cap, then the rim round the hub, then the tyre
        boxes = dict(hub=[[0, 0, 0], [10, 10, 10]], rim=[[-1, -1, 2], [11, 11, 8]],
                     tyre=[[-2, -2, 2], [12, 12, 8]], cap=[[3, 3, 10], [7, 7, 12]])
        way = [[0, 0, 0, 0, 0, 0, 1], [0, 0, 12, 0, 0, 0, 1]]
        moves = [dict(bodies=[name], after=[], poses=way) for name in ("cap", "rim", "tyre")]
        ends = self.js(f"s.spread({json.dumps(moves)}, {json.dumps(boxes)}, 1)"
                       ".map((move) => move.poses[move.poses.length - 1][2])")
        cap, rim, tyre = ([boxes[name][side][2] + end for side in (0, 1)]
                          for name, end in zip(("cap", "rim", "tyre"), ends))
        self.assertGreater(rim[0], tyre[1])
        self.assertGreater(cap[0], rim[1], "parked on no later way")
        # the tap order: the rim first, the cap is taken after it and goes on past
        again = self.js(f"s.spread({json.dumps(moves)}, {json.dumps(boxes)}, 1, [1, 2, 0])"
                        ".map((move) => move.poses[move.poses.length - 1][2])")
        self.assertGreater(boxes["rim"][0][2] + again[1], boxes["cap"][1][2] + again[0])

    def test_a_group_stops_with_room_for_what_leaves_it(self):
        side = lambda x: [[0, 0, 0, 0, 0, 0, 1], [x, 0, 0, 0, 0, 0, 1]]
        boxes = dict(stop=[[-30, 0, 0], [-25, 10, 10]], cup=[[0, 0, 0], [10, 10, 10]],
                     fan=[[2, 2, 2], [8, 8, 8]])
        moves = [dict(bodies=["stop"], after=[], poses=side(-1)),
                 dict(bodies=["cup", "fan"], after=[], poses=side(-12)),
                 dict(bodies=["fan"], after=[], within=["cup", "fan"], poses=side(14))]
        ends = self.js(f"s.spread({json.dumps(moves)}, {json.dumps(boxes)}, 1)"
                       ".map((move) => move.poses[move.poses.length - 1][0])")
        self.assertLess(-25 + ends[0], 0 + ends[1], "the part that left first is beyond the group")
        self.assertGreater(2 + ends[2] + ends[1], -25 + ends[0] + 5, "also beyond the fan taken out")


if __name__ == "__main__":
    unittest.main()
