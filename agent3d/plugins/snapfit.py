"""Does a cantilever snap hold: the catch by geometry, the forces by the beam formulas.

  agent3d run snapfit                                        every snap of the project, in each state where both bodies stand
  agent3d run snapfit HOOK POCKET [--key=value ...] [--state S]   one snap; --key=value replaces that param for this run

A snap is `Pair(hook, pocket, "snaps", why, params={"inward": "-X", "tip": "0,0,8,9,9,30", "arm": (15, 1.5, 10), "load": 2})`
(HOOK is pair.part, POCKET pair.to). `ready` judges every such pair, `quick` those an edit touched; an answer is kept until
the two bodies, a body within 5 mm, the params or this file change. The params, the options of one snap:
  state     a state (or a tuple of them) where the snap is judged, as for any plugin of pairs; left out: each state where both bodies stand
  inward    the way the hook's tip gives (flexes) to clear the catch: X|Y|Z|-X.. or a vector (required)
  pull      the way HOOK moves to come off POCKET, the same forms (a vector is normalized: 0.966,0,0.259 for a seat tilted
            15 deg); left out: the way the tool knows it leaves (its declared way, else the order of taking apart of the last `ready`)
  at        a shift dx,dy,dz of POCKET to where it mates (a coupon that stands beside its clip)
  zone      a box x0,y0,z0,x1,y1,z1 in world mm: HOOK and POCKET are cut to it (one clip of two, the other would block the pull)
  tip       the same form: the part of HOOK inside the box is the flexing tip (the arm), the rest is rigid (a post, the root);
            left out, the whole HOOK flexes
  arm       L,t,w (length, thickness, width of the beam, mm; constant section, the taper is ignored)
  lead, ret the angles of the lead-in and of the return face, degrees (25, 40); load the holding load, N; mu 0.5; E 1900 MPa;
  eps       the strain allowed at the root (0.02); sigma the strength for a square return (35 MPa PETG, 25 if E < 200, TPU); tol 0.1 mm
A `snaps` pair with none of these params is not judged (it may only let the order of taking apart drive one body into the other). A vector or a box is a string "1,2,3" or a tuple.

Geometry, from the meshes: play = how far HOOK goes along the pull before it touches POCKET; e = the engagement, how far the
tip must go along `inward` for the swept space of the pull to miss the pocket (bisection to 0.005 mm); r = the free retreat, how far the HOOK (cut to the zone) goes along `inward`
before it touches more of any WHOLE other body (the zone cuts only HOOK and POCKET), not bending; no stop within 5 mm is `unknown: the free retreat has no stop within 5 mm: widen the zone`
(the hook may step back whole, nothing shows it). Problems: r >= e (the hook steps back whole and comes off, it holds nothing),
e < 2*tol (less than the printer's accuracy). With `arm`: the strain at the root for the bend e against eps, the stiffness
k = E*w*t^3/(4*L^3), the force P = k*(e - tol), insertion and holding force P*(tan a + mu)/(1 - mu*tan a) for the lead-in and the
return face, the holding force against `load` (problem when it is lower). With a square return (ret 90) the hold is infinite and
the strength decides: the arm stress load/(t*w) against sigma is a problem when over; the stress with the tooth's lever is
printed as a rough upper bound. The ledge of the pocket is not checked.

It does not prove: creep, a warm or wet part, a soft pocket that gives (the pocket is rigid here), a taper of the
arm, an arm that bends as a curve rather than from its root, the friction mu itself, a catch under 0.2 mm (the
sweep step), the play of the whole assembly: only the pair asked."""
import math

from manifold3d import Manifold

from agent3d.checks import triangles

KIND = "snaps"
REACH_MM = 5


AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}
VOL = 1e-3          # mm3 of overlap that counts as touching


def _numbers(value):
    """A vector or a box as a tuple of floats: "1,2,3" or (1, 2, 3)."""
    return tuple(float(c) for c in (value.split(",") if isinstance(value, str) else value))


