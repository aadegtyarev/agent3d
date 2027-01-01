"""A KiCad board as bodies of a scene: guide/kicad.md.

    main = kicad.read_board("main", "board.kicad_pcb", models=["3d"])

Read only, KiCad 6 and newer; KiCad itself is not needed. The board lies with
the lowest corner of its outline's box at x = 0, y = 0 and its underside at
z = 0, seen from above as in KiCad; `at` moves it into the housing.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import sys
from dataclasses import dataclass, field, fields, replace
from fnmatch import fnmatchcase
from hashlib import sha256
from itertools import combinations
from pathlib import Path

import build123d as bd

from agent3d import cad
from agent3d.build import _stem
from agent3d.cachedir import cache_of
from agent3d.part_key import installed_hash
from agent3d.scene import Body, Pair

from . import file as pcb
from .models import Finder, cached, shape_of

LARGE = (3.0, 8.0)
"""a component this high above its side, or this long, is a body of its own"""
THROUGH = 0.1
"""mm a model reaches past the other face before it counts as leads"""
SIDES = ("board", "top", "bottom")
PARTLY = "one of its models is not drawn: "


@dataclass(frozen=True)
class Board:
    """What read_board gives. The developer puts `instances` into the scene,
    `ids` into the states, `pairs` into Scene and `mated` into State."""
    instances: tuple
    """the board (ID: its name), the large components (name.REF), the small ones (name.top, name.bottom)"""
    pairs: tuple
    """every component is soldered to the board: glued"""
    mated: dict
    """bodies of this board that may overlap, as the file places them"""
    size: tuple
    """(x, y, thickness) of the outline's box, before `at`"""
    holes: tuple
    """((x, y, z) on the underside, diameter) of the drilled holes, placed"""
    merged: dict
    """ID of a merged body -> the references in it"""
    missing: dict
    """reference -> why nothing is drawn for it, or for one of its models"""
    misplaced: dict
    """reference -> mm between its model and its footprint"""
    not_fitted: tuple
    """the references marked "do not populate" """
    damaged: dict = field(default_factory=dict)
    """reference -> the model files that the checks cannot use: taken as their box"""
    skipped: tuple = ()
    """the footprints with no pad to solder and no model: logos, mounting holes"""
    large: tuple = LARGE
    """(height, side) from which a component is a body of its own"""

    @property
    def ids(self):
        return tuple(part.id for part in self.instances)


# --- components -------------------------------------------------------------

def _placed(model):
    """(offset, scale, rotation) of a (model ...) of a footprint."""
    return tuple(tuple(pcb.values(pcb.every(model, key)[0], "xyz") if pcb.every(model, key)
                       else default)
                 for key, default in (("offset", (0, 0, 0)), ("scale", (1, 1, 1)),
                                      ("rotate", (0, 0, 0))))


def _on_board(shape, footprint, model, thickness, stand_in):
    """The model where the footprint holds it, as KiCad's STEP export does;
    stand_in: a STEP read for a VRML, whose scale is then not applied."""
    offset, scale, rotation = _placed(model)
    if scale != (1, 1, 1) and not stand_in:
        shape = bd.scale(shape, by=scale)
    x, y, *angle = pcb.values(footprint, "at")
    bottom = pcb.is_bottom(footprint)
    place = bd.Pos(x, -y, 0) * bd.Rot(0, 0, (angle or [0])[0]) \
        * (bd.Rot(180, 0, 0) if bottom else bd.Location()) \
        * bd.Pos(offset[0], offset[1], offset[2] + (0 if bottom else thickness)) \
        * bd.Rot(0, 0, -rotation[2]) * bd.Rot(0, -rotation[1], 0) * bd.Rot(-rotation[0], 0, 0)
    return shape.moved(place)


def courtyard(footprint):
    """(x0, x1, y0, y1) of the courtyard, or of the pads where none is drawn."""
    to = pcb.frame(*pcb.values(footprint, "at"))
    side = "B" if pcb.is_bottom(footprint) else "F"
    edges = pcb.drawn(footprint, "fp_", f"{side}.CrtYd", to)
    if edges:
        return cad.bounds(bd.Compound(edges))[:4]
    ends = []
    for pad in pcb.every(footprint, "pad"):
        x, y, *_ = pcb.values(pad, "at")
        half = max(pcb.values(pad, "size")) / 2
        px, py, _ = to(x, y)
        ends += [(px - half, py - half), (px + half, py + half)]
    if not ends:
        return None
    xs, ys = zip(*ends)
    return min(xs), max(xs), min(ys), max(ys)


