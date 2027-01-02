"""What a model consists of: instances and their states.

An instance is one placed body with a stable ID. A scene holds every
instance of a model. A state says which instances are installed, which are
installed but not obstacles, and why the rest are absent.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import dataclass, field, replace

from .boxes import is_number, nearest_axis, unit

MADE = ("printed", "bought", "machined", "virtual")
"""the allowed values of Body.made"""
PROCESSES = ("filament",)
"""the allowed values of Body.process: what the numbers and rules for printed bodies know"""
KINDS = ("rigid", "stop", "support", "hinge")
"""the allowed values of Joint.kind"""
PATTERNS = ("grid", "gyroid", "cubic", "triangles", "rectilinear", "concentric")
"""the allowed values of PrintSettings.pattern: infill names that slicers share"""


@dataclass(frozen=True)
class PrintSettings:
    """How one printed body is filled: Body(print_settings=PrintSettings(...))."""
    walls: int = 2
    """lines round the outline"""
    top: int = 5
    """solid layers under a surface that faces up"""
    bottom: int = 4
    """solid layers over a surface that faces down"""
    infill: float = 0.15
    """the share of material in the rest, 0 to 1"""
    pattern: str = "gyroid"
    line_mm: float = 0.45
    """the width of one extruded line"""
    layer_mm: float = 0.2
    """the height of one layer"""
    supports: str | None = None
    """slicer supports under this body: "tree" or "normal"; None: none"""

    def __post_init__(self):
        for name in ("walls", "top", "bottom"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError(f"PrintSettings.{name}: expected a count from 0 to 100: {value!r}")
        for name, low, high in (("infill", 0, 1), ("line_mm", 0.1, 2), ("layer_mm", 0.05, 1)):
            value = getattr(self, name)
            if not is_number(value) or not low <= value <= high:
                raise ValueError(f"PrintSettings.{name}: expected {low} to {high}: {value!r}")
        if self.layer_mm >= self.line_mm:
            raise ValueError(f"PrintSettings: layer_mm {self.layer_mm} is not below "
                             f"line_mm {self.line_mm}")
        if not (self.walls or self.top or self.bottom or self.infill):
            raise ValueError("PrintSettings: nothing to print: no walls, solid layers or infill")
        if self.supports not in (None, "tree", "normal"):
            raise ValueError(f'PrintSettings.supports: expected "tree" or "normal": {self.supports!r}')
        if self.pattern not in PATTERNS:
            raise ValueError(f"PrintSettings.pattern: expected one of {', '.join(PATTERNS)}: "
                             f"{self.pattern!r}")


ACCEPTED = {"thin": -1, "lost_wall": -1, "narrow_gap": -1, "small_base": -1,
            "bridge": 1, "overhang": 1, "in_air": 1, "too_big": 1}
"""the findings of one body that its Body may accept -> the side of the worse measure: -1 below
what was accepted (mm; mm2 for small_base), 1 above it"""


@dataclass(frozen=True)
class Body:
    """What is known about how a body is made.

    The model says which material a body is of and what the project knows
    about it; the numbers that decide a clearance come from the reference.
    """
    material: str = None
    """a key of the reference: a printed material or a bought part"""
    made: str = None
    """printed, bought, machined or virtual"""
    process: str = "filament"
    """how a printed body is printed; the only one known so far"""
    tol_mm: float = None
    """the tolerance the project knows, when it knows one"""
    measured: bool = True
    """False when the size or the position was never measured"""
    unmeasured_mm: float = None
    """the project's own value for a body that was never measured"""
    source: str = field(default=None, repr=False, compare=False)
    """of a bought body: where its sizes come from, a link to the drawing or
    "calliper"; None, as for sizes from memory: `ready` lists it as without a source"""
    size_tol_mm: float = field(default=None, repr=False, compare=False)
    """the ± of any size of this body, for `stack` only: a datasheet's or your
    printer's; None: by the way of making"""
    drawn_margin_mm: float = 0.0
    """the margin the drawing already holds on every side of this body"""
    warpage_mm: float = 0.0
    """what the print of this body may bow"""
    sketch: bool = False
    """a body still to be designed: its solid is the planned envelope; the checks of the detail
    skip it and `ready` blocks until it is designed (guide/sketch.md)"""
    hole: bool = None
    """the contact feature: True a hole, False a surface, None unknown"""
    bridged: bool = False
    """the hole's axis lies in the plane of the print"""
    delta_t_k: float = None
    """the service temperature minus the temperature of the model"""
    compensated: bool = False
    """the print was compensated in the slicer"""
    it_grade: int = None
    """the ISO 286 grade, for a machined body"""
    iso2768: str = None
    """the ISO 2768 class, for a machined body"""
    thread: bool = False
    """the contact feature is a thread: the screw cuts its own thread"""
    material_data: dict = None
    """the project's own numbers for this body, in the shape of the reference"""
    mass_g: float = None
    """the mass of the body, when weighed or given by a datasheet"""
    accepted: dict = None
    """finding of this body alone (a key of ACCEPTED) -> (the worst measure accepted, why), written
    by the owner: {"thin": (0.55, "a hook, computed")}; the finding stays accepted while it is no
    worse than that, a worse one is shown again with the value named"""
    fill: float = None
    """without mass_g: the share of the solid that is material, 0 to 1"""
    print_settings: PrintSettings = field(default=None, repr=False, compare=False)
    """of a printed body, instead of fill: the mass is counted from them and
    `export 3mf` hands them to the slicer"""
    color: str = field(default=None, repr=False, compare=False)
    """"#rrggbb" in pictures and the viewer; no answer depends on it, so a
    change of it recalculates nothing"""
    print_color: str = field(default=None, repr=False, compare=False)
    """"#rrggbb" of the plastic where `color` is only for showing: plates, the
    3MF files and `parts` go by it"""
    base_mm: dict = None
    """{ID of the other body: (mm, why)}: the length over which shrinkage and
    thermal growth act on the gap of that pair, shorter than the whole body.
    The project's claim, not checked; `ready` repeats it in `declared_bases`"""
    print_down: object = field(default=None, repr=False, compare=False)
    """the side of a printed body that goes on the bed: "-Z", "+X"… or three
    numbers, in the axes of the scene; None: the tool proposes one"""
    electronics: bool = field(default=None, repr=False, compare=False)
    """is it one of the electronics that the page of `view` can show alone; None:
    told by wires, board material and power_w. No answer depends on it"""
    power_w: object = field(default=None, repr=False, compare=False)
    """the heat the body gives off, W: a number or (typical, peak); read by
    `heat` only, as max_c"""
    max_c: float = field(default=None, repr=False, compare=False)
    """the highest temperature the body may reach, °C"""
    sink: dict = field(default=None, repr=False, compare=False)
    """{ID of a neighbour or a wall, or "air": K/W or (lowest, highest)}: where
    its heat goes by touching; "air" replaces its own surface"""
    surface_cm2: float = field(default=None, repr=False, compare=False)
    """the wetted area of a finned heatsink, instead of that of its box"""
    components: tuple = field(default=None, repr=False, compare=False)
    """the names of the parts that one body stands for, as the small parts of a
    board's side: `heat` lists them where the body has no power_w"""
    undrawn: tuple = field(default=None, repr=False, compare=False)
    """the components on it that are not drawn and have no power of their own:
    `heat` lists them whatever power the body has"""

    @property
    def plastic(self):
        """The colour of the plastic, or None."""
        return (self.print_color or self.color or "").lower() or None

    def __post_init__(self):
        if self.electronics not in (None, True, False):
            raise ValueError(f"Body.electronics is not True or False: {self.electronics!r}")
        if not isinstance(self.base_mm, (dict, type(None))):
            raise ValueError(f"Body.base_mm is not {{ID: (mm, why)}}: {self.base_mm!r}")
        for other, base in (self.base_mm or {}).items():
            if not (isinstance(base, (tuple, list)) and len(base) == 2 and is_number(base[0])
                    and base[0] > 0 and isinstance(base[1], str) and base[1].strip()):
                raise ValueError(f"Body.base_mm[{other!r}] is not (mm above zero, why): {base!r}")
        if self.print_settings is None:
            return
        if not isinstance(self.print_settings, PrintSettings):
            raise ValueError(f"Body.print_settings is not a PrintSettings(...): {self.print_settings!r}")
        if self.fill is not None:
            raise ValueError("Body: give fill or print_settings, not both")
        if self.made not in (None, "printed"):
            raise ValueError(f"Body: print_settings on a body made {self.made!r}")


