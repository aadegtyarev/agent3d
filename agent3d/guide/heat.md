# heat: how warm does it get inside

[Guide](../project-guide.md) · [model3d.py](model3d.md)

The steady heat balance of a housing: the temperature of the air inside and of each hot body, as built and with other ways of cooling. Every temperature is a range.

```sh
uv run agent3d heat                    # the only state
uv run agent3d heat --state closed     # one of several
```

## Declaring the housing and the heat

The heat is a property of a body; the housing is a property of the scene.

```python
chip = Body(material="pcb_fr4", made="bought", power_w=(2.5, 6), max_c=70)
cell = Body(material="pouch_cell", made="bought", max_c=45)
housing = Enclosure(bodies=("box", "lid"), ambient_c=(18, 30),
                    vents=Cooling(low_cm2=4, high_cm2=4, height_mm=35),
                    options={"bigger": Cooling(low_cm2=12, high_cm2=12),
                             "sealed_with_fan_inside": Cooling(stir=True)})
scene = Scene(MODEL, instances, heat=housing)
```

| Field of `Body` | Meaning |
|---|---|
| `power_w` | heat given off, W: a number, or `(typical, peak)`. `0` says the body is cold |
| `max_c` | the highest temperature it may reach, °C (datasheet, or the softening of a plastic) |

| Field of `Enclosure` | Meaning |
|---|---|
| `bodies` | the IDs of the walls. Every other body whose centre is inside their convex hull heats their air |
| `ambient_c` | `(lowest, highest)` temperature around; default `(20, 30)` |
| `vents` | the openings and fan **as built**; left out: closed. Openings are not looked for in the geometry |
| `options` | name → `Cooling` to compare with; left out: `fan_inside` (closed), openings of 2 % of the outer area low and high, a fan of 5 m³/h through such openings |
| `covered` | sides that give off no heat: `("-Z",)` (default, stands on a table), `()` for a thing on wheels or legs |
| `max_air_c` | a limit for the air itself |

`Cooling(low_cm2, high_cm2, height_mm, fan_m3_h, stir)`: the **open** area of the openings low and high (holes, not the grille around them); `height_mm` from the low ones up to the high ones (default 0.8 of the height); `fan_m3_h` the free-air rating of a fan that blows through; `stir` a fan that only moves the air inside. Openings only low or only high move no air in this calculation. A fan gives off heat too: give its body `power_w`.

Wall thickness, outer area and height come from the walls; conductivity and emissivity from the material (`material_data={"thermal": {"conductivity_w_mk": 0.2, "emissivity": 0.9}}` for your own; a wall without them is `unknown`).

## Reading the answer

- `options`: one row per way of cooling, `as_built` first. `air_c` at typical and `air_peak_c` at peak load; `by_walls_w` and `by_air_w` share the typical heat (by the low end, then the high one); `over_at_typical` and `over_only_at_peak` name the bodies that may pass their `max_c`.
- `temperatures_c`: every body with `power_w` or `max_c`, one column per option, `[low, high]` at typical load. A body without power has the temperature of the air; a wall too.
- `problems`: the bodies not `within_limit` as built.
- `needed`: the reverse question, per load: how many cm² of openings low **and** high each, or what fan, keeps the air cool enough in the warmest room. Two numbers: by the kind end and by the harsh one. `not_helped_by_air` are the bodies over their limit even in air at room temperature: lower their power or spread their heat (copper, a heatsink, contact with a wall); the numbers leave them out. `too much`: beyond openings of a tenth of the outer area each, or 200 m³/h.
- `time_constant`: minutes to 63 % of the rise, when every body inside has `mass_g` or `fill`. A peak much shorter than that does not reach the peak column.
- `no_power`: bought bodies that declare nothing. They are **not** known to be cold.

| `status` | Meaning |
|---|---|
| `within_limit` | the high end at peak load is under `max_c` |
| `exceeded` | even the low end at typical load is over |
| `at_risk` | in between, also when only the peak is over |
| `unknown` | no `max_c`, no `power_w` in the whole model, or a wall without thermal data |

**What to try, in this order:** openings low and high (the higher apart the better); less power or the heat spread into a wall; a fan, last, or a larger housing when it must stay closed. A fan inside a closed housing only mixes the air: parts cool a little, the heat still leaves through the walls.

## Tolerances

The two ends of a range are two sets of assumptions, listed in `why_ranges`: room temperature, convection 0.85–1.6 of the textbook value outside and 0.8–1.55 inside, radiation from parts to walls, discharge coefficient 0.6–0.75, warm air mixed or collected at the top, a fan delivering 50–80 % of its rating, parts cooled by 75–100 % of their surface.

Compared with published measurements:

| Source | Case | Result |
|---|---|---|
| [nVent Hoffman Spec-00488](https://www.nvent.com/sites/default/files/acquiadam_assets/2021-02/Spec-00488.pdf), sealed enclosures, painted or non-metallic, 22–172 W/m² | air rise 4.9–31.8 K | inside the range for four sizes from 0.15 m to 1.2 m, one point 0.1 K outside (the graph is read to ±0.5 K); the published value is 1.0–1.25 of the low end and 0.57–0.76 of the high end |
| [M. Misale, Electronics Cooling 1997](https://www.electronics-cooling.com/1997/09/a-practical-formula-for-air-cooled-boards-in-ventilated-enclosures/), vented box, 6–10 cm² low and high, 5–15 W | air rise 15–43 K | all nine points inside; 1.3–1.5 of the low end, 0.7–0.8 of the high end |

So a range is roughly ±30 % around its middle. It compares options well; it does not decide a margin of a few degrees. The rise of a body over the air is wider still and was compared with no published measurement.

## What it does not see

- No airflow simulation: one air temperature, no hot spots, no short circuit of air from an opening to the next one, no resistance of a crowded inside to the flow.
- A body's own rise comes from its surface alone, its box or solid: heat that goes into a board, a bracket, a wall or a heatsink is not counted (bodies touching a wall are named in `notes`). Small hot bodies come out too hot.
- No sun, no wind, no altitude, no heat from outside, no condensation.
- Openings are what you declare; their place along the wall is not looked at.
- The walls are one layer of the thinnest-conducting material; a metal insert or heatsink through a wall is not seen.

The first print is measured: a thermometer inside at the typical load, then adjust the powers.
