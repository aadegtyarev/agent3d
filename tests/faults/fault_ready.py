"""The line of `ready` ends with the command that checks its fix: the sound twin has no line, the
broken one the line and the name of the command (R-ASK-018), as the cases of fault_ask and
fault_other have them."""
from dataclasses import replace

from agent3d import Body, Group, Pair, PrintSettings, Step, cad

from fault_base import BOUGHT, PRINTED, Case, box, move, product, solid
from fault_check import accepted_gap
from fault_ask import clipped_core, cup_held_by, cup_in_case, plate_of, screw_of, wall
from fault_other import ledge, leaning_part, shelf_over_board
from fault_screws_wires import lamp


def held_boxes(second_x):
    """Two boxes, a latch between them, b from x = second_x: they overlap from 10 - second_x."""
    return product([box("a", 0, 10, 0, 10, 0, 10), box("b", second_x, second_x + 10, 0, 10, 0, 10)],
                   pairs=(Pair("b", "a", "held", "a latch"),))


def hook(thickness):
    """A wall of this thickness; its Body accepts a wall of 0.55 mm, as the owner decided."""
    return product([solid("hook", cad.box(0, 30, 0, 30, 0, thickness),
                          replace(PRINTED, accepted={"thin": (0.55, "a hook, computed")}))])


def pressed(said):
    """Two boxes that overlap by 1 mm; the State says the press fit (or not): the bodies are the same."""
    return product([box("a", 0, 10, 0, 10, 0, 10), box("b", 9, 19, 0, 10, 0, 10)],
                   mated={("a", "b"): "1 mm press fit"} if said else None)


def tongue(thickness):
    """A clip's tongue of this thickness; the plugin plugins/tongue.py, asked for the pair, wants 2 mm."""
    return product([box("tongue", 0, thickness, 0, 10, 0, 10), box("socket", thickness + 5, thickness + 15, 0, 10, 0, 10)],
                   pairs=(Pair("tongue", "socket", "glued", "a clip", params={"least_mm": 2}),))


def slider_by_rib(gap):
    """A slider passes a rib `gap` beside it on its way out: two printed parts need their clearance."""
    return product([box("rib", 20, 22, 10 + gap, 14, 0, 6), box("slider", 0, 10, 0, 10, 0, 6)],
                   move("out", ("slider",), Step("+X", 40)))


def rail(said):
    """A slider runs along a rib it touches: a rail, if the pair says so."""
    return product([box("rib", 0, 30, 10, 14, 0, 6), box("slider", 0, 10, 0, 10, 0, 6)],
                   move("out", ("slider",), Step("+X", 40)),
                   pairs=(Pair("slider", "rib", "slides", "a rail"),) if said else ())


def way_out(direction):
    """Box a leaves along a way beside box b, 2 mm off: the request is all that the other case changes."""
    return product([box("a", 0, 10, 0, 10, 0, 10), box("b", 12, 22, 0, 10, 0, 10)],
                   move("out", ("a",), Step(direction, 30)))


def ledge_on(supports):
    """A ledge that reaches 8 mm out in the air, printed with these slicer supports (or none)."""
    body = Body(material="petg", made="printed", print_down="-Z",
                print_settings=PrintSettings(supports=supports))
    return product([solid("part", cad.box(0, 4, 0, 20, 0, 20) + cad.box(4, 12, 0, 20, 14, 18), body)])


def sketched(said):
    """A printed box, a sketch or designed: `ready` blocks while a body is only the planned envelope."""
    return product([box("a", 0, 20, 0, 20, 0, 20, body=replace(PRINTED, sketch=said))])


def enclosed(out_mm):
    """The part of the group `block` (an envelope of 40 x 30 x 20) sticks out of it by out_mm."""
    return product([box("housing", 0, 40 + out_mm, 0, 30, 0, 20)])


def tied_pair(held):
    """Two blocks on a base, held to each other by a latch (each is held alone), and GROUPS names
    them a unit: the unit falls off the base unless something declared holds it (`held`)."""
    pairs = (Pair("b", "a", "held", "a latch"), *([Pair("a", "base", "held", "a screw")] if held else ()))
    return product([box("base", 0, 60, 0, 30, 0, 10), box("a", 5, 20, 5, 25, 10, 20),
                    box("b", 30, 45, 5, 25, 10, 20)], pairs=pairs)


GROUPS = {f"blocked_part_out_of_envelope.{side}": {"block": Group(("housing",), box=(0, 40, 0, 30, 0, 20))}
          for side in ("good", "bad")}
GROUPS |= {f"group_nothing_holds.{side}": {"unit": Group(("a", "b"))} for side in ("good", "bad")}
"""model name -> GROUPS of that model (tests/faults/model3d.py)"""


CASES = [
    Case("check_of_overlap", "ready_check", held_boxes, 20, 9, ("overlaps", "overlaps")),
    Case("check_of_thin", "ready_check", wall, 1.0, 0.5, ("thin", "thin")),
    Case("accepted_wall_of_one_body", "ready_check", hook, 0.55, 0.45, ("thin", "thin")),
    Case("check_of_screw", "ready_check", screw_of, 8, 11, ("screws", "screws")),
    Case("check_of_printing", "ready_check", ledge, 2.3, 2.7, ("printing", "printing")),
    Case("supports_of_a_body_clear_the_overhang", "ready_check", ledge_on, "tree", None, ("printing", "printing")),
    Case("check_of_plugin", "ready_check", plate_of, 12, 8, ("plate_width", "run")),
    Case("check_of_pair_plugin", "ready_check", tongue, 2.5, 1.2, ("tongue", "run")),
    Case("check_of_way", "ready_check", cup_in_case, 0, 2, ("ways", "disassemble")),
    Case("check_of_snaps", "ready_check", clipped_core, "a clip, 0.6 mm", "a clip", ("snaps", "disassemble")),
    Case("quick_overlap_of_changed", "quick", held_boxes, 20, 9, ("overlaps",)),
    Case("quick_state_changed", "quick", pressed, True, False, ("overlaps",)),
    Case("quick_way_changed", "quick", way_out, "+Z", "+X", ("ways",)),
    Case("blocked_part_nothing_holds", "ready_blocked", cup_held_by, 1, 0, ("held", "blocked")),
    Case("blocked_overlap_not_declared", "ready_blocked", held_boxes, 20, 9, ("overlaps", "blocked")),
    Case("blocked_gap_short_on_the_way", "ready_ways_blocked", slider_by_rib, 2, 0.1, ("ways", "blocked")),
    Case("blocked_touch_on_the_way", "ready_ways_blocked", slider_by_rib, 2, 0, ("ways", "blocked")),
    Case("accepted_gap_not_blocked", "ready_ways_blocked", accepted_gap, 0.5, 0.3, ("ways", "blocked")),
    Case("slides_touch_not_blocked", "ready_ways_blocked", rail, True, False, ("ways", "blocked")),
    Case("blocked_sketch_body", "ready_blocked", sketched, False, True, ("sketch", "blocked")),
    Case("blocked_part_out_of_envelope", "ready_blocked", enclosed, 0, 3, ("envelopes", "blocked")),
    Case("group_nothing_holds", "ready_blocked", tied_pair, 1, 0, ("held", "blocked")),
    Case("blocked_knot", "ready_ways_blocked", shelf_over_board, -1.05, 0.5, ("ways", "blocked")),
    Case("blocked_wire_shorter_than_bought", "ready_ways_blocked", lamp, 30.05, 29.95, ("ways", "blocked")),
    Case("check_of_held", "ready_check", cup_held_by, 1, 0, ("held", "disassemble")),
]
