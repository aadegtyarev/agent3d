"""A short peak against an independent network: the walls, the air and every
body apart, each body with its own heat capacity and its own way to the air."""
import math
import unittest

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from agent3d import heat, thermal
from agent3d.scene import Cooling


def network(case, end, room):
    """(the air rise, {id: the rise of a body over the room}) after the peak has
    lasted, solved in time: the walls hold their capacity, the air none, every
    body its own."""
    load, cooling, free = case["load"], case["cooling"], case["free"]
    box, t0 = load.box, room + heat.ZERO_C
    e = thermal.ENDS.index(end)
    nodes = load.nodes[e][0] if load.ids else ((), ())
    stirred = bool(cooling.stir or cooling.fan_m3_h)
    area = sum(box.area.values())

    def surf(body_rise, air, size):
        return heat.surface_w(body_rise - air, size[0], size[1], room + air, end, stirred)

    def flux(air, wall):
        inner = air - wall
        h = heat._inside(box, max(abs(inner), 1e-6), t0 + wall, end, cooling)
        return area * inner / (1 / h + box.wall / box.k)

    def bodies(air, t, level):
        """(W into the air, W into each node's own balance out of it)."""
        faces = heat._wall_faces(box, air, t0, end, cooling) if nodes and nodes[level] else None
        into_air, left = 0.0, []
        for i, node in enumerate(nodes[level]):
            around = room + (air if node.inside else 0.0)
            over = t[i] + room - around
            given = heat.surface_w(over, node.area, node.length, around, end, stirred) + node.air * over
            out = given + sum(g * (t[i] - t[j]) for j, g in node.links)
            into_air += given if node.inside else 0.0
            for wall in node.walls:
                k_w, g, share, between = heat._spot(wall, air, room, *faces)
                q = (t[i] + room - between) / (k_w + 1 / g)
                out += q
                into_air += q * share
            left.append(node.power - out)
        return into_air, left

    def air_of(wall, loose, t, level):
        def spare(air):
            return (sum(surf(one, air, body["size"]) for one, body in zip(loose, free))
                    + bodies(air, t, level)[0] - flux(air, wall)
                    - heat.air_w(box, max(air, 1e-9), t0, end, cooling))
        return brentq(spare, -15.0, 3000.0, xtol=1e-7)

    def slope(_, y):
        wall, loose, t = y[0], y[1:1 + len(free)], y[1 + len(free):]
        air = air_of(wall, loose, t, 1)
        walls = (flux(air, wall) - heat._outside(box, max(wall, 1e-6), t0, end)) / case["walls_j_k"]
        return [walls,
                *((body["w"][1] - surf(one, air, body["size"])) / body["j_k"]
                  for one, body in zip(loose, free)),
                *(w / c for w, c in zip(bodies(air, t, 1)[1], case["node_j_k"]))]

    start = thermal._air_rise(load, 0, 0, room, end, cooling)[0]
    wall = heat.surface_rise(box, start, t0, end, cooling) if start > 1e-3 else 0.0
    loose = [start + (heat.part_rise(body["w"][0], body["size"][0], body["size"][1],
                                     room + start, end, stirred)) for body in free]
    t = [one - room for one in heat.network(box, nodes[0], start, room, end, cooling)[0]] \
        if load.ids else []
    found = solve_ivp(slope, (0, load.peak_s), [wall, *loose, *t], method="LSODA",
                      rtol=1e-5, atol=1e-4)
    assert found.success, found.message
    last = found.y[:, -1]
    ids = [*(f"free{i}" for i in range(len(free))), *load.ids]
    return (air_of(last[0], last[1:1 + len(free)], last[1 + len(free):], 1),
            dict(zip(ids, last[1:])))


def said_bodies(case, end, room):
    """{id: the rise over the room the tool says for a body at the peak}."""
    load = case["load"]
    records = [dict(id=f"free{i}", power=body["w"], j_k=body["known"] and body["j_k"],
                    areas=(body["size"][0],) * 2, length=body["size"][1], inside=True,
                    wall=False, max_c=None) for i, body in enumerate(case["free"])]
    records += [dict(id=key, power=(1, 1), j_k=None, wall=False, max_c=None) for key in load.ids]
    found = thermal._one_end(case["cooling"], records, load, end, room, 0)[0]
    return {key: pair[1] - room for key, pair in found.items() if key != "air"}


def said(case, end, room):
    """(the air rise the tool says for the peak, typical, steady)."""
    load, cooling = case["load"], case["cooling"]
    typical, steady = (thermal._air_rise(load, 0, level, room, end, cooling)[0]
                       for level in (0, 1))
    return (thermal._peak_rise(load, 0, typical, steady, room + heat.ZERO_C, end, cooling),
            typical, steady)


