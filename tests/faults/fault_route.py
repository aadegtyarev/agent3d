"""route: what it proposes `check` confirms, and a way too narrow is not proposed."""
from fault_base import BOUGHT, PRINTED, Case, Step, box, move, product


def room(*inside):
    """A closed box of bought slabs with a connector at each end of it."""
    return [box("floor", -2, 42, -2, 22, -2, 0), box("roof", -2, 42, -2, 22, 20, 22),
            box("near", -2, 42, -2, 0, 0, 20), box("far", -2, 42, 20, 22, 0, 20),
            box("left", -2, 0, 0, 20, 0, 20), box("right", 40, 42, 0, 20, 0, 20),
            box("a", 0, 4, 7, 13, 7, 13), box("b", 36, 40, 7, 13, 7, 13), *inside]


def slot(width):
    """A bought partition with a slot; a 2 mm wire and its room need 3 mm."""
    return product(room(box("p1", 19, 21, 0, 10 - width / 2, 0, 20),
                        box("p2", 19, 21, 10 + width / 2, 20, 0, 20)))


def partition(body):
    """A whole partition: drilled when printed, in the way when bought."""
    return product(room(box("p", 19, 21, 0, 20, 0, 20, body)))


def low_wall(body):
    """A partition across 16 of 20: a printed one is drilled (about 32 mm), a bought
    one is gone round through the opening at the side, a good deal longer."""
    return product(room(box("p", 19, 21, 0, 16, 0, 20, body)))


def flap(stroke):
    """A flap that lifts `stroke` mm across the way: it sweeps the whole section when
    it lifts 14."""
    return product(room(box("flap", 18, 22, 0, 20, 0, 6)), move("lift", ("flap",), Step("+Z", stroke)))


def plate(stroke):
    """A plate 3 mm thick, 20 x 20, that moves `stroke` mm along Y across the way; the wire
    passes at Y 10: at 100 it sweeps the whole room."""
    return product(room(box("plate", 18, 21, 0, 3, 0, 20)), move("slide", ("plate",), Step("+Y", stroke)))


ENDS = ("--end", "a@4,10,10,+X", "--end", "b@36,10,10,-X", "--diameter-mm", "2")
CASES = [
    Case("route_narrow_slot", "route", slot, 6, 1.5, ("no_way",), ENDS),
    Case("route_bought_length", "route", low_wall, PRINTED, BOUGHT, ("no_way",),
         (*ENDS, "--bought-mm", "35")),
    Case("route_swept_volume", "route", flap, 1, 14, ("no_way",), ENDS),
    Case("route_swept_thin_plate", "route", plate, 2, 100, ("no_way",), ENDS),
    Case("route_hole", "route", partition, PRINTED, BOUGHT, ("no_way",), ENDS),
]