SKETCH = "{}: a sketch, not printed yet (guide/sketch.md)"
"""the refusal of a file of printing that names a sketch body"""


def sketches(scene):
    """The IDs of the bodies that are still sketches, in order: what the checks of the detail
    (printing, thin walls, drawings, 3MF, slicing) leave out."""
    return [part.id for part in scene.instances if part.body and part.body.sketch]


@dataclass(frozen=True)
class Printer:
    """The printer of a project: PRINTER = Printer(...) in model3d.py."""
    bed_mm: tuple = (220, 220, 250)
    """(x, y, z) of what it prints"""
    nozzle_mm: float = 0.4
    overhang_deg: float = 45.0
    """the steepest overhang it prints without support, from the vertical"""
    wall_mm: float = None
    """the thinnest wall asked for; None: two lines of the nozzle"""
    gap_mm: float = 0.3
    """the narrowest gap or hole that still comes out open"""
    profile: str = None
    """for `agent3d slice`: the slicer's name of this printer and nozzle, or a
    configuration exported by PrusaSlicer, an .ini file beside model3d.py"""
    filaments: dict = None
    """{material of a body: the slicer's name of the filament}"""
    process: str = None
    """the slicer's name of the process; None: the printer profile's own"""
    slicer: str = None
    """"bambu-studio" or "prusaslicer"; None: the installed one that has the profile"""


