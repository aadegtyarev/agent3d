# export: the model for a simulator or another CAD

[Guide](../project-guide.md) · [model3d.py](model3d.md) · [rest](rest.md)

Motion, contacts, friction and motors are the work of a simulator. agent3d does not simulate: it
prepares the model, so that the project does not keep a second description of its robot by hand.
Only [MuJoCo](https://mujoco.org) is supported.

```sh
uv run agent3d export mujoco --state assembled --out robot-mujoco
```

`--state` may be left out when there is one state; `--out` defaults to `<model>-mujoco`. `--model`,
`--params` and `--variant` mean what they mean in every command.

## What you get

`model.xml` (MJCF) and `meshes/`, in metres and kilograms, named by the IDs of your bodies.

- The bodies of the state are **one free rigid body** called `root` (a `freejoint` of the same name),
  except those a `Hinge` names. Its frame is the origin and the axes of your model.
- Mass, centre of mass and the full inertia tensor come from the solids and `Body.mass_g`, or
  material and `fill`, exactly as [`agent3d rest`](rest.md#masses) counts them. While any mass is
  unknown the answer is `unknown` with `without_mass`, and nothing is written.
- `made="virtual"` bodies are left out. A `Screw` goes with the body that holds its thread.
- Pairs that the state names in `mated` and that fall into two simulator bodies are excluded from
  contacts.

**Not written, because the 3D model does not know it:** friction, damping, stiffness, armature,
motors, sensors, control, the floor. MuJoCo's defaults stand there until you set them.

The export writes `model.xml` again every time. Do not edit it: include it from a file of your own.
It refuses to replace a `model.xml` it did not write.

## What turns

Declare it on the scene of `model3d.py`; no check reads it.

```python
Hinge("wheel_l", ("tyre_l", "hub_l"), about=(0, 27, 0), turn_axis="+Y")
Hinge("shin", ("shin",), (10, 0, -40), "+Y", range_deg=(-30, 90), on="thigh")
```

- `name` — the name of the joint and of the simulator body.
- `bodies` — the IDs that turn together. Those the state does not have are left out, so one hinge may
  name the bodies of several poses.
- `about`, `turn_axis` — a point of the axis and its direction, as in `Step`; the right-hand rule.
- `range_deg` — `(lowest, highest)`, **counted from the pose drawn in the model**: that pose is 0 and
  lies within it.
- `on` — the hinge that carries this one; left out or `"root"`: the free body.

Slides are not supported. Gears, linkages and two wheels on one motor are `<equality>` of your file.

## Your file around the export

`model3d.py`:

```python
from build123d import Cylinder, Pos, Rot, Sphere

from agent3d import Body, Hinge, Scene, State, cad


def load():
    body = Body(material="petg", made="printed", fill=0.5)
    wheel = Body(material="tpu", made="printed", fill=0.5)
    parts = [cad.solid("chassis", cad.box(-60, 40, -20, 20, -10, 15), body),
             cad.solid("caster", Pos(-45, 0, -20) * Sphere(10), body),
             cad.solid("tyre_l", Pos(0, 27, 0) * Rot(90, 0, 0) * Cylinder(30, 10), wheel),
             cad.solid("tyre_r", Pos(0, -27, 0) * Rot(90, 0, 0) * Cylinder(30, 10), wheel)]
    hinges = (Hinge("wheel_l", ("tyre_l",), (0, 27, 0), "+Y"),
              Hinge("wheel_r", ("tyre_r",), (0, -27, 0), "+Y"))
    scene = Scene(model="cart", instances=tuple(parts), hinges=hinges)
    state = State("assembled", installed=tuple(p.id for p in parts),
                  mated={("caster", "chassis"): "glued into the chassis"})
    return scene, {"assembled": state}, {}
```

`robot.xml`, yours. The floor goes at `lowest_z_m` of the answer:

```xml
<mujoco model="cart-on-a-floor">
  <include file="robot-mujoco/model.xml"/>
  <option integrator="implicitfast"/>
  <worldbody>
    <geom name="floor" type="plane" size="2 2 0.1" pos="0 0 -0.0301"/>
  </worldbody>
  <contact>
    <pair geom1="tyre_l" geom2="floor" friction="0.7 0.7 0.005 0.0001 0.0001"/>
    <pair geom1="tyre_r" geom2="floor" friction="0.7 0.7 0.005 0.0001 0.0001"/>
    <pair geom1="caster" geom2="floor" condim="1"/>
  </contact>
  <actuator>
    <velocity name="left" joint="wheel_l" kv="0.05" forcerange="-0.3 0.3"/>
    <velocity name="right" joint="wheel_r" kv="0.05" forcerange="-0.3 0.3"/>
  </actuator>
  <sensor>
    <jointvel name="left_speed" joint="wheel_l"/>
  </sensor>
</mujoco>
```

`run.py` (`uv run --with mujoco python run.py`):

```py
import mujoco

model = mujoco.MjModel.from_xml_path("robot.xml")
data = mujoco.MjData(model)
data.ctrl[:] = 5  # rad/s
for _ in range(1000):
    mujoco.mj_step(model, data)
print("driven forward, m:", round(float(data.body("root").xpos[0]), 3))
```

The integrator matters: with MuJoCo's default Euler at 2 ms these velocity motors are unstable on such
light wheels, and the cart jumps.

`MjSpec.attach` works too, when you want the robot at another place or with a prefix.

Things MuJoCo does that surprise:

- Angles of the export are in degrees: no `<compiler angle="radian"/>` before or around the include
  (or use `MjSpec.attach`).
- Loading through a relative path with a folder, such as `"sim/robot.xml"`, does not find the meshes of
  an included file: give an absolute path.
- A shaft in a bore with a small play touches at the start: the shapes are triangles and pieces.

- Friction of a contact is the **larger** of the two geoms, and ours have the default 1: a slippery
  floor changes nothing by itself. Set it with `<pair>`, as above, or with `priority` on your geom.
- A body does not collide with the one that carries it (a leg passes through the hull of `root`).
  `<option><flag filterparent="disable"/></option>` turns that off.

## Shapes that touch

MuJoCo replaces a mesh by its convex hull, which closes every hollow. So each body has a mesh to look
at, without contacts, and separate shapes for contacts (group 3, hidden in the viewer by default).
A geom is named by the body ID; several pieces are `ID.1`, `ID.2`, …

| `shape` | When |
|---|---|
| `box`, `cylinder`, `sphere` | the solid is one, or what the primitive adds to it is filled by bodies that never collide with it (its simulator body and the one that carries it): a tyre round its hub on an axle is a cylinder (`filled_by`) |
| `hull` | the same, for the convex hull of the solid: rounded and chamfered bodies |
| `pieces` | everything else: convex pieces by [CoACD](https://github.com/SarahWeiii/CoACD), at most 32 |

A primitive or the hull is also taken instead of pieces when it holds the whole body and sticks out
at most 0.5 mm further than they would: a ribbed tyre stays a cylinder.

`shapes` of the answer says for every body how far the shapes depart from the solid:

- `added_mm3` — empty space that became solid; `extra_mm` — how far the shapes stick out;
- `lost_mm3` — solid that no shape covers; `missing_mm` — how far the solid sticks out of the shapes.

**Read them before you trust a contact.** Pieces approximate: thin walls, ribs, holes, narrow slots and
clearances of a millimetre or two may be closed or gone; `extra_mm` shows it. `start_overlaps` lists bodies of different simulator
bodies whose shapes already overlap at the start: MuJoCo will push them apart. Where a shape matters
and is not good enough, replace it in your file (`MjSpec`), or draw the body simpler in the model.

`soft_as_rigid` names the TPU bodies: they are rigid here. Contact softness is `solref` and `solimp`,
yours.

A hollow body with many openings, such as a robot's shell, takes minutes and up to a few gigabytes.
The pieces are kept in `.cache/` of the project, by the version of the body. A decomposition is stopped
after `--timeout` seconds for one body (120 by default) or at 3 GB; that body is then exported as its
convex hull, **which closes every hollow**, and `problems` of the answer names it. CoACD can be slow on plain
shapes too (a block with one narrow slot runs into the limit), so read `problems`.

Pairs of `mated` in different simulator bodies switch off all contacts between those two bodies, not
only between the pair: MuJoCo excludes whole bodies. `excluded_contacts` lists what is off. Of the
carrier, only what stays filled while the hinge turns counts towards `filled_by`.

## export step

agent3d is not a CAD. When the layout is settled, an engineer may finish the model in one.

```sh
uv run agent3d export step --state assembled --out robot.step
uv run agent3d export step --body lid --out lid.step
```

An assembly of exact solids in millimetres, each named by its ID (`/` comes back as `_`), in the
colours of `picture`; `virtual` bodies are left out. The code that built them does not go along.

### After the hand-over

There is one source of the shape at a time: your code before the hand-over, the CAD file after it.

- **The way back into code does not exist.** STEP holds the finished shape, not how it was built. Do
  not rebuild the engineer's changes in the old functions; delete the functions that drew the parts.
- **The checks go on.** Save the file as STEP (not STL) beside `model3d.py` and take the bodies from
  it. Every command works as before; states, requests, screws, loads and materials stay in
  `model3d.py`, and an ID that is gone from the file is named as an error.
- **The names must survive in the CAD:** they tie a solid to its material and its requests. A part
  that got a new name, or a new part, is entered in `model3d.py`.
- **A finding goes to the engineer:** which bodies, where, how much, with `picture --problem`. Do not
  repair the shape in code, the next file would undo it.

```python
import build123d as bd
from agent3d import Body, Scene, State, cad

PRINTED = Body(material="petg", made="printed")
BODIES = {"box": PRINTED, "lid": PRINTED}


def solids(file):
    return [cad.solid(one.label, one, BODIES[one.label]) for one in bd.import_step(file).children]
```

A file without an assembly has no names: take its `.solids()` and name them yourself.