def _axis(text):
    """X, -Z, ... or a vector 0.966,0,0.259, as a string or a tuple (normalized)."""
    if isinstance(text, tuple) or "," in text:
        v = _numbers(text)
        n = math.sqrt(sum(c * c for c in v))
        return tuple(c / n for c in v)
    sign = -1 if text.startswith("-") else 1
    return tuple(sign * c for c in AXES[text.lstrip("+-").upper()])


def _shift(mesh, axis, d):
    return mesh.translate(tuple(c * d for c in axis))


def _box(value):
    v = _numbers(value)
    return Manifold.cube([v[3] - v[0], v[4] - v[1], v[5] - v[2]]).translate(v[:3])


def _hit(a, b):
    return (a ^ b).volume() > VOL


def _swept(mesh, axis, d):
    """The space a mesh passes through moving d along the axis."""
    return mesh if d == 0 else triangles.joined(triangles.swept_pieces(mesh, tuple(c * d for c in axis)))


def _first(test, hi, step=None):
    """Smallest s in [0, hi] with test(s) true, to 0.005. Without step test is false, then true (it looks at the space
    swept up to s): a bisection; None if it is false at hi. With step it may be true in a window only, and is asked at each
    step first."""
    lo = 0.0
    for s in [hi] if step is None else [i * step for i in range(int(hi / step) + 1)]:
        if test(s):
            break
        lo = s
    else:
        return None
    if step is None and test(0.0):
        return 0.0
    while s - lo > 0.005:
        mid = (lo + s) / 2
        lo, s = (lo, mid) if test(mid) else (mid, s)
    return s


def _force(p, angle, mu):
    t = math.tan(math.radians(angle))
    return p * (t + mu) / (1 - mu * t) if 1 - mu * t > 0 else math.inf


KEYS = ("pull", "inward", "tip", "zone", "arm", "at", "lead", "ret", "mu", "E", "eps", "sigma", "load", "tol")
DEFAULTS = dict(at=(0, 0, 0), lead=25.0, ret=40.0, mu=0.5, E=1900.0, eps=0.02, tol=0.1)


