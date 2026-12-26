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
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from model_assembly_checker import materials

PRINTED = "printed"
BOUGHT = "bought"
MACHINED = "machined"
VIRTUAL = "virtual"

RULE = "clearance-2"


def _largest(bounds):
    return max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])


def _form_mm(body, bounds):
    """The deviation of the shape of the contact feature, on one side."""
    if body.tol_mm is not None:
        return float(body.tol_mm), "project tolerance"
    if body.material is None:
        return None, "no material declared"
    if body.made == VIRTUAL:
        # A virtual body is a declared envelope, not a manufactured part:
        # only the uncertainty of the model applies to it.
        return 0.0, "a declared envelope, not a manufactured part"
    own = body.material_data
    entry = own if own is not None else materials.material(body.material)
    if entry is not None:
        if body.made == BOUGHT or body.made == MACHINED:
            return _machined_or_bought_mm(body, bounds, entry)
        table = entry.get("hole_comp_mm") or {}
        worst = max(table.values()) / 2 if table else 0.0
        surface = float(entry.get("surface_mm") or 0.0)
        if body.hole is True:
            extra = float(entry.get("bridged_extra_mm") or 0.0) if body.bridged else 0.0
            return worst + extra, _why("printed hole", own)
        if body.hole is False:
            return surface, _why("printed surface", own)
        return max(worst, surface), _why("printed, feature unknown", own)
    bought = materials.purchased(body.material)
    if bought is not None:
        return float(bought["tol_mm"]), f"bought part: {body.material}"
    return None, f"unknown material: {body.material}"


def _why(reason, own):
    """Where a number came from: the reference or the project itself."""
    if own is None:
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


def _machined_or_bought_mm(body, bounds, entry):
    if body.made == BOUGHT:
        default = materials.purchased(body.material)
        if default is not None:
            return float(default["tol_mm"]), f"bought part: {body.material}"
        return float(materials.DEFAULTS["bought_default_mm"]), "bought part, typical value"
    if body.it_grade is not None:
        return materials.it_tolerance_mm(_largest(bounds), body.it_grade), "ISO 286 grade"
    if body.iso2768 is not None:
        return materials.iso2768_tolerance_mm(_largest(bounds), body.iso2768), "ISO 2768 class"
    return float(entry.get("surface_mm") or 0.0), "surface of the material"


def _position_mm(body, bounds):
    """How far the body can shift against the other one, from its position."""
    if body.material is None:
        return 0.0, "no material declared"
    own = body.material_data
    entry = own if own is not None else materials.material(body.material)
    if entry is None:
        return 0.0, "not a printed material"
    if body.made == BOUGHT or body.made == MACHINED or body.made == VIRTUAL:
        return 0.0, "position is not a material property here"
    shrink = 0.0 if body.compensated else float(entry.get("shrink_xy") or 0.0)
    cte = entry.get("cte_per_k")
    delta_t = materials.delta_t_k(body.delta_t_k)
    if cte is None and delta_t:
        return None, f"unknown thermal expansion: {body.material}"
    thermal = float(cte or 0.0) * delta_t
    if not shrink and not thermal:
        return 0.0, "print compensated, no service temperature difference"
    # The largest dimension: the farthest feature of the body shrinks the most.
    length = _largest(bounds)
    return (shrink + thermal) * length, f"shrink {shrink:.4f} + thermal {thermal:.6f} over {length:.1f} mm"


def uncertainty(body, bounds):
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
    position, position_why = _position_mm(body, bounds)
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


def required(a, b):
    """The clearance a pair needs, or None if it cannot be said.

    Each side is (body, bounds).
    """
    left, right = uncertainty(*a), uncertainty(*b)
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
