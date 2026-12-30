# Entities

Each room entry creates the entities below. The names are the ones Home Assistant shows; the
text says what each one does.

## Switches

| Entity | What it does |
| --- | --- |
| Enabled | Master switch to enable or disable the whole climate control for this device. When off, no automatic adjustments are made, except by Morning Cooling if that is on. Switching it off or on ends a setpoint boost. Switching it off sends nothing: the unit keeps the last setpoint it was sent. |
| Mode | Auto mode (ON): the comfort temperature follows the outdoor running mean. Hybrid mode (OFF): the comfort temperature is the target you set. |
| Keep Climate On | When on, the automation never turns the AC off on its own; it only adjusts the temperature. Exception: while night coast or the evening cooling coast applies, a unit left in cool, dry or fan is turned off. |
| Dry Mode | When on, the automation switches the AC to dry mode instead of overcooling when the heat index is in-band but RH is at or above 65%. Exits back to cool below 60% RH. |
| Evening Cooling Coast | When on, night coast also starts in the afternoon or evening, before sunset, once the setting sun is low and the outside is cooler than the room. It only ever holds cooling back: it never applies while the unit is running heat or the room is under its comfort temperature (the comfort temperature with the Comfort offset applied). There, heat starts and stops as in the daytime and the Comfort offset applies. A room that has gone back over its comfort temperature by 0.3 K is on the cooling side again, so a room hovering at the line does not flip. Off: night coast starts at sunset only. |
| Coast Fan Step | When on, a coast that finds the unit cooling or drying runs the fan only for the Coast Fan Minutes and then turns the unit off, and a coast never starts the fan from off again in the same coast. Off: the unit goes from cool straight to off and stays off. Default on. |
| Night Coast | When on, the automation does not cool or dry on a night that is forecast to get colder than the comfort band, as long as the room temperature is under the ceiling. Fan and heat are unaffected. |
| Fresh Air Pause | When on, the unit is not restarted for a while after the fresh-air scene is activated, and a unit this integration is running is switched off once. A manual off is never fought. |
| Setpoint boost | When on (default), a heat or cool run that the room does not follow gets a setpoint sent to the unit that is further on, in 0.5 K steps, or 1.0 K for a unit that takes whole degrees only (higher for heat, lower for cool), up to Setpoint boost max. Off: the unit always gets the plain setpoint, and a boost in progress is brought back on the next decision tick. See "Setpoint boost" in how-it-works. |
| Morning Cooling | When on, in the morning window the unit starts fan or cooling at the morning cool start, also while the room is switched off in Climate Adapt. Never heats. Off by default. |

## Numbers

