"""One body of a sound scene pushed a little, anywhere: `check` must notice.

Nine bought cubes 1.05 mm apart (1.0 needed), each lifted out. The seed picks a
body and a shift; a shift is kept only when arithmetic on the boxes says that the
body now overlaps a neighbour or comes closer than 1.0 mm, by 0.05 mm either way.
"""
import math
import random

from fault_base import UP, Case, box, hit, move, product

CUBES = [(x * 11.05, x * 11.05 + 10, y * 11.05, y * 11.05 + 10, 0, 10)
         for x in range(3) for y in range(3)]


def grid(moved):
    bounds = list(CUBES)
    if moved:
        index, shift = moved
        bounds[index] = tuple(value + shift[n // 2] for n, value in enumerate(bounds[index]))
    requests = {}
    for n in range(len(bounds)):
        requests |= move(f"lift{n}", (f"cube{n}",), UP)
    return product([box(f"cube{n}", *b) for n, b in enumerate(bounds)], requests)


def verdict(a, b):
    """What boxes `a` (moved) and `b` are to each other, None near a threshold."""
    apart = [max(a[i] - b[i + 1], b[i] - a[i + 1]) for i in (0, 2, 4)]
    if max(apart) < -0.05:
        return "blocked"
    gap = math.hypot(*(max(d, 0) for d in apart))
    return "at_risk" if max(apart) > 0 and gap < 0.95 else None


def faults(count, seed=1):
    draw = random.Random(seed)
    found = []
    while len(found) < count:
        index = draw.randrange(len(CUBES))
        way = [draw.gauss(0, 1) for _ in range(3)]
        size = draw.uniform(0.15, 1.6) / math.hypot(*way)
        shift = tuple(round(size * w, 3) for w in way)
        here = grid((index, shift))[0].instances
        for other in range(len(CUBES)):
            result = None if other == index else verdict(here[index].bounds, here[other].bounds)
            if result:
                request = "assembled:closed" if result == "blocked" else f"lift{index}"
                found.append(((index, shift),
                              hit(request, result, f"cube{index}", f"cube{other}")))
                break
    return found


CASES = [Case(f"moved_{n}", "requests", grid, None, moved, fault)
         for n, (moved, fault) in enumerate(faults(10))]