def check_pair(model, pair, known):
    if not set(pair.params) & set(KEYS):  # a `snaps` pair for the order of taking apart, or for another plugin
        return []
    if unknown := sorted(set(pair.params) - set(KEYS) - {"state"}):
        return [f"unknown params {', '.join(unknown)}; a snap has {', '.join(KEYS)}"]
    pull, inward, tip, zone, arm, at, lead, ret, mu, E, eps, sigma, load, tol = (
        pair.params.get(key, DEFAULTS.get(key)) for key in KEYS)
    if inward is None:
        return ["the params have no `inward`: the way the tip gives to clear the catch"]
    if pull is None and known["out"] is None:
        return ["no way off known: give `pull` in the params, declare a way or run `ready` so that its order of taking apart says it"]
    pull = _axis(pull) if pull is not None else tuple(known["out"])
    inward = _axis(inward)
    hook = model.bodies[pair.part].mesh
    shift = _numbers(at)
    pocket = model.bodies[pair.to].mesh.translate(shift)
    if zone:
        hook, pocket = hook ^ _box(zone), pocket ^ _box(zone)
        if hook.is_empty() or pocket.is_empty():
            return [f"the zone cuts nothing of {pair.part if hook.is_empty() else pair.to}: it must hold the snap"]
    lo, hi = hook.bounding_box(), pocket.bounding_box()
    way = sum(abs(c) * max(hi[i + 3], lo[i + 3]) - abs(c) * min(hi[i], lo[i]) for i, c in enumerate(pull))
    problems = []

    play = _first(lambda s: _hit(_swept(hook, pull, s), pocket), way)
    print("play along pull: " + ("the hook never touches the pocket" if play is None else f"{play:.2f} mm"))
    if play is None:
        return ["the hook does not touch the pocket along the pull: no catch (or `at` / `pull` wrong)"]

    flex, rigid = (hook, None) if tip is None else (hook ^ _box(tip), hook - _box(tip))

    def flexed(d):
        return _shift(flex, inward, d)

    if play > tol + 0.01:
        problems.append(f"the catch is loose: play {play:.2f} mm is over the print accuracy {tol} mm (the tooth does not sit on the seat)")

    blocked = rigid is not None and _hit(_swept(rigid, pull, way), pocket)   # the root and the post do not give
    e = None if blocked else _first(lambda d: not _hit(_swept(flexed(d), pull, way), pocket), 5.0, 0.2)   # free in a window: too much bend meets the pocket
    print("engagement e: " + ("none up to 5 mm (the pull stays blocked)" if e is None else f"{e:.2f} mm"))
    # r: the hook (cut to the zone) against WHOLE bodies, the pocket too: only HOOK/POCKET are cut, a stop outside the zone still stops
    others = [b.mesh.translate(shift) if n == pair.to else b.mesh for n, b in model.bodies.items() if n in (pair.to, *known["near"])]
    rest = [(o, (hook ^ o).volume()) for o in others]       # pressed parts overlap at rest: a stop is only MORE overlap than that
    more = lambda mesh: any((mesh ^ o).volume() > v + VOL for o, v in rest)
    r = _first(lambda d: more(_swept(hook, inward, d)), 5.0)
    if r is not None and not more(_shift(hook, inward, r)):   # it slid along a pressed face: look at the poses, as the hook moves
        r = _first(lambda d: more(_shift(hook, inward, d)), 5.0, 0.05)
    print("free retreat r: " + ("no stop up to 5 mm: not judged (widen the zone?)" if r is None else f"{r:.2f} mm"))
    if r is None:
        problems.append("unknown: the free retreat has no stop within 5 mm: widen the zone")
    if e is None:
        return problems + ["the pull stays blocked for any bend up to 5 mm: no way off (check `inward`)"]
    if r is not None and r >= e:
        problems.append(f"the hook steps back whole (r {r:.2f} >= e {e:.2f}) and comes off: it holds nothing")
    if e < 2 * tol:
        problems.append(f"engagement {e:.2f} mm is less than twice the print accuracy {tol} mm")
    if arm:
        length, t, w = _numbers(arm)
        k = E * w * t ** 3 / (4 * length ** 3)
        strain = 1.5 * t * e / length ** 2
        held = k * max(e - tol, 0.0)
        push, pull_f = _force(held, lead, mu), _force(held, ret, mu)
        print(f"arm L {length} t {t} w {w}: k {k:.1f} N/mm, strain {strain * 100:.2f} % at bend {e:.2f} (limit {eps * 100:.1f} %)")
        print(f"force at bend {max(e - tol, 0):.2f}: P {held:.1f} N, push in {push:.1f} N, hold {pull_f:.1f} N"
              + (f", load {load:g} N: margin x{pull_f / load:.1f}" if load else ""))
        if strain > eps:
            problems.append(f"root strain {strain * 100:.2f} % is over {eps * 100:.1f} %")
        if load and pull_f < load:
            problems.append(f"hold {pull_f:.1f} N is under the load {load:g} N")
        if ret >= 90 and load:
            # a square return holds by strength, not friction: the arm carries the load along the pull (tension/shear of t*w),
            # a rough upper estimate adds the tooth's lever (t+e)/2 on the arm
            strength = sigma or (25.0 if E < 200 else 35.0)
            axial = load / (t * w)
            lever = axial * (1 + 3 * (t + e) / t)
            print(f"square return: arm stress {axial:.1f} MPa of {strength:g} (margin x{strength / axial:.1f}); with the tooth's lever {lever:.1f} MPa (rough)")
            if axial > strength:
                problems.append(f"arm stress {axial:.1f} MPa under the load {load:g} N is over the strength {strength:g} MPa")
    return problems
