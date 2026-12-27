"""route: what it proposes `check` confirms, and a way too narrow is not proposed."""
from fault_base import BOUGHT, PRINTED, Case, box, product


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


ENDS = ("--end", "a@4,10,10,+X", "--end", "b@36,10,10,-X", "--diameter-mm", "2")
CASES = [
    Case("route_narrow_slot", "route", slot, 6, 1.5, ("no_way",), ENDS),
    Case("route_hole", "route", partition, PRINTED, BOUGHT, ("no_way",), ENDS),
]
