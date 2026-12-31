"""The clearance rule: is the gap in the model enough for the real parts?

The model is not the part. A printed body shrinks, its holes come out
smaller, its surface is rough; a bought body has the tolerance of its
datasheet; a body whose size was never measured may be wrong altogether.
Every body therefore carries an uncertainty, and a pair is only free when
the gap in the model is at least the sum of the two uncertainties.

    u(body) = max(0, form + k * L + warpage + model - margin already drawn)
    required = u(A) + u(B)
    at risk  gap < required, or no gap at all
    free     gap >= required

The sum is the worst case: it says the pair cannot be excluded, not that it
will touch. Every term is reported, so a reader can see what decided it.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d import materials

BOUGHT = "bought"
MACHINED = "machined"
VIRTUAL = "virtual"

RULE = "clearance-2"


def _largest(bounds):
    return max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])


def _form_mm(body, bounds):
    """The deviation of the shape of the contact feature on one side, and
    why; None mm when it cannot be said."""
    if body.tol_mm is not None:
        return float(body.tol_mm), "project tolerance"
    if body.material is None:
        return None, "no material declared"
    by_made = {VIRTUAL: _virtual_mm, BOUGHT: _bought_mm, MACHINED: _machined_mm}
    return by_made.get(body.made, _printed_mm)(body, bounds)


def _virtual_mm(body, bounds):
    # A declared envelope: only the uncertainty of the model applies to it.
    return 0.0, "a declared envelope, not a manufactured part"


def _bought_mm(body, bounds):
    if body.material in materials.PURCHASED or materials.entry(body) is None:
        return _listed_mm(body)
    return float(materials.DEFAULTS["bought_default_mm"]), "bought part, typical value"


def _machined_mm(body, bounds):
    if body.it_grade is not None:
        return materials.it_tolerance_mm(_largest(bounds), body.it_grade), "ISO 286 grade"
    if body.iso2768 is not None:
        return materials.iso2768_tolerance_mm(_largest(bounds), body.iso2768), "ISO 2768 class"
    entry = materials.entry(body)
    if entry is None:
        return None, f"unknown material: {body.material}"
    if _lacks(entry, "surface_mm"):
        return None, _lacks(entry, "surface_mm")
    return float(entry["surface_mm"]), "surface of the material"


def _printed_mm(body, bounds):
    """Also for a body that does not say how it is made."""
    entry = materials.entry(body)
    if entry is None:
        return _listed_mm(body)
    needed = [key for key, used in (("surface_mm", body.hole is not True),
                                    ("hole_comp_mm", body.hole is not False),
                                    ("bridged_extra_mm", body.hole and body.bridged)) if used]
    if _lacks(entry, *needed):
        return None, _lacks(entry, *needed)
    if body.hole is False:
        return float(entry["surface_mm"]), _why("printed surface", body)
    worst = max(entry["hole_comp_mm"].values()) / 2
    if body.hole:
        extra = float(entry["bridged_extra_mm"]) if body.bridged else 0.0
        return worst + extra, _why("printed hole", body)
    return max(worst, float(entry["surface_mm"])), _why("printed, feature unknown", body)


def _lacks(entry, *keys):
    """What the numbers of a material do not say, or None: a missing number is
    not a zero."""
    missing = [key for key in keys if entry.get(key) is None]
    return f"the material data has no {', '.join(missing)}" if missing else None


def _listed_mm(body):
    listed = materials.PURCHASED.get(body.material)
    if listed is None:
        return None, f"unknown material: {body.material}"
    return float(listed["tol_mm"]), f"bought part: {body.material}"


def _why(reason, body):
    """Where a number came from: the reference or the project itself."""
    if body.material_data is None:
        return reason
    return f"{reason}, the project's own values"


def is_threaded(left, right):
    """True when the pair is a threaded connection.

    A screw in a hole is interference by design: the printed hole comes out
    smaller and the screw cuts its own thread. The margin of the pair does
    not apply to such a pair — the geometry still does, because the head of
    the screw may really hit something.
    """
    if left is None or right is None:
        return False
    return bool((left.thread and right.hole) or (right.thread and left.hole))


def _position_mm(body, bounds, base=None):
    """How far the body can shift against the other one, from its position."""
    if body.material is None:
        return 0.0, "no material declared"
    entry = materials.entry(body)
    if entry is None or body.made in (BOUGHT, MACHINED, VIRTUAL):
        return 0.0, "not a printed material"
    if not body.compensated and _lacks(entry, "shrink_xy"):
        return None, _lacks(entry, "shrink_xy")
    shrink = 0.0 if body.compensated else float(entry["shrink_xy"])
    cte = entry.get("cte_per_k")
    delta_t = materials.delta_t_k(body.delta_t_k)
    if cte is None and delta_t:
        return None, f"unknown thermal expansion: {body.material}"
    thermal = float(cte or 0.0) * delta_t
    if not shrink and not thermal:
        return 0.0, "print compensated, no service temperature difference"
    # The largest dimension: the farthest feature of the body shrinks the most.
    length = _largest(bounds)
    over = f"{length:.1f} mm"
    if base and base[0] < length:
        over = f"{base[0]:.1f} mm, the declared base of the pair: {base[1]} (the body: {over})"
        length = float(base[0])
    return (shrink + thermal) * length, f"shrink {shrink:.4f} + thermal {thermal:.6f} over {over}"


def uncertainty(body, bounds, base=None):
    """The uncertainty of one body, and where it comes from.

    Returns None when the model says nothing about the body at all: the
    geometry then speaks alone. A body that is declared but whose material
    or tolerance is not known gives a total of None and the reason why, so
    that the pair is left undecided instead of being called free.
    """
    if body is None:
        return None
    for name in ("tol_mm", "warpage_mm", "unmeasured_mm", "drawn_margin_mm"):
        if getattr(body, name) is not None:
            materials.nonnegative(getattr(body, name), name)
    form, form_why = _form_mm(body, bounds)
    if form is None:
        return dict(total_mm=None, why=form_why)
    position, position_why = _position_mm(body, bounds, base)
    if position is None:
        return dict(total_mm=None, why=position_why)
    warpage = float(body.warpage_mm or 0.0)
    model = 0.0 if body.measured else materials.unmeasured_mm(body.unmeasured_mm)
    drawn = float(body.drawn_margin_mm)
    return dict(
        total_mm=max(0.0, form + position + warpage + model - drawn),
        form_mm=form, form_why=form_why,
        position_mm=position, position_why=position_why,
        warpage_mm=warpage,
        model_mm=model,
        drawn_margin_mm=drawn,
        model_why="measured" if body.measured else "size or position never measured",
    )


def declared_base(one, one_body, other, other_body):
    """(mm, why) that either body declares for the pair (Body.base_mm), the
    longer if both do; None without one."""
    said = [body.base_mm[key] for body, key in ((one_body, other), (other_body, one))
            if body and body.base_mm and key in body.base_mm]
    return max(said, key=lambda base: base[0], default=None)


def declared_bases(*scenes):
    """Every declared base of these scenes, once, for the answer: a pair that it
    makes free leaves no other trace."""
    found = {(part.id, other, *base): None for scene in scenes for part in scene.instances
             if part.body and part.body.base_mm for other, base in part.body.base_mm.items()}
    return [dict(bodies=[one, other], base_mm=mm, why=why) for one, other, mm, why in found]


SIDES = ("moving", "obstacle")


def need_without_guess(sides, *measured):
    """The clearance of a pair if these sides had no allowance for a guess."""
    return sum(max(0.0, u["form_mm"] + u["position_mm"] + u["warpage_mm"] - u["drawn_margin_mm"])
               if side in measured else u["total_mm"] for side, u in sides.items())


def guessed(rows):
    """The bodies of these gaps whose size is still a guess."""
    return sorted({row[side] for row in rows for side in SIDES
                   if row["clearance"][side]["model_mm"] > 0})


def measured_need(row):
    """The mm a short gap asks once its guessed bodies are measured; None if none is a guess."""
    if row.get("clearance") and guessed([row]):
        return need_without_guess({side: row["clearance"][side] for side in SIDES}, *SIDES)


def waits_for_a_size(row):
    """Is a gap above contact short only for the guess of a body never measured, clear once it
    is? A seat (`after_mm`) is sampled at travels of the guessed need: not told by a size."""
    need = measured_need(row)
    return need is not None and row["gap_mm"] > 0 and "after_mm" not in row and row["gap_mm"] >= need


def required(a, b, base=None):
    """The clearance a pair needs, or None if it cannot be said.

    Each side is (body, bounds); base is what declared_base gave.
    """
    left, right = uncertainty(*a, base), uncertainty(*b, base)
    if left is None or right is None:
        return None, left, right
    if left.get("total_mm") is None or right.get("total_mm") is None:
        return None, left, right
    return left["total_mm"] + right["total_mm"], left, right


def undecided(left, right):
    """Why a pair cannot be judged, or None when it can.

    A pair is undecided when a body is declared but the reference does not
    know its material or its tolerance: such a pair is never called free.
    """
    for side in (left, right):
        if side is not None and side.get("total_mm") is None:
            return side["why"]
    return None
