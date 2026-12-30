# Changelog

All notable changes to this integration are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project uses date-based versions (`YYYY.M.D.N`).

## 2026.12.30.2 - 2026-12-30

### Added

- **Keep On Heat Margin: Keep Climate On can hold a heating unit a little over the comfort temperature.** A new number on each room's device page, 0.0 to 1.5 K in 0.1 steps. Until now a heating unit that Keep Climate On held was turned off as soon as the room was over the comfort temperature, so the room stopped just above it, cooled, and the unit restarted from cold. With a comfort temperature of 22.2 and a margin of 0.5, the unit is now held at 22.3 to 22.7 and turned off over 22.7. The default, 0.0, changes nothing: every decision is the same as before, so nothing moves until you set it. The margin never reaches the cooling start (it is capped 0.1 K under it, 0.7 K with the default band), does nothing while Keep Climate On is off, and is heat only: a cooling unit is still turned off once the room is under the comfort temperature. Heat start, the dead-zone, the heat setpoint, the setpoint boost, night coast, the evening cooling coast, the fresh-air pause, a manual override and the direction guard do not move. It holds only a unit that is already heating: a unit in fan or dry after heat is turned off over the comfort temperature, exactly as with a margin of 0.0. The Comfort sensor shows the number as `keep_on_heat_margin` and the value in use as `keep_on_heat_margin_effective`. Saved across restarts and reloads.

## 2026.12.30.1 - 2026-12-30

### Changed

- **Dusk Coast is now the Evening Cooling Coast, and it only ever holds cooling back.** The afternoon and evening start of night coast no longer applies to a room that needs heat: when the unit is running heat, or the room is under its comfort temperature (the comfort temperature with the Comfort offset applied), the coast does not hold. There the Comfort offset applies, heat starts at the normal start under the normal heat dead-zone, the reason no longer says "Coasting", there is no coast fan step, and the coast's hysteresis memory is cleared. A room that has been on the heating side counts as on the cooling side again only once it is 0.3 K over its comfort temperature, so a room hovering at that line does not flip. On the cooling side, outside the evening window, with the switch off, and for night coast after sunset, every decision is as it was. The Comfort sensor's `night_coast` attribute gains `dusk_heating_side`, which is true while the coast would have held but the heating side kept it off.
- Renamed in the interface only: the switch, the Sun Elevation number and the Outside Gap number now read Evening Cooling Coast, Evening Cooling Coast Sun Elevation and Evening Cooling Coast Outside Gap, and the reason text says "evening cooling coast". Entity ids of existing rooms, unique ids, the saved settings, attribute names and options are unchanged, so a room keeps its switch position and numbers across the update. A new install derives its entity ids from the new names.

## 2026.12.19.1 - 2026-12-19

### Fixed

- **Phone offers: a room hovering at its heat start no longer sends a new offer every few minutes.** When the room's answer flipped between "heat" and "nothing" on consecutive checks, each flip cancelled the open offer to turn on and the next flip sent a new one, so one room could ask eight times in half an hour. An open offer to turn on is now kept until the room has stopped calling for it for 10 minutes in a row; if the answer returns before that, the count starts again. Leaving home, the unit being turned on by someone else, switching the room on in the integration, and a different mode being wanted still cancel the offer at once. Offers to turn off, the 3 hour snooze after No, quiet hours and the suppress entity are as they were.

## 2026.12.18.1 - 2026-12-18

### Fixed

- **Setpoint boost: a climate entity that cannot be reached ends the boost.** While the unit was `unavailable` or `unknown` (or the entity was missing), a heat or cool run that the room did not follow kept stepping up, and the first command after the unit came back carried all of those steps, up to the Setpoint boost max past the plain setpoint, although the unit had never had a chance to respond. A decision or an update that finds the unit missing, `unavailable` or `unknown` now ends the boost, and the Comfort sensor shows none. When the unit is back the first command carries the plain setpoint and the next step comes no sooner than 30 minutes later. Whether a command is sent to an `unavailable` unit, and the boost rules themselves, are as they were.

### Changed

