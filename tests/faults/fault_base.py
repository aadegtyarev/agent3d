"""What the fault cases are written with.

A case is a small product with one number that turns it from sound into broken.
`fault` is what the broken one must be answered with; the sound twin must get no
finding at all. Clearances follow specs/requirements.md, "Правило запаса":
u(bought, measured) = 0.5 mm, +1 mm unmeasured; u(printed PETG surface) =
0.15 + 0.004 * the largest size of the body. A pair needs the sum of the two.
"""
from typing import Callable, NamedTuple

from agent3d import Body, Instance, Operation, Scene, State, Step, cad

PRINTED = Body(material="petg", made="printed", hole=False)
BOUGHT = Body(material="bought_generic", made="bought")


class Case(NamedTuple):
    name: str
    command: str
    make: Callable          # value -> (scene, states, requests)
    good: object
    bad: object
    fault: tuple            # None: `bad` is not seen, as the guide says
    args: tuple = ()
    wrong: str = ""         # why the tool answers this case wrongly today
    soft: tuple = ()        # findings the sound twin may have: a risk that is meant


NO_APART = "--without-apart"
"""in the args of a case of `requests`: the rows of the order of taking apart are not looked at"""
UP = Step("+Z", 30)


def box(name, x0, x1, y0, y1, z0, z1, body=BOUGHT):
    return Instance(name, (x0, x1, y0, y1, z0, z1), body=body)


def solid(name, shape, body=PRINTED):
    return cad.solid(name, shape, body)


def move(name, group, *paths, state="closed"):
    """One request; a path is a Step or a list of Steps."""
    operations = [Operation(f"path{i}", tuple(p) if isinstance(p, list) else (p,))
                  for i, p in enumerate(paths)]
    return {name: dict(state=state, group=group, limit_mm3=0, paths=operations)}


def product(parts, requests=None, absent=(), mated=None, shapes=None, **scene):
    """A scene with the state `closed`: everything in place but `absent`."""
    ids = [part.id for part in parts] + [screw.id for screw in scene.get("screws", ())
                                         if screw.id in absent]
    state = State("closed", installed=tuple(i for i in ids if i not in absent),
                  absent={i: "taken off" for i in absent}, mated=mated or {},
                  shapes=shapes or {})
    return Scene("fault", tuple(parts), **scene), {"closed": state}, requests or {}


def hit(request, result, *bodies):
    """A row of `problems` of check."""
    return (request, result, frozenset(bodies))
