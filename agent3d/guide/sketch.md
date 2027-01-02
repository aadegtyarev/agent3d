# Start with a sketch

[Guide](../project-guide.md)

**When:** a new product, or a change of layout. **The sketch is the model:** never draw the layout in a separate script with its own coordinates, for the numbers would then live twice and be carried over by hand.

A sketch body stands for a whole assembly (a `block`, a `tower`, a `spool_bay`) that the details will fill later; its solid is the planned envelope.

1. Put the layout numbers in one module, e.g. `layout.py`: the position and size of each assembly and the clearances you plan.
2. Make each assembly a `cad.box` or `cad.cylinder` at its place, with `Body(made=..., material=..., sketch=True)`. Declare states, requests, pairs and wires as for the finished product.
3. Check on the envelopes: `uv run agent3d quick` for overlaps and wires, `ready` for the ways and whether it comes apart, `rest` for mass and balance. There is no bed check: a sketch body is a whole assembly, and the bed starts with its real parts. Printing, thin walls, `drawings`, `export 3mf` and `slice` skip a printed sketch body and name it under `not checked` (`printing of block (sketch)`); strength is not skipped; `picture` draws a sketch see-through.
4. Show the owner `uv run agent3d picture --from top --from front`, or a `SHEETS` entry with `Segment` dimensions ([picture](picture.md)).
5. After the owner agrees, replace the sketch bodies one at a time by the real parts, keeping the names and the numbers of `layout.py`, and drop `sketch=True` of each.

```python
# layout.py, the only place of the numbers (model3d.py does `import layout` and reads layout.BLOCK)
BLOCK = (0, 120, 0, 80, 0, 60)
TOWER = (130, 170, 0, 40, 0, 200)

# model3d.py, in load()
sketch = Body(material="petg", made="printed", sketch=True)
parts = (cad.solid("block", cad.box(*BLOCK), sketch),
         cad.solid("tower", cad.box(*TOWER), sketch))
```

`ready` is the gate before printing, and a box cannot be printed: while a body is a sketch it is `blocked` (kind `sketch`), one line for all (`2 bodies are still sketches: design them before printing (block, tower)`); `quick` only notes how many are left.
