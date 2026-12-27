"""The copies laid out on beds, a set of plates for every material and colour.
The packing is rectpack's: the boxes of the parts, not their shapes."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

import numpy as np
import rectpack

from agent3d.printing.threemf import GAP_MM

_PER_MM = 10
"""rectpack counts in whole numbers: tenths of a millimetre"""


def plates(items, bed):
    """[(material, colour, [(item with the count on this plate, its places)])]
    of items [{material, declared, count, vertices, …}]."""
    groups = {}
    for item in items:
        groups.setdefault((item["material"], item["declared"]), []).append(item)
    return [(material, colour, _placed(group, plate))
            for (material, colour), group in groups.items() for plate in _packed(group, bed)]


def _packed(items, bed):
    """[[(item number, x, y)]] per plate, a margin of GAP_MM kept; a part that
    only fits without the margin lies alone in the middle."""
    room = [math.floor((side - GAP_MM) * _PER_MM) for side in bed[:2]]
    packer, alone = rectpack.newPacker(rotation=False), []
    for number, item in enumerate(items):
        size = np.ptp(item["vertices"], axis=0)[:2]
        width, depth = (math.ceil((v + GAP_MM) * _PER_MM) for v in size)
        for _ in range(item["count"]):
            if width <= room[0] and depth <= room[1]:
                packer.add_rect(width, depth, number)
            else:
                alone.append([(number, *(max(0.0, (b - v) / 2) for b, v in zip(bed, size)))])
    packer.add_bin(*room, count=float("inf"))
    packer.pack()
    return [[(rect.rid, GAP_MM + rect.x / _PER_MM, GAP_MM + rect.y / _PER_MM) for rect in one]
            for one in packer] + alone


def _placed(items, plate):
    found = {}
    for number, x, y in plate:
        found.setdefault(number, []).append((float(x), float(y)))
    return [(dict(items[number], count=len(places)), places)
            for number, places in sorted(found.items())]