@dataclass(frozen=True)
class Cooling:
    """How the air of an enclosure is cooled besides its walls; all zero: closed."""
    low_cm2: float = 0.0
    """the open area of the openings low in the walls; side by side vents: {name: cm²}"""
    high_cm2: float = 0.0
    """the open area of the openings high in the walls; side by side vents: {name: cm²}"""
    height_mm: float = None
    """from the low openings up to the high ones; None: 0.8 of the height"""
    fan_m3_h: float = 0.0
    """a fan that blows through the enclosure, its free-air rating"""
    stir: bool = False
    """a fan that only moves the air inside"""
    slot_mm: tuple = None
    """(width, gap, length along the flow) of a slit of the air's way, in series
    with the openings; several slits in series: a tuple of such triples. A fourth
    item names the vents (keys of a dict low_cm2 or high_cm2) that have the slit
    only, each its own"""
    fan_pa: float = None
    """the fan's maximum static pressure: its flow then falls with resistance"""
    fan_w: float = 0.0
    """the heat of the fan's motor, given off inside"""
    fan_leak_cm2: float = None
    """a fan outside that blows at the openings: the open area through which its
    air escapes beside them; needs fan_pa"""
    sink_air: dict = field(default=None, repr=False, compare=False)
    """{body ID: K/W to the air} in this cooling, over the body's own sink["air"]"""
    in_jet: dict = field(default=None, repr=False, compare=False)
    """{body ID: cm² cross-section of the stream of the fan that blows through,
    where it passes the body}: the body is cooled by that stream"""


def conduction(*layers):
    """The K/W of a way for heat through layers in series, for Body.sink. A layer
    is (W/(m·K), mm along the heat, cm² across it); a conductivity may be
    (lowest, highest), and the answer is then (lowest, highest) too."""
    ends = [k if isinstance(k, tuple) else (k, k) for k, _, _ in layers]
    if not layers or not all(is_number(v) and v > 0 for k, (_, mm, cm2) in zip(ends, layers)
                             for v in (*k, mm, cm2)):
        raise ValueError("conduction: layers of (W/(m·K), mm, cm²), all above zero")
    best, worst = (sum(10 * mm / (end(k) * cm2) for k, (_, mm, cm2) in zip(ends, layers))
                   for end in (max, min))
    return best if best == worst else (best, worst)


@dataclass(frozen=True)
class Enclosure:
    """What `heat` needs to know about a housing: Scene(heat=Enclosure(...))."""
    bodies: tuple
    """the IDs of the walls; every other body inside them heats their air"""
    ambient_c: tuple = (20.0, 30.0)
    """(lowest, highest) temperature around the housing"""
    vents: Cooling = None
    """the openings and fans as built; None: closed"""
    options: dict = None
    """name -> Cooling to compare with; None: the tool's own"""
    covered: tuple | dict = ("-Z",)
    """the sides that give off no heat, such as the one on a table: a tuple of
    whole sides, or {side: the share of it covered, above 0 up to 1}"""
    max_air_c: float = None
    """the highest temperature the air inside may reach, °C"""
    outside: tuple = ()
    """the IDs of bodies that do not heat the air, whatever their place"""
    peak_min: float = None
    """how long a peak of the loads lasts; None: as if for good"""


