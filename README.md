# ClimateAdapt

[![Tests](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/test.yml/badge.svg)](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/test.yml)
[![Hassfest](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/hassfest.yml/badge.svg)](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/hassfest.yml)
[![HACS](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/hacs.yml/badge.svg)](https://github.com/diogodias24/ha-climate-adapt/actions/workflows/hacs.yml)

ClimateAdapt keeps a room comfortable by steering the air conditioner or heat pump you already
have in Home Assistant. Every few minutes it looks at the room's temperature and humidity and at
the weather outside, picks one action (**heat, fan, cool, dry or off**) and tells you why. The
comfort temperature follows the weather, so you do not set a thermostat by hand. A new room
starts in shadow mode: it shows what it *would* do and sends nothing to the unit until you say so.

## Quick start

1. **Install.** In the Home Assistant **Marketplace** (HACS on versions before 2026.11), add the
   custom repository `https://github.com/diogodias24/ha-climate-adapt` as an **Integration**,
   install **ClimateAdapt** and restart Home Assistant. Details are under [Installation](#installation).
2. **Add a room.** Go to **Settings -> Devices & Services -> Add Integration -> Climate Adapt**.
   Give the room a name (it has a default), then pick the air conditioner (`climate`), the room temperature sensor and the room humidity sensor.
   On the next page you can leave everything as it is and submit.
3. **Watch it.** The room starts in **shadow mode**. On the room's device page, open the **Comfort** sensor: its state is
   the action ClimateAdapt would take, and its attributes give the reason in plain words.
4. **Let it drive.** When you like what you see, switch **Enabled** on for that room (also on its device page).

Add more rooms the same way, one entry per room.

## Requirements

- [ ] Home Assistant 2026.2.0 or newer.
- [ ] A `climate` entity for the unit (a split AC, heat pump or IR-controlled unit).
- [ ] A temperature sensor and a humidity sensor in the room, and Home Assistant set to the Metric
  unit system (°C).
- [ ] Optional but useful: an outside temperature sensor, a motion sensor, a weather entity with
  an hourly forecast, and the Home Assistant app on your phone for offers.

What each entity must provide, and the Home Assistant integrations used, are listed in
[docs/requirements.md](docs/requirements.md).

## Installation

**Marketplace or HACS (custom repository)**

1. In the Home Assistant **Marketplace** (in **HACS** on versions before 2026.11), open the menu
   and choose **Custom repositories**.
2. Add `https://github.com/diogodias24/ha-climate-adapt` with category **Integration**.
3. Install **ClimateAdapt** and restart Home Assistant.
4. Go to **Settings -> Devices & Services -> Add Integration -> Climate Adapt**.

**Manual**

Copy the `custom_components/climate_adapt` folder of this repository into the `custom_components`
folder of your Home Assistant configuration, restart Home Assistant, and add the integration as above.

## Inputs

ClimateAdapt reads temperature (room, outside and the hourly forecast), humidity, the time and the
sun's position. Nothing else. Anything else that should change what a room does is decided outside
the integration, in your own automations, and passed in through two plain inputs:

- **Comfort offset** (a number entity per room, -3.0 to +3.0 K): ask for a temporary warmer or
  cooler comfort target, for example for pre-heating, a cheap tariff or surplus energy.
- **Sun on window** (an option per room): a `binary_sensor` or `input_boolean` that is `on` while
  sun shines on the room's window. While it is on, the room skips the fan stage and cools at once.

An automation that raises the Office's comfort target while there is surplus energy (the sensor
and the thresholds are examples). The offset is saved with the room and survives a restart, so the
automation also re-checks it when Home Assistant starts, in case the surplus ended meanwhile:

```yaml
alias: "Office: warmer comfort target on surplus energy"
mode: restart
triggers:
  - trigger: numeric_state
    entity_id: sensor.grid_export_power
    above: 1500
    for: "00:10:00"
    id: surplus
  - trigger: numeric_state
    entity_id: sensor.grid_export_power
    below: 500
    for: "00:10:00"
    id: no_surplus
  - trigger: homeassistant
    event: start
    id: start
conditions: []
actions:
  - action: number.set_value
    target:
      entity_id: number.office_comfort_offset
    data:
      value: >-
        {{ 1.0 if trigger.id == 'surplus'
           or (trigger.id == 'start' and states('sensor.grid_export_power') | float(0) > 1500)
           else 0 }}
```

A Sun on window entity for a west-facing window, made as a **Template** binary sensor helper
(**Settings -> Devices & Services -> Helpers -> Create helper -> Template -> Binary sensor**) with
this state template, then chosen as the room's **Sun on window** under Configure:

```jinja
{{ is_state('sun.sun', 'above_horizon')
   and state_attr('sun.sun', 'elevation') | float(0) > 5
   and 200 <= state_attr('sun.sun', 'azimuth') | float(0) <= 290
   and not is_state('cover.office_window', 'closed') }}
```

The same as YAML, if you keep templates in `configuration.yaml`:

```yaml
template:
  - binary_sensor:
      - name: "Office sun on window"
        state: >-
          {{ is_state('sun.sun', 'above_horizon')
             and state_attr('sun.sun', 'elevation') | float(0) > 5
             and 200 <= state_attr('sun.sun', 'azimuth') | float(0) <= 290
             and not is_state('cover.office_window', 'closed') }}
```

### Upgrading from 2026.11.30.1 or earlier

- The room options for an outside power sensor, a window cover and a power threshold are gone.
  They are removed from each room the first time 2026.11.30.2 loads it, and the log says so once.
  To keep sun load, build a Sun on window entity from the same signals (as above) and choose it
  under **Configure -> Sun on window**.
- The **Dusk Coast** power-limit number is gone, and dusk no longer reads any power sensor: it
  holds once the setting sun is under the **Evening Cooling Coast Sun Elevation** (then called
  Dusk Coast Sun Elevation) and the outside is cooler than the room by the **Evening Cooling Coast
  Outside Gap**. The old number disappears from Home Assistant by
  itself.

## When a sensor comes back after an outage

A wireless sensor that drops out and rejoins can republish the value it cached before it left, with
a fresh report time. ClimateAdapt does not trust that first value. Until the sensor sends a second
report, or the **Input Recovery Hold** runs out (default 60 minutes, 0 to 240, 0 is off), the room
sends no new command and leaves the unit as it is. The Comfort sensor says it is waiting for a
confirmed reading; the Input Stale binary sensor stays off and shows `recovery_pending`,
`recovered_at` and `recovery_reason`. An outside input in this state is handled like an unavailable
one (forecast or running mean). Your own commands, offers you accept and Send Now are never held.
Details: [docs/how-it-works.md](docs/how-it-works.md).

## Settings most people change

Open the room under **Settings -> Devices & Services -> Climate Adapt -> Configure**.

| Setting | Why you might set it |
| --- | --- |
| Outside temperature / humidity sensor | Lets the comfort temperature follow the weather and lets the fan help when the outside air is cooler. |
| Sensor staleness limit | Set it from how often your room sensor really reports (default 90 min). Control pauses when the reading is older. |
| Motion sensor (and switch on **Enable motion**) | The unit starts later when the room has been empty for a while. |
| Weather entity | Lets night coast read the hourly forecast. Night coast keeps the unit off on a night that will cool by itself. |
| Heat Start Below Comfort (number on the room's device page) | How far under the comfort temperature heating starts. Default 2.0 (the band's low edge); 1.0 starts heat sooner and keeps the room warmer, 3.0 later. Nothing else changes. |
| Keep On Heat Margin (number on the room's device page) | With Keep Climate On, how far over the comfort temperature a heating unit is held before it is turned off. Default 0.0 (turned off as soon as the room is over it); up to 1.5, never reaching the cooling start. Holds only a unit that is already heating; heat only. Keeps the room from stopping just over the target and cooling off. |
| Phone offers | Asks on your phone ("turn the AC on?") instead of acting alone. Quiet hours keep it silent at night. Offers are only made while the room is in shadow mode (Enabled off). |

Every option, with ranges and defaults, is in [docs/configuration.md](docs/configuration.md).

## Setpoint boost

A split unit controlled over IR can read closer to its own target at its own sensor than the room sensor does, so it modulates down while the room is still short of the target. When a heat or cool run is not getting the room anywhere (more than 1.0 K short of the setpoint and moved less than 0.3 K towards it in the last 30 minutes), ClimateAdapt sends a setpoint 0.5 K further on, higher for heat and lower for cool, and again every 30 minutes, up to a limit. A unit that takes whole degrees only is moved 1.0 K at a time. When the room gets within 0.3 K of the target, the boost steps back towards it.

- **Setpoint boost** (switch per room, default on) turns it on or off, for heat and cool together.
- **Setpoint boost max** (number per room, 0 to 3.0 K in 0.5 steps, default 2.0) is the most it may move the sent setpoint, either way. 0 never boosts. The unit's own maximum (heat) or minimum (cool) temperature also limits it, and it is rounded down to the unit's temperature step.
- The comfort temperature, the band and the target shown by the sensors do not change; only the setpoint sent to the unit does. The Comfort sensor's reason says when the unit is set off the target ("heating to 21.0 C, unit set 22.0 C (+1.0 boost: ...)", "cooling to 23.5 C, unit set 22.5 C (-1.0 boost: ...)") and its `setpoint_boost` (signed) and `unit_setpoint` attributes show the boost and the number sent.
- It only acts on a heat or cool run that is already going, in a coast window too: the coast still decides whether a run starts. It is never used for fan or dry.
- The boost is not saved. After a Home Assistant restart or a reload, a run that is still going starts again from no boost and steps up again, 30 minutes per step.

Details: [docs/how-it-works.md](docs/how-it-works.md#setpoint-boost).

## What you see

Each room has a comfort sensor whose state is the chosen action (`off`, `heat`, `cool`, `fan` or
`dry`). Its attributes carry the comfort temperature, the readings used and the reason. Even with a
room switched off, the sensor shows what the integration would do. The other entities (switches
such as Enabled, Mode and Night Coast, targets, a Send Now button and an "input stale" binary
sensor) are listed in [docs/entities.md](docs/entities.md). How the decisions are made is explained
in [docs/how-it-works.md](docs/how-it-works.md).

## Limitations

- The comfort temperature comes from a standard model for people in general (ASHRAE 55), not from
  your own preference. Hybrid mode (the Mode switch set to off) lets you set the target yourself.
- The integration does not learn your preferences from manual changes; it only pauses for the cooldown.
- On a one-way IR unit the unit's mode is the last one commanded, not a reading of the unit.
- Fan mode on a split unit only moves the room's own air. If the fan does not lower the room
  temperature, cooling takes over; opening a window is what really cools a room.
- The sun entity is always `sun.sun`. If it is missing, or a configured Sun on window entity
  does not exist or is unreadable, the rule that reads it does not apply and the normal ladder runs
  unchanged. A missing or unreadable weather entity makes night coast use the outside
  temperature instead of a forecast.
- Quiet hours and the suppress entity only gate phone offers. They do not affect climate control.

## Development

```bash
pip install -r requirements_dev.txt
make check   # ruff, mypy, bandit
make test    # pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Support

Questions and bug reports: <https://github.com/diogodias24/ha-climate-adapt/issues>. If you attach
diagnostics or logs, remove anything you do not want to share first.

## Licence

ClimateAdapt is licensed under the **Apache License, Version 2.0** (SPDX identifier
`Apache-2.0`). See [LICENSE](LICENSE) and [NOTICE](NOTICE). Redistributions must keep the
copyright notice and the NOTICE file.

Copyright 2026 diogodias24

## Notices

No third-party code or data is bundled or vendored in this repository. The tests use synthetic,
generated data only. The comfort model follows the published ASHRAE 55 adaptive comfort equation,
and the perceived temperature uses the published NWS Rothfusz heat-index regression. Both are public
formulas, implemented here from their descriptions. The [NOTICE](NOTICE) file lists this.