| Entity | What it does |
| --- | --- |
| Target Temperature | Your preferred temperature. This setting is only available when Hybrid mode is ON. In Auto mode, the comfort temperature follows the outdoor running mean. |
| Night Coast Ceiling | Room temperature at or above which night coast stands down and the normal ladder cools. |
| Night Coast Forecast Hours | How many hours ahead the hourly forecast minimum is read for night coast. |
| Night Coast Margin | Night coast applies only when the forecast minimum is this many degrees below the comfort band's low edge. 0 means any value below the edge. |
| Evening Cooling Coast Sun Elevation | The evening cooling coast starts, in the afternoon, once the setting sun is lower than this many degrees and the outside is cooler than the room by the outside gap. 0-30, default 10. Once it holds, it stays until the sun is 3 degrees higher than this. |
| Evening Cooling Coast Outside Gap | The evening cooling coast, and the outside-temperature stand-in when there is no forecast, need the outside to be at least this many kelvin cooler than the room. |
| Coast Fan Minutes | How long a coasting room runs the fan only, after the unit was cooling or drying, before the unit is turned off for the rest of the coast. 5-60, default 20. The unit is checked at each adaptation tick, so the fan can run up to one interval longer. |
| Input Recovery Hold | How long the first value an input reports after an outage may wait for a second report before it is used as it is (minutes). Default 60; 0 to 240 in steps of 5. 0 switches the hold off. See "The first value after an outage" in how-it-works. Saved across restarts. |
| Heat Dead-Zone | Heating starts only when the room is more than this many kelvin below the heat start edge (the comfort band's low edge unless Heat Start Below Comfort moves it). Default 0.4; the supported range is 0.3-0.5. 0 heats as soon as the room is under the edge. It does not apply while night coast is in its window (night, or the evening cooling coast, which never holds on the heating side, with a forecast colder than the band): heat then starts under the edge, and the empty-room widening does not apply to heat either. Cooling is not affected. |
| Heat Start Below Comfort | How far under the comfort temperature heating starts, in kelvin, before the heat dead-zone. Default 2.0, which is the band's low edge (heating as before); 1.0 to 3.0 in 0.5 steps. 1.0 with a comfort temperature of 21.0 starts heat under 20.0 in a night coast window and under 19.6 elsewhere with the default dead-zone. It moves only where heating starts: the band, the heat setpoint, cooling and night coast stay as they are, and it applies in a night coast window too. Heat never starts closer than 0.5 under the heat setpoint sent to the unit. Setting it sends nothing; the next tick decides. Saved across restarts and reloads; a saved value outside 1.0 to 3.0 is clamped, and an unreadable one is 2.0. The Comfort sensor shows it as `heat_start_below`. |
| Keep On Heat Margin | How far over the comfort temperature Keep Climate On holds a heating unit before turning it off, in kelvin. Default 0.0 (the unit is turned off as soon as the room is over the comfort temperature, as before); 0.0 to 1.5 in 0.1 steps. With a comfort temperature of 22.2 and 0.5 a heating unit is held up to 22.7 and turned off over it. It holds only a unit that is already heating; a unit in fan or dry is turned off as before. It never reaches the cooling start (at most 0.1 K under it, 0.7 K with the default band), has no effect while Keep Climate On is off, and does not apply to cooling. Night coast, the fresh-air pause and a manual override are as they were. Setting it sends nothing; the next tick decides. Saved across restarts and reloads; a saved value outside 0.0 to 1.5 is clamped, and an unreadable one is 0.0. The Comfort sensor shows it as `keep_on_heat_margin`, and the value in use as `keep_on_heat_margin_effective`. |
| Comfort offset | Shifts this room's comfort temperature, and with it the whole band, by this many kelvin (-3.0 to +3.0 in 0.5 steps, default 0). Positive is a warmer target (more heat), negative a cooler one (more cool). Lets an automation ask for a temporary warmer or cooler comfort target (pre-heat, tariff, surplus energy...). The comfort temperature never goes past 21.0-25.5 C because of it, and it is not applied while night coast or the evening cooling coast holds (night, or the evening with Night Coast on). The evening cooling coast never holds on the heating side, so the offset always applies there. Setting it sends nothing and is not a manual change: the next tick decides. Saved across restarts and reloads, like the other numbers; a saved value outside -3.0 to +3.0 is clamped, and an unreadable one is 0. The Comfort sensor's `comfort_offset` attribute shows the comfort temperature before it, the shift asked for, the shift applied, and why not (`clamped`, `coast` or `none`). |
| Setpoint boost max | The most the setpoint boost may move the setpoint that is sent to the unit, either way, in kelvin. 0 to 3.0 in 0.5 steps, default 2.0. 0 never boosts. The unit's own maximum (heat) or minimum (cool) temperature also limits it. It is rounded down to the unit's temperature step, so 0.5 does nothing on a unit that takes whole degrees only. Saved across restarts. Lowering it lowers the boost on the next decision tick. |
| Fresh Air Pause | After you open the room to fresh air (the fresh-air scene set in the options) the unit is not restarted for this many minutes. A new press restarts the clock, and turning the unit on by hand ends it. 15-480, default 60. |
| Morning Cool Start | Room temperature above which morning cooling starts in the morning window (22-28, default 24.3). Cooling starts at the lower of this and the normal comfort model's start. |

## Selects

| Entity | What it does |
| --- | --- |
| Coast Fan Speed | The fan speed for fan only while coasting, from the unit's own fan modes. Default low. Auto sends no signal on some IR-controlled units, so the fan step would do nothing there. The fan stage outside a coast stays on high. |
| HVAC Mode | Select which AC mode the integration uses. Cool: cooling only. Heat: heating only. Heat_cool: AC decides automatically. |

## Buttons

| Entity | What it does |
| --- | --- |
| Send Now | Send the current decision to the AC immediately, ignoring the adaptation interval. Debug aid: exactly what the next automatic tick would send. |

## Sensors

| Entity | What it does |
| --- | --- |
| Mode | Current operating mode (auto or hybrid). |
| Perceived Temperature | Information only: what the room feels like (temperature + humidity blended). No automation decision reads it; cooling and night coast use the room sensor's own temperature. |
| Button Activity | The last button pressed, with the values the action returned. |
| Recommended Temperature | The comfort temperature the comfort model is working around right now. |
| Effective Target | The setpoint the comfort model publishes for this room: the setpoint of its decision when it heats or cools, before any setpoint boost, otherwise the comfort temperature. While a boost is on, the number sent to the unit is different: it is the Comfort sensor's `unit_setpoint` attribute. |
| Comfort | What the comfort model decided for this room (off, heat, cool, fan or dry), with the comfort temperature, the band around it, the outside running mean and the reason. When the room is switched off in the integration this is a shadow decision and nothing is sent. See the attributes below. |
| Last Command | The last command the automation sent to the AC, with the time it was sent and the recent command history. |

## Binary sensors

| Entity | What it does |
| --- | --- |
| Input Stale | On when the control loop is not running because the room temperature input is stale, unavailable, missing, not numeric, or frozen (the same number for 4 hours). While this is on, no decision is being made and no command is being sent for this room. It stays off during the short hold on the first value after an outage; the attributes `recovery_pending`, `recovered_at` and `recovery_reason` say whether the room is waiting for a confirmed reading, since when, and why. |

## Comfort sensor attributes (selection)

| Attribute | What it holds |
| --- | --- |
| `comfort_offset` | `base_comfort_temperature` (before the offset), `requested` (the Comfort offset number), `applied` (the shift actually used) and `not_applied` (`none`, `clamped` or `coast`). |
| `heat_load` | `true` while the room is under sun load. |
| `heat_load_inputs` | `sun_on_window` (the entity id) and `state` (`on`, `off`, or `null` when unreadable); `null` when the room has no Sun on window entity. |
| `night_coast` | Night coast and the evening cooling coast: `active`, `night`, `dusk` (the evening cooling coast holds), `dusk_heating_side` (it would hold, but the unit is running heat or the room is under its comfort temperature, so it does not), `dusk_enabled`, `sun_elevation` and `outside_gap` (what dusk read), `dusk_sun_elevation` and `dusk_outside_gap` (the settings), the forecast (`forecast_min`, `forecast_source`, `forecast_hours`, `forecast_age_min`, ...), `ceiling`, `margin` and the coast fan step. |