@dataclass(frozen=True)
class Wire:
    """What a wire is beside its solid: made by cad.wire, read by wires.py."""
    ends: tuple
    """the IDs of the bodies the first and the last point go into, or None"""
    points: tuple
    """the path without repeats and points on a straight line"""
    size_mm: tuple
    """(diameter,), or (width, thickness) of a ribbon"""
    kind: str
    bend_mm: float
    """the smallest inside radius allowed"""
    bend_source: str
    radii_mm: tuple
    """the inside radius of every corner as drawn, 0: a sharp one"""
    length_mm: float
    """of the drawn path"""
    end_mm: float
    slack_mm: float
    bought_mm: float = None


@dataclass(frozen=True)
class Instance:
    id: str
    bounds: tuple
    # Without a CAD shape, the box is the solid itself, not just a bound.
    # With a shape, the bounds must contain that solid.
    shape: object = None
    body: Body = None
    """what is known about how this body is made"""
    geometry: str = None
    """the version of the solid (see cad.version); a box needs none"""
    wire: Wire = None
    """set by cad.wire"""


@dataclass(frozen=True)
class Joint:
    """How two bodies are held together, or against the ground."""
    a: str
    """the ID of the instance"""
    b: str = None
    """the ID of the second instance; None means the ground"""
    kind: str = "rigid"
    """rigid, stop, support or hinge; a support and a rigid joint hold alike; a
    hinge holds a body against the ground along the radius and the axis, and lets
    it turn about the axis"""
    at: tuple = None
    """((x, y, z), r): the faces of a and b within r mm of the point; a stop
    between two bodies needs none, its contact comes from their geometry"""
    gap_mm: float = None
    """a stop against the ground: the gap before it touches"""
    axis: tuple = None
    """a signed axis ("+Y") or a vector: the way a screw goes (a rigid joint then reports its force along
    and across it), the axis of a hinge, which needs it"""
    cases: tuple = None
    """the cases of loading the joint exists in; None: in every case"""


@dataclass(frozen=True)
class Load:
    """A force applied to a body in one case of loading."""
    case: str
    """the name of the case: "a step down of 22 cm\""""
    on: str = None
    """the ID of the instance; none for an inertial load, which acts on every body of the state"""
    at: tuple = None
    """((x, y, z), r): the spot of the contact, mm"""
    force_n: tuple = None
    """the vector of the force, N, in the coordinates of the scene"""
    state: str = None
    """the state of the scene in which it acts"""
    source: str = ""
    """where the force comes from: "run 12, t 0.413 s" or "by hand\""""
    moment_n_mm: tuple = None
    """the vector of the moment about the spot centre, N·mm; None when the load is a bare force"""
    window: dict = None
    """the faces that carry the load instead of the spot: {"axis", "centre" (a point of it), "r_mm" (the inner and the outer radius about the axis), "along_mm" (the range along the axis from the centre)}; None means the spot ball"""
    accel_g: tuple = None
    """an inertial load instead of on, at and force_n: the acceleration of the field in g, a0; the body force of every body is its density times a(x) = a0 + angular x (x - about), like gravity"""
    angular_rad_s2: tuple = None
    """the angular part of an inertial load, rad/s2, about the point `about`"""
    about: tuple = None
    """the point (x, y, z), mm, that the angular acceleration turns about; needed with it"""
    free: bool = False
    """a free body: with accel_g and no angular part, the tool finds the angular acceleration about the
    centre of mass at which the push of the supports carries no moment"""


