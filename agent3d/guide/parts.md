# Parts and the cache

[Guide](../project-guide.md) · [model3d.py](model3d.md)

## The cache of parts

`build()` called from a module of a sub-folder keeps its pieces in the `.cache/` beside the nearest `model3d.py` above it (not beyond the folder with `.git` or `pyproject.toml`), so a package by node shares one cache.

`build({name: function})` builds parts in parallel and takes the unchanged ones from `.cache/` next to `model3d.py`. A part is rebuilt when something its function depends on changes: code, constants, other functions and modules of the project, installed packages and the sources of the agent3d modules the part reaches (`cad`, …, and `build`) with what they import: an update of a command, the screen or the guide does not rebuild it, an update of `cad` does.

A part is built every time if it uses:

- `getattr`, `eval`, `dir`, `__doc__`;
- files: `open`, `read_text`, `import_step` and the like;
- environment variables, time, random numbers, external commands;
- a class or an object whose own content is one of these, or cannot be pickled (a lock, an open file).

A class of the project is followed by its code like a function: its name, its bases and its own attributes and methods; a dataclass, a `NamedTuple` or a plain class of values returned by a part costs nothing.

The tool writes the reason to stderr, a line per part, at the start of every command. Such a part is built again by every command. When its version changes from run to run (fillets, boolean operations), `ready` and `--since` cannot reuse what they keep about it either. Look for these lines when the tool is slow. These words count anywhere in the code of the part and in its texts, but not in the docstring of a function (one inside another function excepted).

Parts that one function makes together may stay together: `build({"robot": robot})["robot"]` keeps the whole result, a dict of bodies too. An unchanged model is then not drawn again; an edit draws all of it.

**The version of a body.** With fillets and boolean operations the version of a shape changes from run to run (the order inside the CAD kernel), and `--since` recalculates such parts for nothing. Build them through `build()`: the result is read from the cache on the first run too, so the version is the same as later. The one thing the cache does not notice is a change of a file that an installed library reads.

**Worktrees.** Every linked `git worktree` of a repository uses the `.cache/` of the main checkout (the same folder of the model under it; made there if it is missing), so a fresh worktree starts warm: what is kept is keyed by content (pieces, what bodies meet, answers of taking apart, the reports `ready` and `quick` reuse). The journal (`.cache/journal/`: open since, fixed since, how long a run took) stays in each worktree, so that branches do not mark each other's findings fixed. A bare or missing main checkout, a folder that cannot be written or a project outside git keep `.cache/` in place. What bodies meet and the answers of taking apart are dropped when no run has read them for 12 hours (a model is developed over a few days); a run reads what it needs first, so its own answers stay. Taking apart does not drop what a run did not ask while worktrees share the cache. The same 12 hours hold for the files of parts (and of KiCad boards): a run that reads a file touches it (at most once an hour), and a run that writes a new version of a part drops the other versions only when nobody has read them for 12 hours, so worktrees with different versions of a part do not delete each other's file.

**When to delete `.cache/`:** a part looks stale, or a file that an installed library reads has changed. It is safe at any time: the next run builds the parts again.

## Your own parts

A part of your own (say, a battery of two cylinders) is an ordinary Python function that returns a solid; keep such functions in the project's `parts.py`:

```python
# parts.py
import build123d as bd


def two_cells():
    cell = bd.Cylinder(9, 65, rotation=(0, 90, 0))
    return cell + bd.Pos(0, 18.5, 0) * cell
```

`from parts import two_cells` in `model3d.py`, then `build({"battery": two_cells})`.

## Fasteners and bearings

Do not draw them: screws, nuts, washers, heat-set inserts and bearings to standards are in [bd_warehouse](https://github.com/gumyr/bd_warehouse) (Apache-2.0). Release 0.4.0 does not work with build123d 0.15, so take the tested revision:

```sh
uv add "bd_warehouse @ git+https://github.com/gumyr/bd_warehouse@27da3e2a1c9377f7731a4931f0e45a2f0751b9ed"
```

For a screw, return the shape from a function and give it to `Screw(..., shape=screw())`: the tool derives the place, the states and the access from [the record](declare.md#screws).

```python
import build123d as bd
from bd_warehouse.fastener import SocketHeadCapScrew


def screw():
    """ISO 4762, M3 x 10, with the full diameter of the shank."""
    body = SocketHeadCapScrew("M3-0.5", 10)
    radius, length = body.thread_diameter / 2, body.length
    return body + bd.Pos(0, 0, -length / 2) * bd.Cylinder(radius, length)
```

- **Always add the shank.** Without a thread the library draws it at the inner diameter (1.57 mm instead of 2 for M2), and the check says `clear` where the screw will not pass.
- **Do not turn the thread on** (`simple=False`): checking one screw takes seconds instead of a fraction of a second, and the kernel fails to build some nuts.
- The screw's axis is Z, the plane under the head is z = 0, the shank goes down.
- Check the sizes of other parts of the library against the standard once.

## Bought and shared parts

**Boards, connectors, power, drives:** look first in [model-parts](https://github.com/aadegtyarev/model-parts), where each part names the source and reliability of its sizes. Add a new bought part there too.

**Parts shared by several projects** go into a separate repository as an ordinary Python package with the same kind of functions, added with `uv add "name @ git+address"`. The cache notices a new revision of the package even if the version number is the same. Take the size of a bought part from the maker's documentation or a measurement, and name the source in the function's description.

**A model from another CAD**, or yours finished there by an engineer: [the shape comes from its STEP file](export.md#after-the-hand-over).

**A body from a mesh** (an STL, a scan, a sculpt): `Mesher().read(path)[0]` of build123d makes a solid with a CAD face per triangle. Reading takes longer than the triangles grow: 39 000 in about 30 s, 440 000 not in 15 minutes; every check slows with the faces too. Above some tens of thousands of triangles simplify the mesh first, `manifold3d.Manifold(manifold3d.Mesh(vertices, triangles)).simplify(0.05)` (within 0.05 mm), and let [`build`](#the-cache-of-parts) keep the result. `Mesher` may also give back an open `Shell` of a sound mesh (one tolerance of `simplify` reads as a solid, the next one does not): `cad.solid` refuses a shape that encloses no volume, by the name of the body; try another `simplify` tolerance.

## A large model: a package by node

See [editing.md](editing.md#layout); `build()` keeps a piece in the node: [the cache of parts](#the-cache-of-parts).
