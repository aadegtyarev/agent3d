# Start with a sketch

[Guide](../project-guide.md)

**When:** a new product, or a change of layout. **The sketch is the model:** never draw the layout in a separate script with its own coordinates, for the numbers would then live twice and be carried over by hand.

A sketch body stands for a whole assembly (a `block`, a `tower`, a `spool_bay`) that the details will fill later; its solid is the planned envelope.

1. Put the layout numbers in one module, e.g. `layout.py`: the position and size of each assembly and the clearances you plan.
2. Make each assembly a `cad.box` or `cad.cylinder` at its place, with `Body(made=..., material=..., sketch=True)`. Declare states, requests, pairs and wires as for the finished product.
3. Check on the envelopes: `uv run agent3d quick` for overlaps and wires, `ready` for the ways and whether it comes apart, `rest` for mass and balance. There is no bed check: a sketch body is a whole assembly, and the bed starts with its real parts. Printing, thin walls, `drawings`, `export 3mf` and `slice` skip a printed sketch body and name it under `not checked` (`printing of block (sketch)`); strength is not skipped; `picture` draws a sketch see-through.
4. Show the owner `uv run agent3d picture --from top --from front`, or a `SHEETS` entry with `Segment` dimensions ([picture](picture.md)).
5. After the owner agrees, replace the sketch bodies one at a time by the real parts, keeping the names and the numbers of `layout.py`, and drop `sketch=True` of each.
6. **When you replace a sketch body by real parts, declare its group with the same name and box (`GROUPS`), so that its envelope stays watched.** The body `block` goes, the group `block` comes, and the box of `layout.py` is its envelope, approved by the owner. A group name is not accepted in `State.installed`, in `Pair`s or in requests: rewrite the ID of `block` there to its parts.

```python
# layout.py, the only place of the numbers (model3d.py does `import layout` and reads layout.BLOCK)
BLOCK = (0, 120, 0, 80, 0, 60)
TOWER = (130, 170, 0, 40, 0, 200)

# model3d.py, in load()
sketch = Body(material="petg", made="printed", sketch=True)
parts = (cad.solid("block", cad.box(*BLOCK), sketch),
         cad.solid("tower", cad.box(*TOWER), sketch))
```

```python
# model3d.py, at module level; the parts replace the sketch body "block"
BLOCK = (0, 120, 0, 80, 0, 60)  # in the project: layout.BLOCK
GROUPS = {"block": Group(("housing", "lid", "gear*", "mechanism"), box=BLOCK),
          "mechanism": Group(("lever_*", "cam", "pin_*"))}
```

- A member is a body ID, a pattern (as `--body` takes them) or the name of another group, which nests them. The name of a group is not a body ID. `box` is optional: `(x0, x1, y0, y1, z0, z1)` in mm, as `cad.box` takes it. With several models, `GROUPS = {model: {...}}`.
- Refused at load: a member that matches nothing, a cycle of groups, a body in two groups that do not contain each other.
- **Where a group has a box,** `quick` and `ready` give a `blocked` line of kind `envelope` when a body of the group, at any depth, sticks out of the box by more than 0.1 mm: shrink or move the part, or grow the box if the owner agrees. Envelopes are checked in the first state of `STATES`: declare the assembled state first. Only the bodies installed in it count, by their bounds there (a rotated body by its bounds), no solids, so `quick` always asks. Boxes that overlap are not reported: real parts that collide are found by `overlaps`.
- `list` shows the tree: each group with its members, the number of bodies and the size of its box.
- **GROUPS orders the disassembly** in `ready` (`apart:`) and `disassemble`. A group that is complete (no member has left yet) and free to leave leaves whole before its parts do, then its parts are taken apart within it (its steps say `within`), nested groups the same way. A group that cannot leave whole comes apart as without `GROUPS`, and `GROUPS` never makes a body stuck. A [request](declare.md) with `group` stays a candidate as before. A group that nothing holds to the rest is a `held` line in `ready` ([ready](ready.md#is-every-part-held)).
- **Not done yet:** the page of `view` still lists the bodies flat.

`ready` is the gate before printing, and a box cannot be printed: while a body is a sketch it is `blocked` (kind `sketch`), one line for all (`2 bodies are still sketches: design them before printing (block, tower)`); `quick` only notes how many are left.