@dataclass(frozen=True)
class Screw:
    """A screw, described once: fastening.py turns it into its body, its place in
    the states, the access of the screwdriver and the joints."""
    id: str
    thread_mm: float
    """the outer diameter of the thread"""
    length_mm: float
    """under the head"""
    head_mm: tuple
    """(diameter, height) of the head"""
    at: tuple
    """the centre of the seat under the head"""
    axis: str | tuple
    """the direction the screw goes in along: a signed axis or any vector"""
    through: dict
    """instance ID -> thickness of what it passes, from the head inwards"""
    into: str
    """the ID of the body that holds the thread"""
    tool_mm: tuple
    """(diameter, free length beyond the head) that the screwdriver needs"""
    state: str
    """the state in which it is driven"""
    shape: object = None
    """an own solid: axis Z, seat at z = 0, shank down"""
    body: Body = None
    """how it is made; None means a bought screw with a thread"""

    def __post_init__(self):
        way = self.axis.tolist() if hasattr(self.axis, "tolist") else self.axis  # numpy
        if isinstance(way, (list, tuple)) and len(way) == 3 and all(map(is_number, way)) \
                and any(way):
            near = nearest_axis(way)  # a vector along an axis is that axis
            along_it = math.dist(unit(way), unit(near)) < 1e-9
            object.__setattr__(self, "axis", near if along_it else tuple(map(float, way)))


@dataclass(frozen=True)
class Hinge:
    """Bodies that turn together about one axis. Read by `export mujoco` only:
    no check knows it. Everything no hinge names is one rigid body, free."""
    name: str
    """the name of the joint and of the body in the simulator"""
    bodies: tuple
    """the IDs of the instances that turn; those a state lacks are left out"""
    about: tuple
    """a point of the axis, as Step.about"""
    turn_axis: str | tuple
    """a signed axis or a vector, as Step.turn_axis"""
    range_deg: tuple = None
    """(lowest, highest) from where the bodies are drawn; None: turns freely"""
    on: str = None
    """the name of the hinge that carries this one; None: the free body"""


@dataclass(frozen=True)
class Chain:
    """A tolerance chain, for `stack`: the bodies of its loop in order."""
    name: str
    loop: tuple
    """the IDs of the bodies, each meeting the next; the gap is between the last
    and the first"""
    axis: str
    """a signed axis, "+Z": the gap is on that side of the first body"""
    at_least_mm: float = None
    """less than this and it jams or does not close"""
    at_most_mm: float = None
    """more than this and it rattles"""
    measured_mm: dict = field(default_factory=dict)
    """ID -> the measured length of its link"""
    state: str = None
    """the state whose bodies are in place; None: the only one, or --state"""


@dataclass(frozen=True)
class Sight:
    """A field of view or a beam, for `sight`: a cone or a pyramid from a point."""
    name: str
    at: tuple
    """the eye, (x, y, z)"""
    axis: str | tuple
    """a signed axis or a vector, as Step.turn_axis"""
    reach_mm: float
    """how far the field must be free, along every ray"""
    cone_deg: float = None
    """the full angle of a cone; give it or fov_deg"""
    fov_deg: tuple = None
    """(horizontal, vertical) full angles of a pyramid"""
    up: str | tuple = "+Z"
    """which way is up in the picture"""
    lens: str = "flat"
    """of fov_deg: "flat", or "fisheye" (equidistant)"""
    ignore: tuple = ()
    """the IDs of bodies that do not count: the sensor itself, its own window"""
    state: str = None
    """the state whose bodies are in place; None: the only one, or --state"""
    floor_mm: float = None
    """the height Z of the floor; None: no spot"""
    wheels: tuple = ()
    """the IDs of the bodies that must not reach a table edge first"""
    forward: str | tuple = None
    """the direction of travel, needed with wheels"""
    edge_deg: tuple = (0, 45, 60)
    """angles between the direction of travel and the normal of an edge"""


@dataclass(frozen=True)
class Soft:
    """Bodies that give way in a fall, for `drop`."""
    bodies: tuple
    """the IDs: each is squashed by itself; with axis they give way as one"""
    force: tuple = None
    """((mm, N), …): the force against how far it has given way"""
    axis: str | tuple = None
    """the way rigid bodies move when they give: a signed axis or a vector"""
    radial: str | tuple = None
    """rigid bodies on a ring spring that gives in any direction across this
    axis (a wheel on a sprung hub); instead of axis"""
    travel_mm: float = None
    """how far they give, then they are hard; None: the last mm of force,
    else squashed to nothing"""
    wall_mm: float = 0.0
    """of a squashed body: the thickness that does not squeeze away, such as
    the wall of a hollow TPU shell"""


