# strength: do the parts hold the load

[Guide](../project-guide.md) · [model3d.py](model3d.md)

A linear elastic calculation of the largest tensile stress against a limit.

One body fixed and loaded on regions of its faces, with no declarations in `model3d.py`: `agent3d run fem` (`agent3d run fem --help`).

```sh
uv run agent3d strength --report strength.json          # all "case and part" pairs
uv run agent3d strength --since strength.json           # after an edit: only what changed
uv run agent3d strength --case steady --body beam       # one pair
```

## A snap fit

Whether a cantilever snap (a hook and a pocket that catches it) holds: declare it as a pair, `Pair("hook", "rim", "snaps", "lid clip", params={"inward": "-X", "tip": "0,0,8,9,9,30", "arm": (15, 1.5, 10), "load": 2})` ([params](declare.md#params-for-plugins)); the plugin `snapfit` judges it in `ready`, in `quick` after an edit of its bodies, and by `agent3d run snapfit` (all snaps) or `agent3d run snapfit hook rim --load=5` (one, with a param replaced for this run; `--help` says all the params). It measures the engagement, the free retreat (a hook that steps back whole holds nothing) and the play, and, given the arm, the strain, the insertion and holding force. The way the hook comes off is `pull` in the params, left out: the way the tool knows it leaves (its declared way, else the order of taking apart of the last `ready`).

## Declaring loads

`joints`, `loads` and `limits` of `Scene`. A whole `model3d.py` that runs as it is:

```python
"""A cantilever beam: uv run agent3d strength"""
from agent3d import Body, Instance, Joint, Load, Scene, State

PETG = Body(material="petg", made="printed", hole=False)


def load():
    scene = Scene(
        "beam", (Instance("beam", (0, 100, 0, 10, 0, 10), body=PETG),),
        # Held at the left end: the faces within 8 mm of the point.
        joints=(Joint(a="beam", kind="support", at=((0, 5, 5), 8)),),
        # 5 N down on the right end.
        loads=(Load(case="push", on="beam", at=((100, 5, 5), 8), force_n=(0, 0, -5),
                    state="loaded", source="by hand"),),
        # case -> (limit in MPa, the bodies it is for)
        limits={"push": (12.0, ("beam",))})
    return scene, {"loaded": State("loaded", installed=("beam",))}, {}
```

| Field of `Load` | Meaning |
|---|---|
| `case` | the name of the case, the same as its key in `limits` |
| `on` | the ID of the body |
| `at` | `((x, y, z), r)`: the spot of the contact, mm |
| `force_n` | the force, N, in the scene's coordinates |
| `state` | a declared state; may be left out |
| `source` | where the force comes from; goes into the answer |
| `moment_n_mm` | the moment about the centre of the spot, N·mm; left out for a bare force |
| `window` | faces that carry the load instead of the spot: a band `{"axis": (x, y, z), "centre": a point of the axis, "r_mm": (inner, outer), "along_mm": (from, to)}` |

- `limits` is `{case: (limit in MPa, (body IDs))}`, or `{case: {body ID: limit in MPa, ...}}` when the bodies of a case have limits of their own (a frame along the layers 35, a shell across them 25). A body with a load of its own that no limit of its case names (or any body of a case with no limit at all) is `unknown`, and `reason` says what to write; a body only computed with a loaded group is in `not_judged`.
- A case is computed with the bodies **installed in the state of its loads** (`Load.state`) and the joints between them; bodies the state lacks are not meshed. A body of the state that is neither fixed nor loaded and touches one body through one `stop` (a stop bears in compression only, nothing presses it) is named in `reason` of `unknown`: leave it out of the state or load it.
- A load can be scaled afterwards (calculate at 100 N, multiply the stress by 23) only while the contacts stay the same: stops without gaps, the same patches. With a gap that closes at some force, or a contact that lifts off, the stress is not proportional to the force: calculate at the true force.
- `Joint.kind` is `rigid`, `stop`, `support` or `hinge`. `Joint(..., cases=("nose", "flat"))` exists only in those cases (each must have a load or a limit); without `cases` a joint is in every case. So one ground per case: a support for "nose" and another for "flat".
- **Several loads of one body in one case add up** (each on its own spot or window). With several the answer lists them in `loads` (`at`, `force_n`, and `source`, `moment_n_mm`, `window` when given).
- Every support must take faces.
- `nominal_mpa` is the largest stress not closer than `nominal_margin_mm` to a clamp, a load, a contact and re-entrant corners. The peak `max_principal_mpa` takes what is closer too, and grows with a finer mesh.

## Joined bodies

```python
Joint(a="lid", b="base", at=((20.0, 10.0, 10.0), 4.0))     # screw, glue: rigid
Joint(a="shelf", b="base", kind="stop")                    # rests, leans: compression only
Joint(a="base", kind="support", at=((0.0, 10.0, 5.0), 12.0))  # the ground
```

- **All joined bodies are computed together** if at least one of them is joined to the ground and at least one has a load. Each needs a material. Without ground a body is computed alone and its neighbours are fixed (field `alone`).
- **A stop needs no point and no gap:** where the bodies meet face to face and what is between them comes from the geometry, over all faces of both bodies; one record per pair of bodies. A gap above 5 mm does not close. Faces that meet at more than 60° do not count as contact.
- **A stop on the ground** (`b` not given): `at` names the face, `gap_mm` is the gap to the ground.
- **A rigid joint** moves a patch on each body as one hard pad: the stress under it and right next to it is not computed, **so draw a wide glued area as one body**. A patch takes all faces within the radius, side faces too; a face that two joints reach (two sides of a thin layer) goes to the nearer one. Two joints on one area, and a joint on the patch of a support, are `unknown`.
- **In the answer** (`joints`): `with`, `kind`, `force_n`, `moment_n_mm` about the point `at`: what the joint does to this body. For a stop `at` is the centre of pressure, with `bears`, `direction` (the outward normal the body leans along) and `gap`. **`free`**: bodies that can slide although the load is balanced: check that this is intended.
- **A rigid joint with a point carries a force, and the answer says it** (`joints` of each of its two bodies, with opposite signs): `force_n`, and `along_n` (signed, along `Joint.axis`) with `across_n` (the shear), or `magnitude_n` when no axis is given. A [`Screw`](declare.md#screws) hands its axis to its joints; for a joint you write, `axis` (a signed axis `"+Z"` or a vector, not zero) is the direction the screw goes in. `along_n` is the way the joint pushes this body: a head that holds a lid shows it on the lid, the pull on the thread on the body that has it. The forces of the joints of one body add up to its loads (statics).
- **Read `along_n` as the force of the spot, not the tension of the screw.** The spot is one rigid pad, and it also carries a moment (`moment_n_mm`, listed beside the force), so a lever on two screws shows less tension than the lever rule (a test: −29.7 and +39.7 N against −42 and +52, the pads take 123 of 420 N·mm), and `across_n` is a shear that the pad locks in (30 N for a 10 N load). The smaller the radius of the spot, the less moment it carries and the nearer the lever rule (radius 1.2 mm in the same test: −40.2 and +50.2 N, shear 13 N). Take the radius of a screw's seat, not of a wide glued area, and add `moment_n_mm` of the joint to the judgment.
- **Groups with dozens of screws:** use `--mesh-mm 3` or coarser. A 120×80 lid on a box at 2 mm takes about 2 minutes.
- Strength does not check the thickness in `Screw.through`: first `screw:ID` in [`ready`](declare.md#screws) must be `clear`.

## Hinges

```python
Joint(a="body", kind="hinge", at=((0.0, 5.0, 5.0), 6.0), axis=(1.0, 0.0, 0.0))  # a wheel on its sleeves
```

- A hinge holds a body against the ground the way a bearing does: on the faces within `r` of the point the radial displacement (from the axis line through `at`, so `at` must be on the axis) and the one along the axis are held, the turn about the axis is free. It carries no moment about the axis. `axis` is a signed axis (`"+Y"`) or a vector, not zero.
- **Take the bore, or the axle's cylindrical face.** On a flat ring (a cheek around the axis) the hinge holds the axial and the in-plane radial displacement, and only the slip along the circle is free: it still carries a tilt of the cheek, and the stresses there look like a clamp's. On a face that contains the axis only the displacement in that plane is held.
- This is not [`Hinge`](declare.md) of a moving mechanism (`about`, `turn_axis`, [declared here](declare.md)): a `Joint` hinge is a support of the calculation, nothing moves.
- No `b`: a hinge between two bodies is `unknown`. No `axis` is `unknown` too.
- **Bodies joined rigidly and held to the ground only by hinges on one line are a mechanism:** they turn about that line. The answer has `turns` while the loads give no moment about the axis; a moment about it is `unknown` (not held). Add a support, a rigid joint to the ground or a second hinge off the line. A group that also has a support, such a joint or a stop to a body outside is not flagged: the solve decides.
- Hinges are one line if the axis of each, followed over 100 mm (or the span of the hinges, if more), stays within 0.5 mm of the first. Hinges farther apart hold the turn through the lever.
- A body on one line of hinges that moved over 1000 mm (a small moment about the line turned it) is `unknown`, not held. After a large turn about a hinge, the contact between bodies is lost: the contact search follows only small motions, and a stop that has to bear after the turn gives `unknown` (passing through). The answer names the bodies on hinges and how far they moved.

## Inertial load

```python
Load(case="nose", accel_g=(0, 0, -750), angular_rad_s2=(0, 4000, 0), about=(100, 0, 40), state="loaded")
```

- With no `on` (and no `at`, `force_n`, `moment_n_mm` or `window`): it acts on **every body of the state** that is joined to the ground. Declare at most one in a case (a second is refused when the model is read); `angular_rad_s2` needs `about`, or `free=True` takes both from the free body. The bodies that no limit of the case names are in `not_judged`; a case with no limit at all gives a pair `unknown` for each.
- The body force of a body is its density times `a(x) = a0 + α × (x − about)`, `a0 = accel_g` in g, `α = angular_rad_s2`, `about` in mm. The sign is that of gravity: the field is what pulls the mass.
- A drop: [`drop`](drop.md#landings-with-a-tilt-and-a-turn) with `tilt_deg` gives this field for each landing at the moment of the largest force (`load` of the row). The robot is stopped by the ground with an acceleration `a_robot` (up, for a body that lands). The field is **minus** `a_robot`: `a_robot = +750 g` up is `accel_g = (0, 0, -750)`. For an acceleration that differs along the body (0.36 of 750 g at the rear edge, 1.66 at the nose) take it along z as `a_z(x)` at two points on the x axis, in the sign of the field: about the y axis `α_y = −(a_z(nose) − a_z(rear)) / (x_nose − x_rear)` in rad/s2 with `a` in mm/s2 (1 g = 9806.65 mm/s2), `about` a point of the line where `a_z` is the `a0` you give.
- **A free body.** `Load(case="nose", accel_g=(0, 0, -750), free=True, state="loaded")`, with no `angular_rad_s2` and no `about`: the robot, struck by the floor, turns freely instead of being clamped by the supports. The tool finds the angular acceleration. It takes the centre of mass `c` of all bodies of the group (stiff blocks of bought bodies too, each mass spread over its volume), the inertia tensor `I` about `c`, and the push of the floor: the supports of the case (`Joint` `support`, or a rigid joint to the ground) balance the force `m * a0`, and that resultant acts through `p`, the centroid of the faces of their patches. The push has no moment about `c` when `I * alpha = m * (p - c) x a0`; `about` is `c`. The answer repeats the numbers in `inertia` (`angular_rad_s2`, `about`, `free_body`). A uniform bar struck at one end gives the field 4 `a0` at that end, `a0` at the centre, -2 `a0` at the far end, and no moment in the support. **The assumption:** the push goes through the centroid of the patches. That is exact for one patch, or patches symmetric about `c`; with patches far apart, give the one that is hit first (the others would only carry the turn the first one lets). **The ordinary loads of the case are balanced too:** the floor's push is `−m·a0 − ΣF`, and the moments of the forces `F` (at the centre of their spots) and of `moment_n_mm` go into `I·α`. A body with no support is `unknown`. A hinge or a stop against the ground in a free case is refused when the model is read (`cases` leaves it out of the case): the body stands on its supports only.
- The mass of a body is `mass_g`, else volume × `fill` × density of the material (the same as [`rest`](rest.md)), spread over its volume; a body with no known mass is `unknown`. Only the bodies of the group are loaded; a neighbour that stands immovable has no stress.
- It joins the loads on bodies of the case; supports and joints balance it. The answer repeats it in `inertia`.
- **A bought body (a battery, a board) carries its mass.** A body with `mass_g` and no elastic data (no `material_data` with a `force` section, and no reference material with one), installed in the state and joined to the group by declared joints, is computed as a **stiff block**: Young's modulus 10 times that of the stiffest body of its group, Poisson 0.3, its `mass_g` spread over its volume. Its inertia goes into the bodies that hold it through its joints, as the force of those joints; it is not judged (no pair; not in `not_judged`; named in `inertia.blocks`). 10 times is enough: the stress of the holder does not change between 3 and 100 times. Give the body `material_data` with force data and it is an ordinary body that gets its own limit. A limit that names a block or covers all bodies leaves it out, and a force load on it is carried like the force on any body but gives no pair. **A block is meshed from its own shape:** a detailed bought model (a populated board, hundreds of faces) can make the group fail to mesh or take much memory; draw such a body as a plain box or a simple solid for strength (a state with `shapes`, or another instance), and give it `mass_g`. Without an inertial load in the case such a body has no material and the pair is `unknown`.
- **A body with a `mass_g` that no joint holds to the ground** is not in the calculation: its weight is missing. It is named in `inertia.no_joint`, and in `no_joint` of the answer (case and bodies); join it.

## Running

- **A pair** `case/part` exists for every load, every part named in the limits of a case, and every part of a group of [joined bodies](#joined-bodies) under load. A part without a load outside such a group is `unknown`.
- **`not_judged`** lists per case the bodies that were computed with a loaded group, but that no limit of the case names and no load is on: nothing says whether they hold. Name them in the limit of the case. A body the state of the case lacks is neither a pair nor in `not_judged`; a limit or a load that names it gives `unknown`: not installed in that state. It is not a failure code; over all models it is in `notes`.
- **The answer** is `summary`, then `problems`: a row per pair that is not `within_limit` (`pair`, `status`, `peak_mpa`, `limit_mpa`, `reason`), and `results` by pair. With `--case` or `--body` also `details`: the whole records of the chosen pairs (stresses, place of the peak, forces in joints). All records are in the `--report` file.
- **`--since`** recomputes a pair if any of these changed: the shape of the part or of the other body of its stop (the measured gap), the load, the joints, the limit, the elastic properties of the material (for [joined bodies](#joined-bodies) all of this over the whole group), `--mesh-mm`, the tool itself or the calculation packages (ngsolve, netgen-mesher, numpy, scipy, manifold3d). Other answers are carried over. A part whose version cannot be told, and a pair that failed with an error, are always computed.
- **`--since` does not change the report.** Add `--report strength.json`, and the next run compares with the new one.
- **An error in one pair** (a load patch without faces) does not stop the others: the pair is `unknown` with the reason. `--case` and `--body` compute only the chosen pairs.
- **Pairs run one after another** (`--workers 1`): the solver itself takes up to 8 threads (`OMP_NUM_THREADS` sets another number), and a large body takes gigabytes of memory. `--workers 4` computes independent pairs at once and shares the threads among them; pairs of one group of joined bodies are computed once. Free memory is shared among them: a pair that lacks memory or time among the others (the mesher's `bad_alloc`, a calculation killed by the system, no mesh in time) is **computed again alone, automatically, after the other pairs**, with all the threads and memory; it stays `unknown` only if it lacks them alone too (then a coarser `--mesh-mm`). An answer that depends on the machine (not enough memory or time for the mesh) is not carried over by `--since`.
- **A long calculation was interrupted:** start again, the report is written at the end. One pair can be computed with `--case` and `--body`.

## The stress fields

`--fields FILE.npz` also writes, per case and body, the surface of the mesh with the largest principal stress and the displacement at its vertices. [`picture` and `view`](picture.md#a-stress-map) draw them; verdicts and reports are the same with or without it.

- Each field keeps the question it answered. After an edit of the body, a load, a joint or a limit, or an update of the tool, it is refused: run again.
- With `--since` a pair is carried over only if the file has its field; fields of pairs that were not asked stay in the file.
- The file is binary and can always be made again: keep it out of git.
- With `MODELS` name one model (`--model`).
- **The map is the averaged field at the surface.** The peak of the answer may lie inside the body and be higher than any colour; at joints, contacts, loads and sharp corners both read too low ([accuracy](#accuracy)).

## Verdicts

The field is `status`.

| `status` | Meaning |
|---|---|
| `exceeded` | the nominal stress is above the limit, so it is exceeded in a smooth place; in a body with no smooth place the peak decides |
| `at_risk` | the limit is exceeded only at a joint, contact, load or sharp edge (round it, enlarge the patch, refine the mesh), or the peak is above 0.9 of the limit, or the stress at such a place is above 0.3 of the limit, or the body is small (less than 85 % of it is farther than `nominal_margin_mm` from such places) and the nominal is above 0.5 of the limit; the rule with its numbers is in `risk` |
| `within_limit` | the rest |
| `unknown` | no answer, the reason is in `reason` |

`at_risk` is not a pass without a written reason.

`unknown` of the calculation names the reason and what to do:

- it did not converge;
- a body of the state is held by nothing and pressed by nothing (named);
- nothing can hold the load;
- bodies overlap as drawn (more than 0.05 mm);
- after solving, bodies with a stop went another 0.01 mm or more into each other (a contact was missed), bodies without a stop 0.05 mm (declare a stop); the answer names where (`at`: the point between the two faces as drawn, not after the bending; and how far apart they are drawn), so you see which pad of the model to move;
- a stop between bodies does not press and a body moved farther than 5 mm;
- the calculation does not fit into free memory (the reason gives the size of the mesh: take a coarser `--mesh-mm`; with `--workers` it was already tried alone);
- the mesh could not be built.

**`meshing`** says the mesh was built with other than the default setting; if the edges were taken as straight, a round hole or fillet is a polygon.

## Accuracy

Compared with CalculiX on a fine mesh, the tool's mesh at 2 mm:

| What | Difference |
|---|---|
| forces in joints and stops | up to 4 % |
| deflections of loaded parts | up to 3 % |
| nominal stress | usually up to 15 %, in places 17 % |
| small supports under a contact patch, where stresses are small | up to 45 % |

- The stress is taken from a field averaged over the body. In a smooth place it agrees with the reference within percent.
- **At the edge of a patch, a contact and on a sharp edge the peak at 2 mm is too low: in beams and lids by up to 2.5 times, in small pillar supports by up to 5.** So `at_risk` there starts at 0.3 of the limit, and for a small support even `within_limit` at a contact is no proof: compute it with a finer mesh. One value read at such an edge proves neither failure nor safety.
- A shift of a part by 0.01 mm changes the mesh and may change the peak by 10 %, a turn of a part by 30 %.
- No friction, bolt tightening, large displacements, plasticity, creep or fatigue.
- Only the largest tension is judged: not crushing, buckling, or the weaker bond between printed layers.
- The answer is about one body or a group of joined bodies in one case of loading. A repeated calculation of the same model gives the same numbers. If the stress is right at the limit, take it that there is no margin and change the part.
