"""Does a cantilever snap hold: the catch by geometry, the forces by the beam formulas.

  agent3d run snapfit [--all]   (every snap of SNAPS in the project's model3d.py, a table; `ready` runs it so; no SNAPS: nothing)
  agent3d run snapfit HOOK POCKET --pull X|Y|Z|-X..|a,b,c (write --pull=-Z for a minus; a vector is normalized, e.g. --pull=0.966,0,0.259 for a seat tilted 15 deg) --inward (the same forms) [--at dx,dy,dz] [--zone BOX] [--tip BOX] [--arm L,t,w] [--lead 25]
                      [--ret 40] [--sigma 35] [--mu 0.5] [--E 1900] [--eps 0.02] [--load N] [--tol 0.1]

HOOK, POCKET: two bodies of the model in the state asked (--state). --pull: the way HOOK moves to come off POCKET;
--inward: the way the hook's tip gives (flexes) to clear the catch. --at: a shift of POCKET to where it mates (a
coupon that stands beside its clip). --zone BOX: x0,y0,z0,x1,y1,z1 in world mm, HOOK and POCKET are cut to it (one clip
of two, the other would block the pull). --tip BOX (the same form): the part of HOOK inside the box (world mm) is the flexing
tip (the arm), the rest is rigid (a post, the root); without it the whole HOOK flexes. Geometry, from the meshes: play = how far HOOK goes along --pull before it
touches POCKET; e = the engagement, how far the tip must go along --inward for the pull to be free (a sweep of the whole
way; the pull path is stepped 0.05 mm near the first touch, 0.2 elsewhere, the bisection goes to 0.005); r = the free retreat, how far
the HOOK (cut to the zone) goes along --inward before it touches more of any WHOLE other body (the zone cuts only HOOK and POCKET), not
bending; no stop within 5 mm is printed as `not judged` (widen --zone), not a problem. Problems: r >= e (the hook steps back whole and comes off, it holds nothing), e < 2*tol (less than the
printer's accuracy, --tol mm). With --arm L,t,w (length, thickness, width of the beam, mm; constant section, the
taper is ignored): the strain at the root for the bend e against --eps, the stiffness k = E*w*t^3/(4*L^3), the
force P = k*(e - tol), insertion and holding force P*(tan a + mu)/(1 - mu*tan a) for the lead-in --lead and the return
face --ret (degrees), the holding force against --load N (problem when it is lower). With a square return (--ret 90) the hold is infinite and
the strength decides: the arm stress load/(t*w) against --sigma (default 35 MPa PETG, 25 if --E < 200, TPU) is a problem when over; the
stress with the tooth's lever is printed as a rough upper bound. The ledge of the pocket is not checked.

SNAPS = {name: {"hook": body, "pocket": body, "pull": "Z", "inward": "-X", ...}} in model3d.py: the keys are the options of
one snap without the dashes (`at`, `zone`, `tip`, `arm`, `lead`, `ret`, `load`, `mu`, `E`, `eps`, `sigma`), and `state` (the snap
is judged only in that state) or `skip` (the reason it is not judged).

It does not prove: creep, a warm or wet part, a soft pocket that gives (the pocket is rigid here), a taper of the
arm, an arm that bends as a curve rather than from its root, the friction --mu itself, a catch under 0.2 mm (the
sweep step), the play of the whole assembly: only the pair asked."""
import argparse
import contextlib
import io
import math

from manifold3d import Manifold

from agent3d.project import open_project

AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}
VOL = 1e-3          # mm3 of overlap that counts as touching


def _axis(text):
    """X, -Z, ... or a vector 0.966,0,0.259 (normalized)."""
    if "," in text:
        v = [float(c) for c in text.split(",")]
        n = math.sqrt(sum(c * c for c in v))
        return tuple(c / n for c in v)
    sign = -1 if text.startswith("-") else 1
    return tuple(sign * c for c in AXES[text.lstrip("+-").upper()])


def _shift(mesh, axis, d):
    return mesh.translate(tuple(c * d for c in axis))


def _box(text):
    v = [float(c) for c in text.split(",")]
    return Manifold.cube([v[3] - v[0], v[4] - v[1], v[5] - v[2]]).translate(v[:3])


def _hit(a, b):
    return (a ^ b).volume() > VOL