@dataclass(frozen=True)
class Drop:
    """A fall onto a flat hard floor, for `drop`: Scene(drop=Drop(...))."""
    height_mm: float
    travel_mm: float
    """the soft travel asked for before anything hard"""
    soft: tuple = ()
    """the Softs; every other body is hard"""
    limit_g: float = None
    """the largest g allowed; None: only the travel is judged"""
    efficiency: float = None
    """without force: the peak g is taken as height / (efficiency × travel)"""
    state: str = None
    """the state whose bodies are in place; None: the only one, or --state"""
    tilt_deg: float = None
    """None: only falls without turning. A number: also landings from each
    stable rest position tilted 0 to this many degrees, simulated in time"""
    spin_rad_s: float = 0.0
    """of a landing: the turn about the horizontal axis that tips it further, at arrival"""


def series(*curves):
    """The force curve of springs one behind another, each ((mm, N), …) as in
    Soft(force=): at every force the travels add up, a plateau counts for all
    its length, and a spring at the end of its curve gives no more."""
    import numpy as np  # not at the top: a project's model3d.py imports this module and stays light

    def travel(curve, forces, side):
        mm, n = np.array(curve, float).T
        i = np.searchsorted(n, forces, side) - 1  # the last point below (or at) the force
        j = np.clip(i, 0, len(n) - 2)
        part = (forces - n[j]) / np.where(n[j + 1] > n[j], n[j + 1] - n[j], 1)
        return np.where(i < 0, 0, np.where(i >= len(n) - 1, mm[-1], mm[j] + part * (mm[j + 1] - mm[j])))

    curves = [c if c[0][0] == 0 else ((0, 0), *c) for c in curves]
    if any(np.diff(np.array(c, float)[:, 1]).min(initial=0) < 0 for c in curves):
        raise ValueError("series: the force of a curve does not fall")
    forces = np.unique(np.concatenate([np.array(c, float)[:, 1] for c in curves]))
    ends = [sum(travel(c, forces, side) for c in curves) for side in ("left", "right")]
    rows = np.c_[np.stack(ends, 1).ravel(), np.repeat(forces, 2)]
    keep = np.r_[True, np.abs(np.diff(rows, axis=0)).max(axis=1) > 1e-9]
    if (np.diff(rows[keep][:, 0]) <= 1e-9).any():
        raise ValueError("series: one spring is at the end of its curve (hard) before the next "
                         "starts to give, a step in the force that Soft cannot take: "
                         "give the curves a common range of force")
    return tuple((round(float(mm), 6), round(float(n), 6)) for mm, n in rows[keep])


PAIRS = ("glued", "slides", "snaps", "accepted", "held")
TOUCH = ("glued", "slides")
"""the kinds that touch by design: no clearance is asked, an overlap is still one"""


@dataclass(frozen=True)
class Pair:
    """What two bodies are to each other in the product: Scene(pairs=(...)).

    glued: `part` is glued or moulded into `to`; it moves only with it, and no
    clearance is asked of the two. slides: they touch by design (a rail, a
    ball in its cup); touching is no finding, a growing overlap is. snaps: one
    gives way (a catch, a soft part); the order of disassembly takes any move
    that parts them, also one that drives the one into the other. accepted: a
    gap below the clearance that is taken as it is, down to `gap_mm`. held:
    something the model does not draw keeps the two together (a magnet,
    friction, weight, a cable tie); it changes no judgement of a way or a gap.
    """
    part: str
    to: str
    kind: str
    why: str
    gap_mm: float = None
    """of an accepted pair: the gap that was accepted"""
    params: dict = field(default_factory=dict, hash=False)
    """what a plugin that judges pairs of this kind reads (`KIND`, `check_pair`): keys are strings, values
    numbers, strings or tuples of them, `state` the name (or names) of the states it is judged in; it says
    nothing to the checks of the tool (an edit of it is a change of the pair, as any)"""

    def __post_init__(self):
        scalar = lambda value: isinstance(value, str) or is_number(value)
        if not isinstance(self.params, dict) or not all(
                isinstance(key, str) and (scalar(value) or isinstance(value, tuple) and all(map(scalar, value)))
                for key, value in self.params.items()):
            raise ValueError(f"Pair params: a dict with string keys and numbers, strings or tuples of them "
                             f"as values: {self.part} / {self.to}: {self.params!r}")
        state = self.params.get("state", "")
        if not (isinstance(state, str) or isinstance(state, tuple) and all(isinstance(one, str) for one in state)):
            raise ValueError(f"Pair params: state is a state's name or a tuple of names: {self.part} / {self.to}: {state!r}")