- Documented: the Effective Target is the setpoint before any boost (the number sent is the Comfort sensor's `unit_setpoint`); Input Stale also turns on for a frozen or a missing room sensor; the setpoint boost is listed in the modes table and among the state lost at a restart; the module table lists `setpoint_boost.py` and `input_recovery.py`.

## 2026.12.17.4 - 2026-12-17

### Added

- **Heat Start Below Comfort: choose per room how far under the comfort temperature heating starts.** A new number on each room's device page, 1.0 to 3.0 K in 0.5 steps. The default, 2.0, starts heat at the band's low edge as before, so nothing changes until you set it. At 1.0 with a comfort temperature of 21.0, heat starts under 19.6 instead of 18.6 with the default 0.4 K heat dead-zone, and under 20.0 instead of 19.0 in a night or dusk coast window, where the dead-zone does not apply; either way it still runs to 20.5. The heat dead-zone and the empty-room widening are measured from the new start point. The band, the heat setpoint, cooling, night coast and the setpoint boost do not move. Heat never starts closer than 0.5 K under the heat setpoint sent to the unit. Saved across restarts and reloads.

### Changed

- **A coasting room with the unit off now says where heating starts**, at the end of its reason, for example "...; heating starts under 19.0 C". Coast never holds heating back; the reason used to read as if it did.
- With Heat Start Below Comfort under 2.0, the mild-weather early exit of a heat run is measured from the new start point, so a run is not stopped just after it starts.

## 2026.12.17.2 - 2026-12-17

### Fixed

- **A change made while the forecast is being read is no longer missed.** Reading the weather forecast can take several seconds. A room switched off or a unit changed by hand in that time was not noticed, and the command was still sent; a unit that had stopped could be started again in dry mode. The forecast is now read first, and the room, the unit and every check are read after it.
- **A room temperature sensor that has been removed blocks automatic commands**, like one that is unavailable. Send Now and a manual change in Hybrid still send on the last good reading, and the command is labelled as forced in the ledger.
- **Nothing is sent to a climate entity that has been removed.** That was already so for one that was gone before the decision started; it now also covers one that goes while the forecast is being read. Automatic decisions record the skip in the ledger.
- **A reading of `inf` or `nan` no longer counts as a number.** An infinite room temperature could start cooling or heating. It now blocks automatic commands like any other reading that is not a number.
- **Send Now and a manual change in Hybrid no longer choose dry mode from a humidity reading that is gone.**
- Send Now says "no room temperature yet" when the room has never had a reading.

## 2026.12.17.1 - 2026-12-17

### Fixed

- **Setpoint boost: the 30-minute window now slides.** The rise was measured from the first reading since the run started (or the last step) for as long as no step happened. A room that climbed 1 K early in a run and then stalled more than 1 K short of the setpoint kept that early climb on the books and was never boosted; it is now judged on the last 30 minutes. A step still restarts the window, and the 30-minute wait, the 1.0 K gap and the 0.3 K rise are as they were.
- **Setpoint boost: a room switched off in ClimateAdapt ends its boost.** The level stayed stored while the room was off, so switching it on again resumed the old run and stepped again at once. Switching the room off now ends the boost, and switching it on again starts from the plain setpoint. Switching on a room that is already on changes nothing. Switching off sends nothing, as before: the unit keeps the last setpoint it was sent.
- **Setpoint boost: a fresh-air pause ends the boost.** The pause turned the unit off but kept the level, so the first command after it was still boosted.

### Changed

- Documented: a unit whose temperature step is 1.0 is boosted in 1.0 K steps, and the Setpoint boost max is rounded down to its step.
- **With a room sensor that reports in coarse steps (0.5 K, for example) the boost now steps more often.** This follows from the sliding window: a room that is warming or cooling steadily can look flat for 30 minutes on such a sensor, and on a long climb the boost can reach the Setpoint boost max although the unit is doing its job. If the room overshoots, lower the Setpoint boost max or switch the boost off. Sensors that report in 0.1 K steps are not affected.
- Documented: Morning Cooling can run, and boost, a cooling run in a room that is switched off in ClimateAdapt.

## 2026.12.14.1 - 2026-12-14

### Fixed

- **The comfort offset is saved across a Home Assistant restart or a reload.** It was held in memory only, so every room's Comfort offset number was back at 0.0 after a restart. It is now saved with the room's other settings (the same store as Heat boost max and the rest) and read back before the first decision tick, so the first decision already uses it. With nothing saved it stays 0; a saved value outside -3.0 to +3.0 is clamped and one that cannot be read is 0.
- A saved Auto/Hybrid mode, HVAC mode, target temperature or on/off flag that is garbled (not one of the values the entity offers) now falls back to its default when it is read back instead of being taken as it is. The target temperature's limits (18-30 C) are shared between the number and the restore.

### Audit

Every runtime number, switch and select was checked for a restart or reload round trip. Only the comfort offset did not come back; the rest did and now have a test each.

## 2026.12.13.1 - 2026-12-13

### Added

- **Setpoint boost.** A split unit that reads closer to its own target at its own sensor than the room sensor does can modulate down while the room is still short of the target, and a one-way IR command cannot tell ClimateAdapt that it did. During a heat or cool run, when the room is still more than 1.0 K short of the setpoint and has moved less than 0.3 K towards it over the last 30 minutes, ClimateAdapt now sends a setpoint 0.5 K further on: higher on a heat run, lower on a cool run. It does so again every 30 minutes while the room does not respond, up to the Setpoint boost max number (default 2.0 K) and the unit's own `max_temp` (heat) or `min_temp` (cool). When the room is within 0.3 K of the setpoint the boost steps back towards it, 0.5 K per decision tick, never past the normal setpoint.
- Only the setpoint that is sent changes. The comfort temperature, the band, the target the sensors show and every other rule are as they were. The boost acts on a run that is already going and never starts one, so the night and dusk coast rules decide whether a run starts exactly as before; a heat or cool run inside a coast window is boosted like any other. It is never used for fan or dry, and never for a direction held by Keep Climate On.
- Setpoint boost switch per room (default on) and Setpoint boost max number per room (0 to 3.0 K in 0.5 steps, default 2.0), one of each for both directions, both saved across restarts. Switching it off, or lowering the number, brings the next decision tick to the new limit.
- The Comfort sensor says so in its reason ("heating to 21.0 C, unit set 22.0 C (+1.0 boost: room 18.9 C after 60 min)", "cooling to 23.5 C, unit set 22.5 C (-1.0 boost: ...)") and gains the attributes `setpoint_boost` (signed: positive on heat, negative on cool, 0 when there is none) and `unit_setpoint`. With no boost the reason is as it was.
- The boost is not saved: after a Home Assistant restart or a reload a run that is still going starts again from 0 and works its way up again.

### Changed

- The command ledger and the log record the setpoint that was sent. The effective target the sensors publish stays the heat setpoint without the boost.
- A change to the unit that ClimateAdapt did not make, or a mode change, ends the boost together with the run (the existing manual-change rules are unchanged).

## 2026.12.06.1 - 2026-12-06

### Added

- **Input recovery hold.** The first value an input reports after an outage is now unconfirmed. A wireless sensor that drops out and rejoins can republish the last value it cached, with a fresh report time, and every age check passes it. An input (room temperature, room humidity, outside temperature, outside humidity) that comes back after being unavailable, unknown or missing, or after being silent for longer than its stale window, is held until the sensor sends a second report (the value may be equal) or the maximum hold runs out. After the maximum hold the value is used as it is.
- While the room temperature is unconfirmed the room sends no new command and the unit is left as it is. The Comfort sensor says "waiting for confirmed reading after outage (Xm)", the command ledger records a `skip_recovering` row, and the Input Stale binary sensor gains the attributes `recovery_pending`, `recovered_at` and `recovery_reason`. The binary sensor stays `off` and no Repairs issue is raised: the hold is short and expected, not a fault. The reason is `first value after outage`, or `identical to pre-outage value` when the first value equals the one from before the outage (a label only; the hold is the same).
- While an outside temperature or humidity is unconfirmed, the room uses exactly what it uses when that input is unavailable (the forecast, or the running mean). The room loop is not blocked by it.
- Input Recovery Hold number per room: 60 minutes by default, 0 to 240 in steps of 5. 0 switches the hold off and restores the earlier behaviour. The setting is saved across restarts.
- An outage is seen from state events, so it is found even when no tick ran during it. It is also saved, so a restart in the middle of an outage still knows the input was out. A restart on its own, with healthy inputs, adds no delay. An outage that happened while Home Assistant itself was down and was never recorded cannot be seen.
- A flapping sensor cannot be held for ever: the maximum hold is counted from the first unconfirmed value of a run of holds.
- Diagnostics show the hold setting and the recovery state of each input.

### Changed

- Only ClimateAdapt's own automatic commands wait for confirmation. A command you send, an offer you accept, the fresh-air press and Send Now still act (Send Now is labelled "forced on unconfirmed reading after outage" in the ledger), and the Auto switch still works.

## 2026.11.30.2 - 2026-11-30

### Breaking changes

- **Dusk coast no longer reads a power sensor, and sun load needs the new Sun on window input.** ClimateAdapt now reads only temperature, humidity, the time and the sun's position. Anything else is decided in your own automations and passed in through the Comfort offset number and the Sun on window input (see Inputs in the README).
- Removed: the PV power sensor, the sun-load window blind and the sun-load PV threshold options, and the Dusk Coast PV number (dusk no longer starts when solar PV power is low).
- A room that had sun load through the removed options has none after the upgrade until a Sun on window entity is chosen under Configure. A room that went into dusk on low power with the sun still high now waits for the sun elevation.

### Added

- Sun on window option per room: a `binary_sensor` or `input_boolean` that is `on` while sun shines on the room's window. While it is on, the room skips the fan stage and cools at the cooling trigger, as sun load did before. `off`, unavailable, unknown or not set means no sun load. The Comfort sensor's `heat_load_inputs` attribute is now `{sun_on_window, state}`.
- Comfort offset number per room (-3.0 to +3.0 K, step 0.5, default 0). It lets an automation ask for a temporary warmer or cooler comfort target (pre-heat, tariff, surplus energy...): a signed shift of the comfort temperature, so every band edge moves with it. Positive heats more, negative cools more. It is applied after the morning cooling start, never takes the comfort temperature past 21.0-25.5 C, and is not applied while night or dusk coast holds. Setting it sends nothing and is not a manual change. It is kept in memory only, so a restart or a reload returns the room to 0. The Comfort sensor shows it in a `comfort_offset` attribute (`base_comfort_temperature`, `requested`, `applied`, `not_applied`), and diagnostics list it under `modes`.

### Changed

- Dusk holds when the sun is above the horizon and setting, its elevation is under the Dusk Coast Sun Elevation (default 10 degrees), and the outside is cooler than the room by the Dusk Coast Outside Gap (default 2.0 K). Once it holds, it stays until the sun is 3 degrees higher or the gap is 1.0 K smaller. The dusk reason and the `night_coast` attribute no longer carry a power reading or limit.
- The config entry moves to version 1.2. On the first load, the removed options are dropped from the entry's data and options and the log says so once (a warning naming them). Nothing has to be repaired; an entry without them is moved silently. A stored dusk power limit is ignored and dropped at the next save.

### Removed

- The pre-release build 2026.11.30.1 had the Comfort offset number under another name and a unique_id ending in `_boost`, and the dusk power-limit number is gone. Setup now removes the registry entries of both before the platforms load, so no orphan entity is left behind. Only this integration's number entries of the room's own config entry are touched, and a second setup finds nothing.

## 2026.11.30.1 - 2026-11-30

Pre-release build of the number above under an earlier name; replaced by 2026.11.30.2.

## 2026.11.29.1 - 2026-11-29

### Fixed

- Night and dusk coast no longer hold heating back. In a coast window (night or dusk, with the forecast colder than the comfort band's low edge) neither the heat dead-zone nor the empty-room widening applies, so heat starts as soon as the room is under the band's low edge, empty or not: a dip there does not recover on its own. An empty room on a cold night or at dusk therefore starts heat 1.0 K sooner than by day. By day, with Night Coast off, or without a forecast colder than the band, the dead-zone works as before.
- A room under the band's low edge is never reported as coasting: no "Coasting" reason, and the coast fan step and ceiling latches are not set. The Comfort sensor's `heat_starts_below` and phone offers use the same heat start as the ladder.

## 2026.11.24.1 - 2026-11-24

### Changed

- The weather entity, the PV power sensor and the sun-load window blind are now options of each room (setup and Configure), with a sun-load PV threshold (default 1.0 kW). They were fixed entity ids in the code before.
- A room without a weather entity runs night coast on the outside-temperature stand-in, without trying to read a forecast or logging a warning. Without a PV sensor, dusk goes by the sun elevation only. A room has sun load only when both its PV sensor and its blind are set.
- The staleness option text names battery Zigbee devices as the slow reporters.

### Upgrading

Existing rooms load unchanged and need no migration step. Until the new options are set, a room has no sun load, reads no forecast and judges dusk by the sun elevation alone. To keep the earlier behaviour, open Configure on each room and set the weather entity and PV power sensor, plus the blind on any room that had sun load.

### Added

- `docs/entities.md`: what each entity does.
- A shorter README with a quick start. The entity and integration requirements (what each entity must provide, units, forecast type, blind states, the Companion app and person/device tracker for offers) are in `docs/requirements.md`, and the full option list is in `docs/configuration.md`. Home Assistant must use the Metric unit system (°C).

## 2026.11.17.2 - initial public release

First public release of ClimateAdapt, an adaptive-comfort climate controller for Home Assistant.

- Adaptive comfort temperature from the outside running mean (Auto) or your own target (Hybrid), with a comfort band around it.
- One decision ladder per room: heat, fan first, cool, dry or off, with a heat/cool dwell so a unit never flip-flops.
- Humidity-aware dry mode (dew point, with hysteresis), opt-in per room.
- Shadow mode: with a room's Enabled switch off, the decision is published and nothing is sent.
- Optional motion sensor: the start edges move out while the room is empty, and an arrival is evaluated at once.
- Night coast: no cooling or drying on a night forecast to get colder than the comfort band, with a coast fan step (cool, then a short fan run, then off).
- Fresh-air pause and optional morning cooling.
- Manual and external changes to the AC pause the loop for a cooldown; the pause survives a Home Assistant restart.
- Actionable phone offers to turn the AC on or off in a room you switched off, with quiet hours and an optional suppress entity.
- Input safety: stale, implausible or frozen room readings block control instead of being acted on; outside readings that are stale or implausible are treated as absent.
- Command ledger, comfort sensor attributes and diagnostics that explain every decision.
