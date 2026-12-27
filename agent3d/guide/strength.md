# strength: do the parts hold the load

[Guide](../project-guide.md) · [model3d.py](model3d.md)

A linear elastic calculation of the largest tensile stress against a limit.

```sh
uv run agent3d strength --report strength.json          # all "case and part" pairs
uv run agent3d strength --since strength.json           # after an edit: only what changed
uv run agent3d strength --case steady --body beam       # one pair
```

## Declaring loads

`joints`, `loads` and `limits` of `Scene`; example: `examples/beam/model3d.py`.

- `Joint.kind` is `rigid`, `stop` or `support`.
- `Load.state` is a declared state or not set; `Load.source` goes into the answer.
- A body has one load in one case; every support must take faces.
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
- **Groups with dozens of screws:** use `--mesh-mm 3` or coarser. A 120×80 lid on a box at 2 mm takes about 2 minutes.
- Strength does not check the thickness in `Screw.through`: first `screw:ID` in [`check`](check.md#screws) must be `clear`.

## Running

- **A pair** `case/part` exists for every load, every part named in the limits of a case, and every part of a group of [joined bodies](#joined-bodies) under load. A part without a load outside such a group is `unknown`.
- **The answer** is `summary`, then `problems`: a row per pair that is not `within_limit` (`pair`, `status`, `peak_mpa`, `limit_mpa`, `reason`), and `results` by pair. With `--case` or `--body` also `details`: the whole records of the chosen pairs (stresses, place of the peak, forces in joints). All records are in the `--report` file.
- **`--since`** recomputes a pair if any of these changed: the shape of the part or of the other body of its stop (the measured gap), the load, the joints, the limit, the elastic properties of the material (for [joined bodies](#joined-bodies) all of this over the whole group), `--mesh-mm`, the tool itself or the calculation packages (ngsolve, netgen-mesher, numpy, scipy, manifold3d). Other answers are carried over. A part whose version cannot be told, and a pair that failed with an error, are always computed.
- **`--since` does not change the report.** Add `--report strength.json`, and the next run compares with the new one.
- **An error in one pair** (a load patch without faces, two loads on a part) does not stop the others: the pair is `unknown` with the reason. `--case` and `--body` compute only the chosen pairs.
- **Pairs run one after another** (`--workers 1`): the solver itself takes up to 8 threads (`OMP_NUM_THREADS` sets another number), and a large body takes gigabytes of memory. `--workers 4` computes independent pairs at once and shares the threads among them; pairs of one group of joined bodies are computed once. Free memory is shared among them: a pair that lacks it is `unknown` with the reason, and is worth computing again without `--workers`. An answer that depends on the machine (not enough memory or time for the mesh) is not carried over by `--since`.
- **A long calculation was interrupted:** start again, the report is written at the end. One pair can be computed with `--case` and `--body`.

## Verdicts

The field is `status`.

| `status` | Meaning |
|---|---|
| `exceeded` | the nominal stress is above the limit: exceeded in a smooth place |
| `at_risk` | the limit is exceeded only at a joint, contact, load or sharp edge (round it, enlarge the patch, refine the mesh), or the peak is above 0.9 of the limit, or the stress at such a place is above 0.3 of the limit, or the body is small (less than 85 % of it is farther than `nominal_margin_mm` from such places) and the nominal is above 0.5 of the limit; the rule with its numbers is in `risk` |
| `within_limit` | the rest |
| `unknown` | no answer, the reason is in `reason` |

`at_risk` is not a pass without a written reason.

`unknown` of the calculation names the reason and what to do:

- it did not converge;
- nothing can hold the load;
- bodies overlap as drawn (more than 0.05 mm);
- after solving, bodies with a stop went another 0.01 mm or more into each other (a contact was missed), bodies without a stop 0.05 mm (declare a stop);
- a stop between bodies does not press and a body moved farther than 5 mm;
- the calculation does not fit into free memory (the reason gives the size of the mesh: take a coarser `--mesh-mm` or fewer `--workers`);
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
- **At the edge of a patch, a contact and on a sharp edge the peak at 2 mm is too low: in beams and lids by up to 2.5 times, in small pillar supports by up to 5.** So `at_risk` there starts at 0.3 of the limit, and for a small support even `within_limit` at a contact is no proof: compute it with a finer mesh. A point on such an edge decides nothing.
- A shift of a part by 0.01 mm changes the mesh and may change the peak by 10 %, a turn of a part by 30 %.
- No friction, bolt tightening or large displacements.
- The answer is about one body or a group of joined bodies in one case of loading. A repeated calculation of the same model gives the same numbers. If the stress is right at the limit, take it that there is no margin and change the part.