def random_case(rng, sinks=None):
    """A housing, one to four bodies, with or without declared paths, light and
    heavy, a peak of 1 min to 10 h."""
    def lu(low, high):
        return float(math.exp(rng.uniform(math.log(low), math.log(high))))

    sides = [lu(.04, .4) for _ in range(3)]
    face = lambda i, j: sides[i] * sides[j]
    area = {"+Z": face(0, 1), "-Z": 0.0 if rng.random() < .7 else face(0, 1), "+X": face(1, 2),
            "-X": face(1, 2), "+Y": face(0, 2), "-Y": face(0, 2)}
    thick, k = lu(.001, .006), lu(.15, .3) if rng.random() < .8 else 150.0
    box = heat.Box(area, sides[2], face(0, 1) / 2 / (sides[0] + sides[1]), thick, k, .9)
    sinks = rng.random() < .6 if sinks is None else sinks
    n = int(rng.integers(1, 5))
    low = float(rng.choice([0, .02, .5, .95]))
    peak = [lu(.3, 8) for _ in range(n)]
    free, joined = [], list(range(n)) if sinks else []
    if sinks:
        joined = [i for i in range(n) if rng.random() < .7] or [0]
    for i in range(n):
        if i not in joined:
            watts = 0.0 if rng.random() < .3 else peak[i]
            free.append(dict(w=(watts * low, watts), j_k=lu(.5, 3000), known=rng.random() < .8,
                             size=(lu(2e-4, 2e-2), lu(.01, .1))))
    m = len(joined)
    inside = [bool(rng.random() < .85) for _ in range(m)]
    areas, lengths = [lu(2e-4, 2e-2) for _ in range(m)], [lu(.01, .1) for _ in range(m)]
    air = [1 / lu(1, 50) if rng.random() < .3 else 0.0 for _ in range(m)]
    links = [[] for _ in range(m)]
    for i in range(m):
        for j in range(i):
            if rng.random() < .5:
                g = 1 / lu(.3, 50)
                links[i].append((j, g))
                links[j].append((i, g))
    total_area = sum(area.values())
    walls = [((lu(.3, 50), math.sqrt(areas[i] / 6 / math.pi), thick * k,
               None if rng.random() < .7 else (.1, 1.0), total_area / 2 / m),)
             if rng.random() < .6 else () for i in range(m)]

    def nodes(e, level):
        return tuple(heat.Node(peak[i] * (low if level == 0 else 1.0),
                               0.0 if air[i] else areas[i] * (1, .8)[e], lengths[i], inside[i],
                               air[i], tuple(links[i]), walls[i]) for i, _ in enumerate(joined))

    total = tuple(sum(body["w"][level] for body in free)
                  + sum(peak[i] * (low if level == 0 else 1.0)
                        for i, there in enumerate(inside) if there) for level in (0, 1))
    mass = lu(.02, 2)
    opening = lu(1, 20)
    vents = dict(low_cm2=opening, high_cm2=opening)
    cooling = [Cooling(), Cooling(**vents), Cooling(**vents, fan_m3_h=lu(1, 20)),
               Cooling(stir=True)][int(rng.integers(0, 4))]
    node_j_k = [lu(.5, 3000) for _ in joined]
    load = thermal.Load(box, total, lu(60, 36000), mass,
                        tuple(map(str, range(m))),
                        tuple((tuple(nodes(e, level) for level in (0, 1)),) for e in (0, 1)),
                        mass, tuple(c if rng.random() < .8 else None for c in node_j_k))
    return dict(load=load, cooling=cooling, free=free, node_j_k=node_j_k,
                walls_j_k=mass * thermal.MASS_J_PER_KG_K[0])


class AgainstANetwork(unittest.TestCase):
    def test_never_cooler_than_the_network(self):
        rng = np.random.default_rng(1)
        for number in range(12):
            case = random_case(rng, sinks=number % 2 == 0)
            end, room = thermal.ENDS[number % 3 == 0], (20.0, 30.0)[number % 2]
            rise, typical, steady = said(case, end, room)
            if steady <= typical + .05:
                continue
            with self.subTest(number):
                air, solved = network(case, end, room)
                self.assertGreaterEqual(rise, air - .1)
                self.assertLessEqual(rise, steady)
                for key, told in said_bodies(case, end, room).items():
                    self.assertGreaterEqual(told, solved[key] - .1, key)