def _given(reference, heights):
    return next((h for pattern, h in heights.items() if fnmatchcase(reference, pattern)), None)


def component(footprint, height, thickness, finder, cache):
    """(its shape on the board or None, why it or a part of it is not there, the
    damaged model files taken as their box); height: instead of a model."""
    if height is not None:
        yard = courtyard(footprint)
        if not height or not yard:
            return None, None if not height else "no courtyard and no pads to stand on", ()
        z = (-height, 0) if pcb.is_bottom(footprint) else (thickness, thickness + height)
        return cad.box(*yard, *z), None, ()
    shapes, lost, damaged = [], [], []
    for model in pcb.every(footprint, "model"):
        if "hide" in model or pcb.values(model, "hide") == ["yes"]:
            continue
        written = str(model[1])
        path = finder.find(written)
        shape, boxed = shape_of(path, cache) if path else (None, False)
        if boxed:
            damaged.append(path.name)
        if shape is None:
            lost.append(f"model not readable: {path.name}" if path else finder.why(written))
            continue
        stand_in = written.lower().endswith(".wrl") and path.suffix.lower() != ".wrl"
        shapes.append(_on_board(shape, footprint, model, thickness, stand_in))
    if not shapes:
        return None, "; ".join(lost) or "the footprint has no 3D model", ()
    shape = shapes[0] if len(shapes) == 1 else bd.Compound(
        [solid for one in shapes for solid in one.solids()])
    return shape, PARTLY + "; ".join(lost) if lost else None, tuple(damaged)


def _away(shape, yard):
    """mm from the courtyard to the centre of the model, seen from above."""
    x0, x1, y0, y1 = cad.bounds(shape)[:4]
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    return math.hypot(max(yard[0] - x, 0, x - yard[1]), max(yard[2] - y, 0, y - yard[3]))


def extent(shape, bottom, thickness):
    """(height above its side, the longer side seen from above)."""
    x0, x1, y0, y1, z0, z1 = cad.bounds(shape)
    return -z0 if bottom else z1 - thickness, max(x1 - x0, y1 - y0)


def _sunk(shape, bottom, thickness):
    """Does it reach from its face into the board's thickness or beyond?"""
    z0, z1 = cad.bounds(shape)[4:]
    return z1 > THROUGH if bottom else z0 < thickness - THROUGH


def _fitted(shape, bottom, own, large, slab, thickness):
    """(the solid to draw, whether it is a body of its own): what the board's
    material takes is cut away; a small part that stays on its side is its box.
    A small part that hangs beside the board or in a hole of it keeps its solid
    and is a body of its own: a box from the face would lose what hangs."""
    x0, x1, y0, y1, z0, z1 = cad.bounds(shape)
    height, side = extent(shape, bottom, thickness)
    past = z1 - thickness if bottom else -z0
    own = own or height >= large[0] or side >= large[1]
    low, high = (z0, min(z1, 0.0)) if bottom else (max(z0, thickness), z1)
    boxed = not own and past <= THROUGH and high - low > 1e-3
    box = cad.box(x0, x1, y0, y1, low, high) if boxed else None
    if boxed and not _sunk(shape, bottom, thickness):
        return box, False
    if z0 < thickness - 1e-3 and z1 > 1e-3:
        solids = (shape - slab).solids()
        shape = bd.Compound(solids) if solids else None
    if boxed:
        if shape is None or not _sunk(shape, bottom, thickness):
            return box, False
        own = True
    return shape, own


# --- the board --------------------------------------------------------------

def _overlapping(instances):
    """{(ID, ID): why} of the board's bodies whose boxes meet."""
    return {(a.id, b.id): "on one board, as the KiCad file places them"
            for a, b in combinations(instances, 2)
            if all(a.bounds[i] < b.bounds[i + 1] and b.bounds[i] < a.bounds[i + 1] for i in (0, 2, 4))}


def _weighed(parts, mass_g):
    """The weighed board's mass, shared among its bodies by their volume."""
    volumes = [cad.volume(part.shape) for part in parts]
    return [replace(part, body=replace(part.body, mass_g=mass_g * volume / sum(volumes)))
            for part, volume in zip(parts, volumes)]


def _refuse(footprints, own, heights, bodies, name):
    """A reference that the board does not have is a mistake, not nothing."""
    for pattern in (*own, *heights, *(k for k in bodies if k not in SIDES)):
        if not any(fnmatchcase(reference, pattern) for reference in footprints):
            raise ValueError(f"{name}: the board has no component {pattern!r}")
    unknown = {key for changed in bodies.values() for key in changed} - {f.name for f in fields(Body)}
    if unknown:
        raise ValueError(f"{name}: bodies= names what a Body does not have: {sorted(unknown)}")


