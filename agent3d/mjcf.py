"""The MuJoCo model of one state: model.xml (MJCF) and its meshes, SI units.

Only what the 3D model knows is written: which bodies are one rigid thing,
their mass, centre and inertia from the solids, their shapes and the hinges
the project declares. The include of the project adds the rest.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import xml.etree.ElementTree as xml
from itertools import combinations
from pathlib import Path

import numpy as np
import pyvista

from . import collision, rest, wires
from .printing import fill
from .answer import BAD_REQUEST, Refusal
from .boxes import along
from .checks import triangles
from .scene import in_state
from .visual import model as look

MARK = "agent3d export mujoco"
ROOT = "root"
"""the free body: everything no hinge names"""
NOTE = (f" {MARK}: written again by every export, include it from a file of your own. "
        "SI units, angles in degrees; coordinates are the model's. Friction, damping, "
        "stiffness, motors and sensors are not set: MuJoCo's defaults stand there. ")
_OVERLAP_MM3 = 1.0
MOST_TRIANGLES = 200000
"""MuJoCo reads no mesh with more"""


def write(scene, state, folder, cache=None, timeout=collision.TIMEOUT):
    """Write the folder; what the answer says about it."""
    scene = in_state(scene, state)
    parts = [p for p in scene.instances if p.id in state.installed
             and not (p.body and p.body.made == "virtual") and not p.wire]
    masses = {p.id: rest.mass_of(p) for p in parts}
    unknown = {key: why for key, why in masses.items() if isinstance(why, str)}
    if unknown:  # as rest answers: a guessed mass would look like a known one
        return dict(result="unknown", without_mass=unknown)
    groups = _groups(scene, parts, masses)
    folder = Path(folder)
    old = _old(folder)  # refused before the long part
    problems = []
    shapes = _shapes(scene, groups, collision.cutter(cache, timeout, problems))
    top, meshes, bodies = _tree(scene, state, groups, masses, shapes)
    _save(folder, top, meshes, old)
    total, centre, _ = inertia(parts, masses)
    return dict(result="written", folder=str(folder), file=str(folder / "model.xml"),
                mass_g=round(total, 2), com_mm=_round(centre), bodies=bodies,
                lowest_z_m=round(min(s["solid"].bounding_box()[2]
                                     for s in shapes.values()) / 1000, 6),
                problems=problems,
                shapes={key: s["told"] for key, s in shapes.items()},
                soft_as_rigid=sorted(p.id for p in parts if p.body.material == "tpu"),
                start_overlaps=_overlaps(scene, state, groups, shapes),
                excluded_contacts=_excluded(state, groups),
                assumed_steel=[p.id for p in parts if p.body is rest.fastening.BOUGHT],
                **fill.note(parts), **_left_out(wires.installed(scene, state)))


def _left_out(loose):
    """What the model has not: the wires and their mass, None when not known."""
    if not loose:
        return {}
    masses = [rest.mass_of(part) for part in loose]
    grams = None if any(isinstance(m, str) for m in masses) else round(sum(masses), 2)
    return dict(wires_left_out=sorted(part.id for part in loose), wires_left_out_g=grams)


def _shapes(scene, groups, cut):
    """{ID: the shapes of a body}. What fills space beside it: the bodies rigid
    with it, and of the carrier what stays filled while it turns."""
    hinges = {hinge.name: hinge for hinge in scene.hinges}
    seen = {p.id: triangles.mesh(look.solid(p))[0] for group in groups.values() for p in group}
    out = {}
    for name, group in groups.items():
        rigid = {p.id: seen[p.id] for p in group}
        carried = _carried(hinges.get(name), groups, seen)
        out.update({p.id: collision.shape(p, rigid, carried, cut) for p in group})
    return out


def _carried(hinge, groups, seen):
    if hinge is None:
        return {}
    axis = hinge.turn_axis
    axis = along(axis, 1.0) if isinstance(axis, str) else axis
    about = np.array(hinge.about, float)
    return {p.id: collision.turning(seen[p.id], about, axis) for p in groups[hinge.on or ROOT]}


def _groups(scene, parts, masses):
    """{name: its bodies}, the free body first; a screw goes with what holds it."""
    turns = {key: hinge.name for hinge in scene.hinges for key in hinge.bodies}
    for screw in scene.screws:
        turns.setdefault(screw.id, turns.get(screw.into, ROOT))
    groups = {name: [p for p in parts if turns.get(p.id, ROOT) == name]
              for name in (ROOT, *(h.name for h in scene.hinges))}
    groups = {name: group for name, group in groups.items() if group}
    for hinge in scene.hinges:
        if hinge.name in groups and hinge.on is not None and hinge.on not in groups:
            raise Refusal(BAD_REQUEST, f"hinge {hinge.name!r} is on {hinge.on!r}, "
                                       "which has no body in this state")
    weightless = [name for name, group in groups.items()
                  if not sum(masses[p.id] for p in group)]
    if ROOT not in groups or weightless:
        raise Refusal(BAD_REQUEST, "a body of the simulator has no mass: "
                                   f"{weightless or [ROOT]}; every hinge and the rest need one")
    return groups


def _old(folder):
    """The meshes of an earlier export in the folder; a refusal when what is
    there is not ours."""
    model, meshes = folder / "model.xml", folder / "meshes"
    if model.exists():
        if MARK not in model.read_text(errors="replace"):
            raise Refusal(BAD_REQUEST, f"{model} is not an export: name another --out")
        files = [folder / one.get("file") for one in xml.parse(model).iter("mesh")]
        return [file for file in files if file.parent == meshes]
    if meshes.exists() and (not meshes.is_dir() or any(meshes.iterdir())):
        raise Refusal(BAD_REQUEST, f"{meshes} is in use and no export wrote it: "
                                   "name another --out")
    return []


def _save(folder, top, meshes, old):
    """Write model.xml and the meshes in place of those of the earlier export."""
    files = {folder / "meshes" / f"{stem}.stl": mesh for stem, mesh in meshes.items()}
    taken = [str(file) for file in files if file.exists() and file not in old]
    if taken:
        raise Refusal(BAD_REQUEST, f"files that no export wrote are in the way: {taken}")
    (folder / "meshes").mkdir(parents=True, exist_ok=True)
    xml.indent(top)  # first: it lists what an interrupted run leaves
    xml.ElementTree(top).write(folder / "model.xml", encoding="utf-8", xml_declaration=True)
    for file in old:
        file.unlink(missing_ok=True)
    for file, mesh in files.items():
        _stl(file, mesh)


def _stl(file, solid):
    """Write the triangles of a Manifold in metres."""
    tolerance = collision.SIMPLIFY_MM
    while solid.num_tri() > MOST_TRIANGLES:
        solid, tolerance = solid.simplify(tolerance), 2 * tolerance
    mesh = solid.to_mesh64()
    pyvista.PolyData.from_regular_faces(
        np.asarray(mesh.vert_properties)[:, :3] / 1000,
        np.asarray(mesh.tri_verts).astype(int)).save(file)


def inertia(parts, masses):
    """(grams, centre mm, tensor about it in g·mm²) of the bodies as one."""
    total = sum(masses[p.id] for p in parts)
    centre = sum(masses[p.id] * rest.centroid_of(p) for p in parts) / total
    tensor = np.zeros((3, 3))
    for part in parts:
        solid, arm = look.solid(part), rest.centroid_of(part) - centre
        tensor += masses[part.id] * (np.array(solid.matrix_of_inertia) / solid.volume
                                     + (arm @ arm) * np.eye(3) - np.outer(arm, arm))
    return total, centre, tensor


def _tree(scene, state, groups, masses, shapes):
    """(the model, {name of a mesh: its triangles}, what the answer says of the
    simulator bodies); nothing is written."""
    top = xml.Element("mujoco", model=scene.model)
    top.append(xml.Comment(NOTE))
    xml.SubElement(top, "compiler", angle="degree")
    asset, world = xml.SubElement(top, "asset"), xml.SubElement(top, "worldbody")
    hinges = {hinge.name: hinge for hinge in scene.hinges}
    colours, meshes = look.colours(scene.instances), {}
    nodes, origins, told = {}, {}, {}
    pending = list(groups)
    while pending:  # a hinge after the one that carries it
        name = next(n for n in pending if n == ROOT or (hinges[n].on or ROOT) in nodes)
        pending.remove(name)
        hinge = hinges.get(name)
        parent = None if hinge is None else hinge.on or ROOT
        origins[name] = np.zeros(3) if hinge is None else np.array(hinge.about, float)
        nodes[name], grams = _body(nodes.get(parent, world), name, hinge, groups[name], masses,
                                   origins[name], origins.get(parent, 0))
        for part in groups[name]:
            _geoms(nodes[name], meshes, part, shapes[part.id], origins[name], colours[part.id])
        told[name] = dict(joint="free" if hinge is None else "hinge", on=parent,
                          mass_g=round(grams, 2), bodies=[p.id for p in groups[name]])
    for stem in meshes:
        xml.SubElement(asset, "mesh", name=stem, file=f"meshes/{stem}.stl")
    _excludes(top, state, groups)
    _once("geom", [geom.get("name") for geom in top.iter("geom") if geom.get("name")])
    return top, meshes, told


def _body(carrier, name, hinge, parts, masses, origin, carrier_origin):
    """(the element of one simulator body with its joint and inertia, grams)."""
    node = xml.SubElement(carrier, "body", name=name, pos=_metres(origin - carrier_origin))
    _joint(node, hinge)
    grams, centre, tensor = inertia(parts, masses)
    xml.SubElement(node, "inertial", mass=_text(grams / 1000), pos=_metres(centre - origin),
                   fullinertia=_text(*(tensor[[0, 1, 2, 0, 0, 1], [0, 1, 2, 1, 2, 2]] * 1e-9)))
    return node, grams


def _once(what, names):
    """Names that differ by case only would share a file."""
    seen = set()
    for name in names:
        if name.casefold() in seen:
            raise Refusal(BAD_REQUEST, f"two {what}s of the export would be named {name!r}: "
                                       "rename a body of the model")
        seen.add(name.casefold())


def _joint(node, hinge):
    if hinge is None:
        xml.SubElement(node, "freejoint", name=ROOT)
        return
    axis = hinge.turn_axis
    joint = xml.SubElement(node, "joint", name=hinge.name, type="hinge",
                           axis=_text(*(along(axis, 1.0) if isinstance(axis, str) else axis)))
    if hinge.range_deg is not None:
        joint.set("range", _text(*hinge.range_deg))


def _geoms(node, meshes, part, shape, origin, colour):
    """The mesh to look at (no contacts) and the shapes that touch."""
    stem = re.sub(r"[^\w.-]+", "_", part.id)
    rgba = _text(*(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)), 1)
    seen = dict(type="mesh", mesh=_mesh(meshes, stem, shape["seen"]),
                pos=_metres(-origin), rgba=rgba)
    xml.SubElement(node, "geom", seen, contype="0", conaffinity="0", group="2")
    for number, (kind, value) in enumerate(shape["touch"], start=1):
        name = f"{part.id}.{number}" if len(shape["touch"]) > 1 else part.id
        sizes = (dict(mesh=_mesh(meshes, f"{stem}.c{number}", value), pos=_metres(-origin))
                 if kind == "mesh" else _sizes(kind, value, origin))
        xml.SubElement(node, "geom", sizes, name=name, type=kind, rgba=rgba, group="3")


def _sizes(kind, value, origin):
    """The attributes of a box, a cylinder or a sphere."""
    if kind == "box":
        low, high = np.reshape(value, (3, 2)).T
        return dict(size=_metres((high - low) / 2), pos=_metres((low + high) / 2 - origin))
    if kind == "cylinder":
        start, end, radius = value
        return dict(size=_metres([radius]), fromto=_metres([*(start - origin), *(end - origin)]))
    centre, radius = value
    return dict(size=_metres([radius]), pos=_metres(centre - origin))


def _mesh(meshes, stem, solid):
    """Keep a mesh to be written; the name of the asset."""
    _once("mesh", [*meshes, stem])
    meshes[stem] = solid
    return stem


def _mated(state, groups):
    """Pairs of simulator bodies that the state declares to touch."""
    of = {p.id: name for name, group in groups.items() for p in group}
    pairs = {tuple(sorted((of[a], of[b]))) for a, b in state.mated if a in of and b in of}
    return sorted((a, b) for a, b in pairs if a != b)


def _excluded(state, groups):
    """What the exclusions switch off: MuJoCo excludes whole bodies, not a pair."""
    of = {p.id: name for name, group in groups.items() for p in group}
    return [dict(simulator_bodies=[first, second],
                 mated=sorted([a, b] for a, b in state.mated
                              if {of.get(a), of.get(b)} == {first, second}),
                 no_contact_at_all_between={name: [p.id for p in groups[name]]
                                            for name in (first, second)})
            for first, second in _mated(state, groups)]


def _excludes(top, state, groups):
    pairs = _mated(state, groups)
    if pairs:
        contact = xml.SubElement(top, "contact")
        for first, second in pairs:
            xml.SubElement(contact, "exclude", body1=first, body2=second)


def _overlaps(scene, state, groups, shapes):
    """Shapes that already overlap where MuJoCo will push them apart."""
    carried = {tuple(sorted((h.name, h.on or ROOT))) for h in scene.hinges}
    allowed = carried | set(_mated(state, groups))
    found = []
    for first, second in combinations(groups, 2):
        if tuple(sorted((first, second))) in allowed:
            continue
        for a in groups[first]:
            for b in groups[second]:
                volume = (shapes[a.id]["solid"] ^ shapes[b.id]["solid"]).volume()
                if volume > _OVERLAP_MM3:
                    found.append(dict(bodies=[a.id, b.id], overlap_mm3=round(volume, 1)))
    return found


def _text(*values):
    return " ".join(f"{float(v) + 0.0:.10g}" for v in values)


def _metres(values):
    return _text(*(np.asarray(values, float) / 1000))


def _round(vector):
    return [round(float(v), 3) + 0.0 for v in vector]
