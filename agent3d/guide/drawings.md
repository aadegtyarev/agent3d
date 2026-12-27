# drawings: sheets to compare a print with

[Guide](../project-guide.md) · [model3d.py](model3d.md)

```sh
uv run agent3d drawings --out sheets                 # all printed bodies (made="printed")
uv run agent3d drawings --out sheets --body shelf    # one body, any
uv run agent3d drawings --out sheets --page A3       # large parts on A3
```

A sheet per body: three dimensioned views (first-angle projection, ISO) and an isometric view, to check a printed part with calipers and lay it on the printout. Copies of one body, moved or turned, give one sheet. Files are named after body IDs; a file of the same name in the folder is overwritten. The JSON answer names the files, scale, page size and `not_dimensioned`: how many positions of faces, centres and surfaces got no dimension. `--params` and `--variant` work as usual.

**Printing.** The files are SVG with the page size in millimetres. Print from a browser at 100 % scale (not "fit to page") and check the 50 mm segment at the bottom with a ruler. For a PDF: `inkscape sheet.svg --export-filename=sheet.pdf`.

**What is on a sheet.**

- Scale 1:1 while the views fit on A4 (parts under 15 mm are enlarged), then 1:2 on A4, then A3; it is written in the title. If A4 came out below 1:1 and 1:1 fits on A3, the answer says so in `a3`.
- Dimensions are not repeated and do not close into chains: overall sizes; centres of holes and bosses, their diameters and the depth of blind ones; rectangular windows and slots (of equal ones in a row, the first and last); levels of flat faces.
- Nothing shorter than 1 mm (except overall sizes); at most eight on one side of a view, up to twelve with many holes and windows; a polygonal hole names the number of faces, its diameter taken over the faces.
- The part is taken in its own axes, not in the turn it has in the assembly.

**What a sheet does not promise.** It is not a drawing for manufacture: no tolerances, sections, frame or title block. It shows the main sizes, **not all**: the bottom of the sheet says what is left without. Compare only what is labelled, the rest by the model.

For a full drawing there is [draftwright](https://pypi.org/project/draftwright/) (AGPL, not a dependency of the tool): `uvx --from draftwright==0.6.1 draftwright render part.step -o part --size A3 --scale 1:1`. It writes in Latin script, is overloaded on complex parts and says what it could not dimension.