def _idle(name, argument, patterns, footprints, gone):
    """An entry that would change nothing is refused; gone: {reference: why}."""
    for pattern in patterns:
        matched = [reference for reference in footprints if fnmatchcase(reference, pattern)]
        if all(reference in gone for reference in matched):
            raise ValueError(f"{name}: {argument}= names {pattern!r}, which has no body: "
                             f"{gone[matched[0]]}")


def _changed(reference, bodies):
    """The fields of Body that bodies= gives this component."""
    return {key: value for pattern, changed in bodies.items()
            if pattern not in SIDES and fnmatchcase(reference, pattern)
            for key, value in changed.items()}


def _made(name, source, tree, finder, cache, at, own, large, heights, bodies, mass_g, min_hole):
    footprints = pcb.named(pcb.every(tree, "footprint"))
    _refuse(footprints, own, heights, bodies, name)
    thickness = pcb.thickness(tree)
    slab, drills = pcb.slab(tree, min_hole, source)
    corner = cad.bounds(slab)
    place = (at or bd.Location()) * bd.Pos(-corner[0], -corner[2], 0)
    base = Body(material="bought_generic", made="bought", measured=False, source=source)

    def solid(id, shape, body):
        return cad.solid(id, shape.moved(place), body)

    sides, merged, missing, partly, misplaced, own_parts = {}, {}, {}, {}, {}, []
    unfitted, skipped, zero, damaged = [], [], [], {}
    for reference, footprint in footprints.items():
        height = _given(reference, heights)
        if height is None and not pcb.is_component(footprint):
            skipped.append(reference)
            continue
        if pcb.not_fitted(footprint):
            unfitted.append(reference)
            continue
        shape, why, files = component(footprint, height, thickness, finder, cache)
        if files:
            damaged[reference] = files
        if shape is None:
            if why:
                missing[reference] = why
            else:
                zero.append(reference)
            continue
        if why:
            partly[reference] = why
        yard = courtyard(footprint)
        if yard and (away := _away(shape, yard)) > 1:
            misplaced[reference] = round(away, 1)
        bottom = pcb.is_bottom(footprint)
        changed = _changed(reference, bodies)
        chosen = any(fnmatchcase(reference, p)
                     for p in (*own, *(key for key in bodies if key not in SIDES)))
        shape, alone = _fitted(shape, bottom, chosen, large, slab, thickness)
        if shape is None:
            missing[reference] = "its model lies wholly inside the board"
        elif alone:
            own_parts.append(solid(f"{name}.{reference}", shape, replace(base, **changed)))
        else:
            side = "bottom" if bottom else "top"
            sides.setdefault(side, []).extend(shape.solids())
            merged.setdefault(f"{name}.{side}", []).append(reference)
    dnp = dict.fromkeys(unfitted, "it is not populated")
    gone = {**missing, **dnp, **dict.fromkeys(zero, "its height is 0"),
            **dict.fromkeys(skipped, "it has no pads to solder and no 3D model")}
    _idle(name, "heights", heights, footprints, dnp)
    # A lost model does not refuse own=: it is named in `missing`, and a broken
    # download must not stop the board. bodies= would lose its power, so it does.
    _idle(name, "own", own, footprints,
          {reference: why for reference, why in gone.items() if reference not in missing})
    _idle(name, "bodies", [key for key in bodies if key not in SIDES], footprints, gone)
    for side in set(bodies) & {"top", "bottom"} - set(sides):
        raise ValueError(f"{name}: bodies= names {side!r}, and no small components are merged "
                         "on that side")
    # What is not drawn is still on the board: `heat` names it with the board.
    board = replace(base, material="pcb_fr4", color="#2e7d4f", undrawn=tuple(missing) or None)
    parts = [solid(name, slab, replace(board, **bodies.get("board", {}))), *own_parts]
    parts += [solid(f"{name}.{side}", bd.Compound(solids), replace(
        base, **{"components": tuple(merged[f"{name}.{side}"]), **bodies.get(side, {})}))
        for side, solids in sorted(sides.items())]
    if mass_g:
        parts = _weighed(parts, mass_g)
    holes = tuple((tuple((place * bd.Pos(*centre)).position), min(width, length))
                  for centre, width, length, _ in drills)
    return Board(
        instances=tuple(parts),
        pairs=tuple(Pair(part.id, name, "glued", "soldered on the board") for part in parts[1:]),
        mated=_overlapping(parts), size=(corner[1] - corner[0], corner[3] - corner[2], thickness),
        holes=holes, merged={id: tuple(refs) for id, refs in merged.items()},
        missing={**missing, **partly}, misplaced=misplaced, not_fitted=tuple(unfitted),
        damaged=damaged, skipped=tuple(skipped), large=tuple(large))


