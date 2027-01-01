"""The line of `ready` ends with the command that checks its fix: the sound twin has no line, the
broken one the line and the name of the command (R-ASK-018), as the cases of fault_ask and
fault_other have them."""
from agent3d import Pair

from fault_base import Case, box, product
from fault_ask import clipped_core, cup_held_by, cup_in_case, plate_of, screw_of, wall
from fault_other import ledge, leaning_part, shelf_over_board
from fault_screws_wires import lamp


def held_boxes(second_x):
    """Two boxes, a latch between them, b from x = second_x: they overlap from 10 - second_x."""
    return product([box("a", 0, 10, 0, 10, 0, 10), box("b", second_x, second_x + 10, 0, 10, 0, 10)],
                   pairs=(Pair("b", "a", "held", "a latch"),))


CASES = [
    Case("check_of_overlap", "ready_check", held_boxes, 20, 9, ("overlaps", "overlaps")),
    Case("check_of_thin", "ready_check", wall, 1.0, 0.5, ("thin", "thin")),
    Case("check_of_screw", "ready_check", screw_of, 8, 11, ("screws", "screws")),
    Case("check_of_printing", "ready_check", ledge, 2.3, 2.7, ("printing", "printing")),
    Case("check_of_plugin", "ready_check", plate_of, 12, 8, ("plate_width", "run")),
    Case("check_of_way", "ready_check", cup_in_case, 0, 2, ("ways", "disassemble")),
    Case("check_of_snaps", "ready_check", clipped_core, "a clip, 0.6 mm", "a clip", ("snaps", "disassemble")),
    Case("quick_overlap_of_changed", "quick", held_boxes, 20, 9, ("overlaps",)),
    Case("blocked_part_nothing_holds", "ready_blocked", cup_held_by, 1, 0, ("held", "blocked")),
    Case("blocked_overlap_not_declared", "ready_blocked", held_boxes, 20, 9, ("overlaps", "blocked")),
    Case("blocked_knot", "ready_ways_blocked", shelf_over_board, -1.05, 0.5, ("ways", "blocked")),
    Case("blocked_wire_shorter_than_bought", "ready_ways_blocked", lamp, 30.05, 29.95, ("ways", "blocked")),
    Case("check_of_held", "ready_check", cup_held_by, 1, 0, ("held", "disassemble")),
]
