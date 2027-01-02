"""R-MODEL-008, R-MODEL-009: GROUPS with envelopes (D-20270102-05): refused at load when wrong,
`quick` and `ready` watch the boxes, `list` shows the tree."""
import json
import unittest

from tests.test_ask import model_file, say

HEAD = """
def load():
    p = Body(material="petg", made="printed")
    parts = (cad.solid("housing", cad.box(0, 43, 0, 30, 0, 10), p), cad.solid("lid", cad.box(0, 40, 0, 30, 10, 20), p),
             cad.solid("cam", cad.box(5, 10, 5, 10, 12, 18), p), cad.solid("mast", cad.box(50, 60, 0, 30, 0, 50), p))
    return Scene("t", parts), {"s": State("s", tuple(x.id for x in parts))}, {}
"""


def folder(test, groups):
    return model_file(test, f"GROUPS = {groups}\n" + HEAD)


class Groups(unittest.TestCase):
    def refused(self, groups, *words):
        code, text = say("list", "--project", str(folder(self, groups)), "--json")
        self.assertEqual(code, 2, text)
        for word in words:
            self.assertIn(word, text)

    def test_a_member_that_matches_nothing_is_refused(self):
        self.refused('{"block": Group(("housing", "gear*"))}', "gear*", "neither a group nor matches a body")

    def test_a_cycle_of_groups_is_refused(self):
        self.refused('{"a": Group(("b",)), "b": Group(("a", "cam"))}', "a cycle of groups", "a > b > a")

    def test_a_body_in_two_sibling_groups_is_refused_but_nesting_is_not(self):
        self.refused('{"a": Group(("cam", "lid")), "b": Group(("cam",))}', "'cam' is in 'a' and in 'b'")
        nested = folder(self, '{"a": Group(("cam", "b")), "b": Group(("cam", "lid"))}')
        self.assertEqual(say("list", "--project", str(nested), "--json")[0], 0)

    def test_a_group_named_as_a_body_and_a_wrong_box_are_refused(self):
        self.refused('{"cam": Group(("lid",))}', "also a body")
        self.refused('{"a": Group(("lid",), box=(0, 1, 2))}', "six bounds")

    def test_list_shows_the_tree_with_the_sizes_of_the_boxes(self):
        path = folder(self, '{"block": Group(("housing", "lid", "top"), box=(0, 40, 0, 30, 0, 20)), '
                            '"top": Group(("c*",))}')
        out = json.loads(say("list", "--project", str(path), "--json")[1])["groups"]
        self.assertEqual(out["block"], {"members": ["housing", "lid", "top"], "bodies": 3, "box_mm": [40, 30, 20]})
        self.assertEqual(out["top"], {"members": ["c*"], "bodies": 1})
        self.assertIn("box_mm: 40, 30, 20", say("list", "--project", str(path))[1])

    def test_quick_names_the_body_that_sticks_out_at_any_depth(self):
        path = folder(self, '{"block": Group(("housing", "top"), box=(0, 40, 0, 30, 0, 20)), "top": Group(("lid",))}')
        lines = say("quick", "--project", str(path))[1]
        self.assertIn("housing sticks out of block's envelope by 3.0 mm at +X: shrink or move it, or grow the box", lines)
        self.assertNotIn("lid sticks out", lines)

    def test_a_small_stick_out_is_let_pass_and_boxes_may_overlap(self):
        path = folder(self, '{"block": Group(("mast", "inner"), box=(0, 60, 0, 30, 0, 50)), '
                            '"inner": Group(("lid",), box=(0, 39.95, 0, 30, 10, 20)), "other": Group(("cam",), box=(0, 20, 0, 30, 0, 20))}')
        text = say("quick", "--project", str(path))[1]
        self.assertNotIn("sticks out", text)
        self.assertNotIn("overlap by", text.replace("lid / cam", ""))

    def test_a_change_of_only_groups_is_reported_by_quick(self):
        source = '{"block": Group(("housing", "lid"), box=(0, %s, 0, 30, 0, 20))}'
        path = folder(self, source % 43)
        say("ready", "--project", str(path), "--workers", "1")
        self.assertNotIn("sticks out", say("quick", "--project", str(path))[1])
        (path / "model3d.py").write_text((path / "model3d.py").read_text().replace(source % 43, source % 40))
        self.assertIn("housing sticks out of block's envelope by 3.0 mm at +X", say("quick", "--project", str(path))[1])

    def test_the_envelope_is_checked_in_the_first_declared_state_whatever_the_names_and_runs(self):
        source = """
GROUPS = {"block": Group(("housing", "lid"), box=(0, 40, 0, 30, 0, 20))}
def load():
    p = Body(material="petg", made="printed")
    parts = (cad.solid("housing", cad.box(0, 40, 0, 30, 0, 10), p), cad.solid("lid", cad.box(0, 40, 0, 30, 10, 20), p))
    moved = cad.solid("lid", cad.box(0, 40, 0, 30, 60, 70), p)
    return Scene("t", parts), {"z_closed": State("z_closed", ("housing", "lid")),
                               "a_open": State("a_open", ("housing", "lid"), shapes={"lid": moved.shape})}, {}
"""
        path = model_file(self, source)
        for more in ((), ("--state", "a_open")):
            self.assertNotIn("sticks out", say("ready", "--project", str(path), "--workers", "1", *more)[1])
        open_first = source.replace('{"z_closed": State("z_closed", ("housing", "lid")),\n                               "a_open": State("a_open", ("housing", "lid"), shapes={"lid": moved.shape})}',
                                    '{"a_open": State("a_open", ("housing", "lid"), shapes={"lid": moved.shape})}')
        path = model_file(self, open_first)
        self.assertIn("lid sticks out of block's envelope by 50.0 mm at +Z", say("ready", "--project", str(path), "--workers", "1")[1])