def _first(test, hi, step):
    """Smallest s in [0, hi] with test(s) true (test is false then true): a scan, then a bisection to 0.005; None if never."""
    lo, s = 0.0, 0.0
    while not test(s):
        lo, s = s, s + step
        if s > hi:
            return None
    for _ in range(6):
        mid = (lo + s) / 2
        lo, s = (lo, mid) if test(mid) else (mid, s)
    return s


def _force(p, angle, mu):
    t = math.tan(math.radians(angle))
    return p * (t + mu) / (1 - mu * t) if 1 - mu * t > 0 else math.inf


def _one(model, args, row):
    ap = argparse.ArgumentParser("snapfit", add_help=False)
    ap.add_argument("hook")
    ap.add_argument("pocket")
    ap.add_argument("--pull", required=True)
    ap.add_argument("--inward", required=True)
    ap.add_argument("--at", default="0,0,0")
    ap.add_argument("--zone")
    ap.add_argument("--tip")
    ap.add_argument("--arm")
    ap.add_argument("--lead", type=float, default=25.0)
    ap.add_argument("--ret", type=float, default=40.0)
    ap.add_argument("--mu", type=float, default=0.5)
    ap.add_argument("--E", type=float, default=1900.0)
    ap.add_argument("--eps", type=float, default=0.02)
    ap.add_argument("--load", type=float)
    ap.add_argument("--tol", type=float, default=0.1)
    ap.add_argument("--sigma", type=float)
    got = ap.parse_args(args)
    pull, inward = _axis(got.pull), _axis(got.inward)
    hook = model.bodies[got.hook].mesh
    shift = tuple(float(v) for v in got.at.split(","))
    pocket = model.bodies[got.pocket].mesh.translate(shift)
    if got.zone:
        hook, pocket = hook ^ _box(got.zone), pocket ^ _box(got.zone)
    lo, hi = hook.bounding_box(), pocket.bounding_box()
    way = sum(abs(c) * max(hi[i + 3], lo[i + 3]) - abs(c) * min(hi[i], lo[i]) for i, c in enumerate(pull))
    problems = []

    play = _first(lambda s: _hit(_shift(hook, pull, s), pocket), way, 0.1)
    print(f"play along pull: " + ("the hook never touches the pocket" if play is None else f"{play:.2f} mm"))
    if play is None:
        return ["the hook does not touch the pocket along --pull: no catch (or --at / --pull wrong)"]

    if got.tip is None:
        def flexed(d):
            return _shift(hook, inward, d)
    else:
        box = _box(got.tip)
        tip, rest = hook ^ box, hook - box

        def flexed(d):
            return _shift(tip, inward, d) + rest

    if play > got.tol + 0.01:
        problems.append(f"the catch is loose: play {play:.2f} mm is over the print accuracy {got.tol} mm (the tooth does not sit on the seat)")

    lo_s, hi_s = max(play - 0.2, 0.0), min(way, play + 3.0)     # the pull path: the catch is near the first touch, fine steps there
    path = [lo_s + i * 0.05 for i in range(int((hi_s - lo_s) / 0.05) + 1)] + [i * 0.2 for i in range(int(way / 0.2) + 1)]

    def free(d):
        moved = flexed(d)
        return not any(_hit(_shift(moved, pull, s), pocket) for s in path)
    e = _first(free, 5.0, 0.2)
    row["e"] = e
    print("engagement e: " + ("none up to 5 mm (the pull stays blocked)" if e is None else f"{e:.2f} mm"))
    # r: the hook (cut to the zone) against WHOLE bodies, the pocket too: only HOOK/POCKET are cut, a stop outside the zone still stops
    others = [b.mesh.translate(shift) if n == got.pocket else b.mesh for n, b in model.bodies.items() if n != got.hook]
    rest = [(o, (hook ^ o).volume()) for o in others]       # pressed parts overlap at rest: a stop is only MORE overlap than that
    r = _first(lambda d: any((_shift(hook, inward, d) ^ o).volume() > v + VOL for o, v in rest), 5.0, 0.05)
    row["r"] = r
    print("free retreat r: " + ("no stop up to 5 mm: not judged (widen --zone?)" if r is None else f"{r:.2f} mm"))
    if e is None:
        return problems + ["the pull stays blocked for any bend up to 5 mm: no way off (check --inward)"]
    if r is not None and r >= e:
        problems.append(f"the hook steps back whole (r {r:.2f} >= e {e:.2f}) and comes off: it holds nothing")
    row["note"] = "not judged: r has no stop (widen --zone)" if r is None else ""
    if e < 2 * got.tol:
        problems.append(f"engagement {e:.2f} mm is less than twice the print accuracy {got.tol} mm")
    if got.arm:
        length, t, w = (float(v) for v in got.arm.split(","))
        k = got.E * w * t ** 3 / (4 * length ** 3)
        eps = 1.5 * t * e / length ** 2
        held = k * max(e - got.tol, 0.0)
        row.update(eps=eps, hold=_force(held, got.ret, got.mu))
        push, pull_f = _force(held, got.lead, got.mu), _force(held, got.ret, got.mu)
        print(f"arm L {length} t {t} w {w}: k {k:.1f} N/mm, strain {eps * 100:.2f} % at bend {e:.2f} (limit {got.eps * 100:.1f} %)")
        print(f"force at bend {max(e - got.tol, 0):.2f}: P {held:.1f} N, push in {push:.1f} N, hold {pull_f:.1f} N"
              + (f", load {got.load:g} N: margin x{pull_f / got.load:.1f}" if got.load else ""))
        if eps > got.eps:
            problems.append(f"root strain {eps * 100:.2f} % is over {got.eps * 100:.1f} %")
        row["margin"] = pull_f / got.load if got.load else None
        if got.load and pull_f < got.load:
            problems.append(f"hold {pull_f:.1f} N is under the load {got.load:g} N")
        if got.ret >= 90 and got.load:
            # a square return holds by strength, not friction: the arm carries the load along the pull (tension/shear of t*w),
            # a rough upper estimate adds the tooth's lever (t+e)/2 on the arm
            sigma = got.sigma or (25.0 if got.E < 200 else 35.0)
            axial = got.load / (t * w)
            lever = axial * (1 + 3 * (t + e) / t)
            row["stress"], row["smargin"] = axial, sigma / axial
            print(f"square return: arm stress {axial:.1f} MPa of {sigma:g} (margin x{sigma / axial:.1f}); with the tooth's lever {lever:.1f} MPa (rough)")
            if axial > sigma:
                problems.append(f"arm stress {axial:.1f} MPa under the load {got.load:g} N is over the strength {sigma:g} MPa")
    return problems