def _files(footprints, finder):
    """(path as written, file, hash) of every model the board would read: the
    part of the cache key that the board file does not tell."""
    found = []
    for written in sorted({str(model[1]) for footprint in footprints
                           for model in pcb.every(footprint, "model")}):
        path = finder.find(written)
        found.append((written, str(path), sha256(path.read_bytes()).hexdigest() if path
                      else finder.why(written)))
    return found


def read_tree(path, name, cache):
    """(the tree of a .kicad_pcb, the hash of the file)."""
    text = path.read_bytes()
    digest = sha256(text).hexdigest()
    tree = cached(cache / f"kicadtree_{_stem(name)}.{digest[:20]}{installed_hash()[:8]}.pkl",
                  lambda: pcb.parse(text.decode("utf-8"), path.name))
    return tree, digest


def _say(name, found):
    height, side = found.large
    count = sum(map(len, found.merged.values()))
    print(f"[kicad] {name}: {len(found.instances) - 1 - len(found.merged)} components are bodies of "
          f"their own (higher than {height:g} mm or longer than {side:g} mm, or asked for), "
          f"{count} are merged by side", file=sys.stderr)
    for reference, why in found.missing.items():
        said = (f"is PARTLY in the model: {why}" if why.startswith(PARTLY) else
                f'is NOT in the model: {why}; or give heights={{"{reference}": mm}}')
        print(f"[kicad] {name}: {reference} {said}", file=sys.stderr)
    for reference, files in found.damaged.items():
        print(f"[kicad] {name}: the model of {reference} is damaged, taken as its box: "
              f"{', '.join(files)}", file=sys.stderr)
    if found.skipped:
        print(f"[kicad] {name}: no pads to solder and no model, not drawn: "
              f"{', '.join(found.skipped)}", file=sys.stderr)
    for reference, away in found.misplaced.items():
        print(f"[kicad] {name}: the model of {reference} lies {away:g} mm outside its footprint",
              file=sys.stderr)
    if found.not_fitted:
        print(f"[kicad] {name}: not populated: {', '.join(found.not_fitted)}", file=sys.stderr)


def folders(models, base):
    return [base / folder for folder in ([models] if isinstance(models, (str, Path)) else models)]


def read_board(name, board, *, models=(), library=False, at=None, own=(), large=LARGE,
               heights=None, bodies=None, mass_g=None, min_hole_mm=2.0):
    """The Board of a .kicad_pcb file.

    name: the ID of the board body and the start of its components' IDs.
    board, models: the file and the folders with 3D models, searched by file
    name; relative to the file that calls. library: models of KiCad's own
    library that are nowhere here are downloaded into kicad-library/. at: a
    build123d Location, where the board goes. own: references ("J*") that are
    bodies of their own, whatever their size; large: (height, side) in mm from
    which any component is one. heights: {reference: mm} above the board, over
    its courtyard, instead of a model; 0: nothing there. bodies: {reference,
    "board", "top" or "bottom": fields of Body}, as power_w and max_c; a
    component named here, by reference or pattern, is a body of its own. An
    entry that could never change anything is refused (guide/kicad.md). mass_g: the weighed board with
    its parts, shared by volume. min_hole_mm: a plated hole this wide is drilled
    into the board, unplated ones always.
    """
    caller = Path(sys._getframe(1).f_code.co_filename).resolve().parent
    path, cache = caller / board, cache_of(caller)
    finder = Finder(path.parent, folders(models, caller), caller, library)
    tree, digest = read_tree(path, name, cache)
    heights, bodies = dict(heights or {}), dict(bodies or {})
    args = ((tuple(at.position), tuple(at.orientation)) if at else None, tuple(own),
            tuple(large), heights, bodies, mass_g, min_hole_mm, library)
    key = sha256(repr((name, path.name, digest, _files(pcb.every(tree, "footprint"), finder),
                       args, installed_hash())).encode()).hexdigest()[:20]
    found = cached(cache / f"kicad_{_stem(name)}.{key}.pkl", lambda: _made(
        name, path.name, tree, finder, cache, at, tuple(own), large, heights, bodies, mass_g,
        min_hole_mm))
    _say(name, found)
    return found
