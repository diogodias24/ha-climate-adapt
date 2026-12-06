# Changelog

All notable changes to this integration are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project uses date-based versions (`YYYY.M.D.N`).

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