@dataclass(frozen=True)
class Group:
    """A named set of bodies, for `GROUPS` of model3d.py (guide/sketch.md)."""
    members: tuple
    """body IDs, patterns as `--body` takes them, or names of other groups"""
    box: tuple = None
    """the envelope the owner approved, (x0, x1, y0, y1, z0, z1) in mm: the bodies stay inside"""
    bodies: tuple = ()
    """the IDs of its bodies at any depth, and the groups inside it: filled at load, not given"""
    nested: frozenset = frozenset()


@dataclass(frozen=True)
class Scene:
    model: str
    instances: tuple = ()
    joints: tuple = ()
    """the Joints of the scene"""
    loads: tuple = ()
    """the Loads of the scene"""
    limits: dict = field(default_factory=dict)
    """case of loading -> (the limit in MPa, the IDs of the bodies it is for), or
    {body ID: limit in MPa} when the bodies have limits of their own"""
    screws: tuple = ()
    """the Screws of the model"""
    hinges: tuple = ()
    """the Hinges of the model"""
    heat: Enclosure = None
    """the housing that `heat` answers about"""
    chains: tuple = ()
    """the Chains that `stack` answers about"""
    sights: tuple = ()
    """the Sights that `sight` answers about"""
    drop: Drop = None
    """the fall that `drop` answers about"""
    pairs: tuple = ()
    """the Pairs: what bodies are to each other"""
    groups: dict = field(default_factory=dict)
    """name -> Group; set by project.read from GROUPS of model3d.py, not by the model"""
    envelopes: tuple = ()
    """(text, kind, names) of the bodies that stick out of the box of a group, set with groups"""


def limited(entry):
    """The IDs a `Scene.limits` entry names: the keys of {body: limit}, or the
    second item of (limit, IDs), where none means every body."""
    return tuple(entry) if isinstance(entry, dict) else tuple(entry[1])


def limit_of(entry, body):
    """The limit in MPa that an entry of `Scene.limits` sets for a body, or None."""
    if isinstance(entry, dict):
        return None if body not in entry else float(entry[body])
    return None if entry[1] and body not in entry[1] else float(entry[0])


FOR_GOOD = float("inf")
"""State.peak_min: the peak lasts for good, whatever Enclosure.peak_min says"""


@dataclass(frozen=True)
class State:
    name: str
    installed: tuple = ()
    excluded: dict = field(default_factory=dict)
    """instance ID -> why an installed instance is not an obstacle"""
    mated: dict = field(default_factory=dict)
    """(instance ID, instance ID) -> why the two overlap when assembled: a plug
    in its socket, a press fit"""
    absent: dict = field(default_factory=dict)
    """instance ID -> why it is not installed in this state"""
    shapes: dict = field(default_factory=dict, repr=False)
    """instance ID -> the solid the body is in this state, in the coordinates of
    the scene, instead of the drawn one: a soft part squeezed, a part moved.
    Its Body stays. Not in the repr: a solid's has no lasting text."""
    power_w: dict = field(default_factory=dict, repr=False)
    """instance ID -> W or (typical, peak) in this state, over Body.power_w;
    read by `heat` only"""
    peak_min: float = None
    """minutes a peak lasts in this state, over Enclosure.peak_min; FOR_GOOD: no
    limit; None: the enclosure's; read by `heat` only"""
    max_c: dict = field(default_factory=dict, repr=False)
    """instance ID -> the highest temperature in this state, °C, over Body.max_c;
    read by `heat` only"""


def in_state(scene, state):
    """The scene as it is in a state: every body that state.shapes names has
    that solid. Whatever looks at a scene in a state asks here."""
    if not state.shapes:
        return scene
    from . import cad
    return replace(scene, instances=tuple(
        part if (shape := state.shapes.get(part.id)) is None or shape is part.shape
        else cad.reshaped(part, shape) for part in scene.instances))