def check(model, *args):
    if args not in ((), ("--all",)):       # no arguments: `ready` runs every plugin this way -> the table
        return _one(model, args, {})
    try:
        snaps = open_project(model.cache.parent).SNAPS   # the registry, next to MODELS in the project
    except AttributeError:                 # a project without it: nothing to judge
        return []
    problems, rows = [], []
    for name, d in snaps.items():
        if d.get("state", model.state.name) != model.state.name or "skip" in d:
            rows.append(f"{name:14} " + (f"skipped: {d['skip']}" if "skip" in d else f"skipped: state {d['state']}"))
            continue
        if not {d["hook"], d["pocket"]} <= set(model.bodies):    # a snap of another model of the project
            continue
        args = [d["hook"], d["pocket"], "--pull=" + d["pull"], "--inward=" + d["inward"]]
        for key in ("at", "zone", "tip", "arm", "lead", "ret", "load", "mu", "E", "eps", "sigma"):
            if key in d:
                args.append(f"--{key}={d[key]}")
        row = {}
        with contextlib.redirect_stdout(io.StringIO()):
            bad = _one(model, args, row)
        f = lambda k, u, n=2: "-" if row.get(k) is None else f"{row[k] * u:.{n}f}"
        rows.append(f"{name:14} e {f('e', 1)}  r {f('r', 1)}  strain {f('eps', 100, 1)} %  hold {f('hold', 1, 1)} N  "
                    f"margin x{f('margin', 1, 1)}  stress {f('stress', 1, 1)} MPa x{f('smargin', 1, 1)}  " + ("not judged: no stop for r  " if row.get("note") else "") + ("OK" if not bad else "PROBLEM: " + bad[0][:70]))
        problems += [f"{name}: {b}" for b in bad]
    print("\n".join(rows))
    return problems
