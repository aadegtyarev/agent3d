# heat: how warm does it get inside

[Guide](../project-guide.md) · [model3d.py](model3d.md)

The steady heat balance of a housing: the temperature of the air inside and of each hot body, as built and with other ways of cooling. Every temperature is a range.

```sh
uv run agent3d heat                    # the only state
uv run agent3d heat --state docked     # one of several
```

To see the temperatures on the model, save the output of `uv run agent3d heat --json` as `heat.json`, then [`view --show heat.json`](picture.md#temperatures).

## Declaring the housing and the heat

The heat is a property of a body; the housing is a property of the scene.

```python
chip = Body(material="pcb_fr4", made="bought", power_w=(2.5, 6), max_c=70)
cell = Body(material="pouch_cell", made="bought", max_c=45)
housing = Enclosure(bodies=("box", "lid"), ambient_c=(18, 30), peak_min=10,
                    vents=Cooling(low_cm2=4, high_cm2=4, height_mm=35),
                    options={"bigger": Cooling(low_cm2=12, high_cm2=12),
                             "sealed_with_fan_inside": Cooling(stir=True)})
scene = Scene(MODEL, instances, heat=housing)
```

| Field of `Body` | Meaning |
|---|---|
| `power_w` | heat given off, W: a number, or `(typical, peak)`. `0` says the body is cold |
| `max_c` | the highest temperature it may reach, °C (datasheet, or the softening of a plastic) |
| `sink` | [where its heat goes by touching](#heat-through-touching): `{ID or "air": K/W}` |
| `surface_cm2` | the wetted area of a finned heatsink, from its datasheet, instead of that of its box |

Fins close together [trap their own warm air](https://www.electronicdesign.com/content/article/21186303/optimize-fin-spacing-how-close-is-too-close) and give off less than their area, so `surface_cm2` counts in full at the low end only; the high end takes the box. A heatsink whose datasheet gives K/W in natural convection is better declared as `sink={"air": …}`.

## Loads of a state

One scene can hold several modes of the product:

```python
docked = State("docked", installed=("box", "lid", "charger", "servo_l"),
               power_w={"charger": (2.5, 3.3), "servo_l": 0.05})
```

`State.power_w` stands over `Body.power_w` in that state; a body it does not name keeps its own, so say `0` for what rests. `State.max_c` (`{"battery": 45}`) stands over `Body.max_c` in that state, as `power_w` does: the battery that may reach 60 °C driving and 45 °C charging is one body with `max_c=60` and `State("docked", …, max_c={"battery": 45})`. `heat` judges the state against its own limit, and the row of `temperatures_c` says `max_c_from: "state docked"`; a body the state does not install is refused. `State.peak_min` stands over `Enclosure.peak_min`: driving may have a peak of 5 minutes and charging none, `State("docked", …, peak_min=FOR_GOOD)` (`from agent3d import FOR_GOOD`; not `0`, which is a peak of no length, and not `None`, which is the enclosure's own).

A dock or a stand that lands inside the hull of the walls goes into `Enclosure.outside` (the tool cannot tell it from a part inside an open housing). Otherwise its volume is taken from the air: when a single body that gives no heat takes a tenth of the hull or more, `enclosure.unpowered_in_air_cm3` and `notes` name it with its cm³ — a station is the sign. A station drawn as several small bodies is not seen this way: name all of them.

## Heat through touching

Without `sink` a body gives its heat to the air alone, so one that touches another is hotter here than in life: an upper estimate, and by how much it could fall is not known. No estimate is made from the contact area: [most measured contact resistances lie between 0.000005 and 0.0005 m²·K/W](https://en.wikipedia.org/wiki/Thermal_contact_conductance), a hundredfold, with pressure, roughness and what fills the gaps.

```python
led = Body(material="pcb_fr4", made="bought", power_w=0.2, max_c=80, sink={"body": (20, 60)})
charger = Body(material="pcb_fr4", made="bought", power_w=(2.5, 3.3), sink={"air": 25})
```

K/W (a number or `(lowest, highest)`) is yours: a datasheet of a pad or heatsink, or a measurement (rise in kelvins / watts through it). Declare each path once, on one of the two bodies (twice is refused). A target that is not installed in the state carries nothing; a virtual body or a wire takes no `power_w` and no `sink`. A range is solved with all paths at their lower K/W and again with all at their higher, and every temperature takes the worse of the two for its end of the answer; a body between two ranged paths can still fall outside: give one of them as a number to see.

**Through a metal strip and a pad** `conduction` adds the layers up, each (W/(m·K), mm along the heat, cm² across it): here a pad, 40 mm of aluminium 1 × 15 mm, adhesive tape. The conductivity is the datasheet's; the contact between the layers is not in it.

```python
from agent3d import conduction

board = Body(material="pcb_fr4", made="bought", power_w=2, max_c=80,
             sink={"body": conduction((3, 1, 2.25), (200, 40, 0.15), ((0.2, 0.6), 0.15, 6))})
```

The spot on the wall is then taken by the faces of the board. If the strip meets the wall on another area, draw the strip as a body: `board` with `sink={"strip": …}`, `strip` with `sink={"body": …}`.

- **To a neighbour:** the neighbour warms and gives the heat off by its own surface.
- **To a wall:** the K/W reaches the spot touched; from there the tool adds the way through the wall. The heat spreads along a thin wall only a little and leaves by both faces, partly **without warming the inside air first**. The spot is taken as a circle of the largest face of the body (low end) or the smallest (high end), with the fin around it: W/K = h·π·a² + 2π·a·k·t·m·K1(m·a)/K0(m·a), m² = h/(k·t), a its radius, k·t of that wall, h both faces together (the ordinary solution of an endless circular fin); never above h over that wall's area, which all paths into one wall share equally. For 2 mm of PETG with both faces open that is about 60–90 K/W on top of yours for a spot of 10 mm radius, 25–45 for 17 mm, 15–25 for 25 mm; metal far less. The spot is on the nearest side of the enclosure that the wall reaches. On a `covered` side its outer face counts only as far as the fin reaches past that side (r·K1(m·r) at the side's radius r over the same at a): hardly at all on plastic, mostly on metal.
- **To `"air"`:** a heatsink's K/W to the air around it, **instead of** the body's own surface.

Heat that a body outside leads in warms the walls and the air; `power_w`, `by_walls_w` and `by_air_w` count what is given off inside.

A body with `sink` can be `exceeded` when all it touches is named in the paths. These bodies, joined, are solved together as one small network of resistances.

| Field of `Enclosure` | Meaning |
|---|---|
| `bodies` | the IDs of the walls, all installed in the state. Every other body whose centre is inside their convex hull heats their air |
| `outside` | IDs of bodies that do not heat the air, wherever they are |
| `peak_min` | how long a peak lasts, minutes; left out: it lasts for good; [a state](#loads-of-a-state) may say its own |
| `ambient_c` | `(lowest, highest)` temperature around; default `(20, 30)` |
| `vents` | the openings, slits and fan **as built**; left out: closed. Openings are not looked for in the geometry |
| `options` | name → `Cooling` to compare with; left out: `fan_inside` (closed), openings of 2 % of the outer area low and high, a fan of 5 m³/h through such openings |
| `covered` | sides that give off no heat: `("-Z",)` (default, stands on a table), `()` for a thing on wheels or legs; not all six. A side covered in part: `{"-Z": 1, "+Y": 0.64}` (shares above 0 up to 1; wheels hiding 64 % of a side wall): the open share of the side gives off heat, and a spot on it has an outer face in that share too, taken at the middle of the side |
| `max_air_c` | a limit for the air itself |

`Cooling(low_cm2, high_cm2, height_mm, fan_m3_h, stir, slot_mm, fan_pa, fan_w, fan_leak_cm2, sink_air, in_jet)`: the **open** area of the openings low and high (holes, not the grille around them); `height_mm` from the low ones up to the high ones (default 0.8 of the height); `fan_m3_h` the free-air rating of a fan that blows through; `stir` a fan that only moves the air inside. `slot_mm=(width, gap, length)` is a slit of the air's way (behind a grille, a gap to a wheel), `length` along the flow. It counts in series with the openings, pressure drops added: its cross-section as one more orifice, and the laminar friction between its two walls, Δp = 12·µ·L·Q/(width·gap³) (plane Poiseuille flow). A 2 mm slit passes several times less than its cross-section would say. An outlet that faces a wall close by is such a slit: `slot_mm=(the outlet's perimeter, its distance to the wall, how far the air runs along the wall)`, e.g. gills with a 120 mm perimeter 3 mm from a wall that reaches 15 mm past them: `slot_mm=(120, 3, 15)`. **Several slits** go in a tuple, all in series, each adding its orifice and its friction: gills of 2 mm and a bottom slot of 4 mm, with a station wall 3 mm from the gills, `slot_mm=((120, 2, 3), (40, 4, 15), (120, 3, 15))`. Give the air's whole way; no slit is dropped for being wider.

**A slit in front of some openings only.** A station wall stands before the side gills, not before the bottom grille. Give the openings names, `low_cm2={"gill_l": 20, "gill_r": 20, "grille": 30}` (a dict instead of a number; the row's area is the sum), and name them as a fourth item of the slit: `slot_mm=((120, 3, 15, ("gill_l", "gill_r")),)`. The named openings of a row are side by side, each with its own copy of the slits that name it (width, gap and length are per opening); a row and slits without names stay in series with all the air, so a slit with no names is in front of everything, as before. The flow is shared between the side-by-side openings exactly (the pressure at which their flows add up to the flow of the way). The default options and `needed` keep every slit but take its names off: each is in series with all the air, which errs warm. Refused: a name that is not a key of `low_cm2` or `high_cm2`, a name that is not text, an opening of no area, a name in both rows (an opening is low or high). `fan_w` is the heat of the fan's motor in that cooling; leave it out when the fan is a body with `power_w`.

**A fan against resistance.** Without `fan_pa` the flow is 50–80 % of the rating whatever the openings; each option with a fan says `fan_flow_m3_h` and `openings_pa`, the pressure the openings and the slits take at that flow (both ends). Hold it against the fan's curve: if it gives less there, put that flow in `fan_m3_h`. With `fan_pa`, its maximum static pressure, the curve is taken as a straight line from there to the free-air flow, the flow is where it meets the pressure drop of the openings, Δp = ρ/2·(Q/(Cd·A))², and of the slits, and 50–80 % of that is counted. A real curve often dips below the line: the flow given by the maker for your pressure is better.

**A fan outside the housing** that blows at its openings (a station's fan at the robot's low intake) loses part of its air around them. `fan_m3_h` and `fan_pa` are that fan's, `fan_leak_cm2` the open area beside the openings through which its air escapes (it needs `fan_pa`, the curve is what the leak takes from). The flow is where the curve meets the openings (and the slits) and the leak in parallel, both orifices at the same pressure (the leak's Cd is 0.6 at the kind end and 0.75 at the harsh one, the other way from the openings'). Only the share through the openings is counted: the row's `fan_flow_m3_h` is that share, and `fan_total_m3_h` is the fan's whole flow; both take the 50–80 % of the fan factor. Such a fan is not counted as stirring the air inside (use `stir=True` to say it does), which errs on the warm side. Leave `fan_w` out (refused with the leak): that fan's motor warms nothing inside.

**A body in the stream.** Without `in_jet` the air round a body is still (or stirred by a `stir` fan) wherever the body stands. `in_jet={"charger": 12}` puts the body in the stream of this `Cooling`'s fan that blows through: the value is the cross-section of the stream where it passes the body, cm² (the fan's opening, or the duct). The air speed is v = Q / A with the flow Q of the option, at both ends of its range (the share of the fan's rating, `fan_pa` and the slits count). The body's convection becomes the larger of the natural and the forced one, a laminar flat plate, Nu = 0.664·Re^½·Pr^⅓ over the largest size of the body's box (the longest way is the lowest h, so the warm side), times the inside factor of the range end (as the natural term has it: parts standing in the way; the `stir` speed is a number of its own for each end). The air at the body stays the air inside, which errs warm for an intake jet that is cooler. The formula is for a laminar stream (Re under 5·10⁵, about 100 m/s over 80 mm): a smaller cross-section that makes it faster is refused. A body in `in_jet` of a `Cooling` with no fan that blows through (`stir` included), or one that is not a body of the scene, is refused; one that the state does not install is left out there. A body with a heatsink given as `sink["air"]` takes the K/W from [`sink_air`](#heat-through-touching) instead: the datasheet's value counts the stream.

**One heatsink, several ways of cooling.** `Body.sink["air"]` is one K/W for every option. `sink_air={"charger": 25}` (a number or `(lowest, highest)`) in a `Cooling` is the K/W to the air of that body's heatsink in this cooling only, over its own `sink["air"]` (which must be declared: a body or an ID without it is refused). Declare the still-air value in `Body.sink["air"]`, which every default option and `needed` use, and the value in a jet in `sink_air` of the options with a fan; datasheets give both. "The fan stopped" is then an option without `sink_air`.

The default options and `needed` keep all the slits of `vents`, and for their fan its `fan_pa`, `fan_w` and `fan_leak_cm2` (never `sink_air` or `in_jet`: they belong to the `Cooling` they are written in) (with `fan_pa` or `fan_w` the default fan is the declared one, with its `fan_m3_h`). A `fan_m3_h` row of `needed` also says `openings_pa`, what the fan of that size has to give. Openings only low or only high move no air in this calculation. A fan that blows through needs openings; one that only moves the air inside is `stir=True`. A power below 1 mW counts as zero.

Leave a mast, feet and wheels out of `bodies`: the answer doubts a convex hull much larger than the walls.

Wall thickness, outer area and height come from the walls; conductivity and emissivity from the material (`material_data={"thermal": {"conductivity_w_mk": 0.2, "emissivity": 0.9}}` for your own; a wall without them is `unknown`).

## Reading the answer

- `options`: one row per way of cooling, `as_built` first. `air_c` at typical and `air_peak_c` at peak load; `by_walls_w` and `by_air_w` share the typical heat (by the low end, then the high one); `over_at_typical` and `over_only_at_peak` name the bodies that may pass their `max_c`.
- `temperatures_c`: every body with `power_w` or `max_c`, one column per option, `[low, high]` at typical load. A body without power has the temperature of the air unless a declared path leads to it; a wall always.
- `problems`: the bodies not `within_limit` as built.
- `needed`: the reverse question, exact in the temperature of the air for bodies with `sink`; a row per load and way: `vents_cm2_each` (cm² low **and** high each) or `fan_m3_h` (through openings of 2 % each). `size` keeps the air under `air_limit_c` in the warmest room; `set_by` names the body that sets the limit. All three are pairs: by the kind end, then by the harsh one. `not_helped` are bodies over their limit even in air at room temperature, which the sizes leave out: lower their power or spread their heat (copper, a heatsink, contact with a wall). `too much`: beyond openings of a tenth of the outer area each, or 200 m³/h; `none`: no limit is left to keep; a fan of `0`: the openings it would blow through are enough by themselves.
- `air_peak_c` with `peak_min`: **only the walls take time to warm** (the mass of the bodies of `Enclosure.bodies`; without it, or without `peak_min`, the peak lasts for good and `notes` say so). The air and all inside follow the walls at once: at the start of the peak the air already takes what stays inside, then the walls warm from their steady state at the typical power towards that at the peak, as fast as they pass heat to the room. A body **with a mass** (`mass_g`, `fill` or `print_settings`) warms over the peak with its own heat capacity, from its own rise at typical load, in air taken at its peak bound from the start; bodies joined by `sink` are solved together. Without a mass its rise is taken in full (bodies between others that have one count as having none), and `notes` name it. The mass is that of the whole body: a chip on a heavy board (a [KiCad board](kicad.md#heat-of-a-board) with `power_w` of its own) or a winding in a motor warms faster than the whole, so give the hot part its own body and power, or leave the mass out. So the answer is never cooler than the same model solved in time with any heat capacity for the bodies inside, each apart (checked against such a network with the tool's own coefficients, not against measurements), and it can be much warmer: a heavy part that the air does warm and cool is not counted. A peak of no length still shows the step of the air over the wall.
- `time_constant`: minutes to 63 % of the rise, when every body inside has `mass_g`, `fill` or [`print_settings`](printing.md#print-settings-of-a-body) (the answer then has `mass_estimate`). Bodies joined by `sink` need none and are left out, so it takes at least that long. `air_peak_c` uses the walls' mass only.
- `no_power`: bought bodies that declare nothing. They are **not** known to be cold. `no_power_within` names the components of such a body where it stands for many, as a side of a [KiCad board](kicad.md#heat-of-a-board).

| `status` | Meaning |
|---|---|
| `within_limit` | the high end at peak load is under `max_c` |
| `exceeded` | even the low end at typical load is over, and the body touches nothing that `sink` does not name |
| `at_risk` | in between, also when only the peak is over; always for a body that touches another (within 0.5 mm) without a `sink` path instead of `exceeded`, because the heat it gives away that way is not counted (`notes` name it) |
| `unknown` | no `max_c`, no `power_w` in the whole model, or a wall without thermal data |

**What to try, in this order:** openings low and high (the higher apart the better); less power or the heat spread into a wall (declare the [path](#heat-through-touching)); a fan, last, or a larger housing when it must stay closed. A fan inside a closed housing only mixes the air: parts cool a little, the heat still leaves through the walls.

## Tolerances

The two ends of a range are two sets of assumptions, listed in `why_ranges`: room temperature, convection 0.85–1.6 of the textbook value outside and 0.8–1.55 inside, radiation from parts to walls, discharge coefficient 0.6–0.75, warm air mixed or collected at the top, a fan delivering 50–80 % of its rating, parts cooled by 75–100 % of their surface and 50–100 % of its radiation, the two ends of a `sink`, fins' area or the box's, the spot on a wall. `slot_mm`, `fan_pa`, `in_jet` and `sink` are compared with no measurement; a metal housing with heat led into it agrees within a few kelvin with a separate balance of three nodes, the tool on the warm side.

Compared with published measurements:

| Source | Case | Inside the range | Outside |
|---|---|---|---|
| [nVent Hoffman Spec-00488](https://www.nvent.com/sites/default/files/acquiadam_assets/2021-02/Spec-00488.pdf) | sealed, painted or non-metallic, 22–172 W/m², rise 4.9–31.8 K | four sizes from 0.15 to 1.2 m, 1.0–1.25 of the low end and 0.57–0.76 of the high end | one point 0.1 K below (the graph is read to ±0.5 K). The low end was fitted to this curve |
| Beckhoff PS2001-2405 and -2410 manuals, "Use in a tightly sealed enclosure" | sealed plastic, 3.3 and 5.3 l, 5.9–12.1 W, rise 12–27 K | all six with the back on a wall | with all sides open one is 0.2 K above the high end |
| NI, "Cooling NI Single-Board RIO Systems" (2012) | sealed plastic, 2.45 l, 8.3–20.2 W, air away from the board, rise 9.5–31 K | the upper half of the values | the lower ones are up to 3 K **below** the low end. 5 mm from the board the air is 22–47 K up: **at or above** the high end |
| [M. Misale, Electronics Cooling 1997](https://www.electronics-cooling.com/1997/09/a-practical-formula-for-air-cooled-boards-in-ventilated-enclosures/) | vented, 6–10 cm² low and high, 5–15 W, rise 15–43 K | all nine, 1.3–1.5 of the low end and 0.7–0.8 of the high end | |
| TI AN-2020, rule 1 | a board of 15.29 cm², 1 W, 40 K over the air | yes | |

**Openings and fans rest on one published source** (Misale; no fan was compared at all). A range is roughly ±30 % around its middle. It compares options well; it does not decide a margin of a few degrees. The rise of a body over the air is wider still.

## What it does not see

- No airflow simulation: one air temperature. At the top of a vented box and beside a hot board the air can be up to twice as warm over the room as the answer says: a battery or a sensor there is judged too kindly. No hot spots, no short circuit of air from an opening to the next one, no resistance of a crowded inside to the flow.
- A body's own rise comes from its surface alone (of its solid or its box, the smaller) and from the paths you declare: heat that goes into a board, a bracket or a wire without `sink` is not counted. Small hot bodies come out too hot.
- No sun, no wind, no altitude, no heat from outside, no condensation.
- Openings are what you declare; their place along the wall is not looked at.
- The walls are one layer of the thinnest-conducting material; a metal insert or heatsink through a wall is not seen. Spots of one wall share its area equally, however unequal their heat; the slit is taken as laminar (a fan can make it turbulent, which resists more).

The first print is measured: a thermometer inside at the typical load, then adjust the powers.
