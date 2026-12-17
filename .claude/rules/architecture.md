---
description: Module boundaries and control-loop invariants of the integration
paths:
  - "custom_components/climate_adapt/**/*.py"
---

# Architecture

## Pure logic stays pure

These modules import nothing from `homeassistant`. Values and the previous state go in, a result and
the next state come out. Keep it that way:

`comfort.py`, `decision.py`, `direction_lock.py`, `factors.py`, `heat_load.py`, `input_recovery.py`,
`night_coast.py`, `occupancy.py`, `outcome.py`, `setpoint_boost.py`

- New decision logic goes in one of them, not in `coordinator.py`.
- Pass `now` in. Do not read the clock inside them.
- `coordinator.py` is already over 5000 lines. It owns gates, input checks, manual holds, sending and
  storage. Add only wiring there.
- `sensor.py`, `switch.py`, `number.py`, `select.py`, `button.py` and `binary_sensor.py` publish or set
  coordinator state. They do not decide.

## Invariants

- **Few inputs on purpose.** Decisions read temperature, humidity, time and the sun. Anything else (power, tariff,
  blinds) is decided in the user's own automations and comes in through Comfort offset or Sun on window.
- **Inputs.** Missing, `unavailable`, `unknown`, stale, implausible and frozen are distinct from a real
  value. `0.0` is a real temperature. An unusable room temperature blocks control; an unusable optional
  input counts as absent and must not bring a command forward.
- **The first value after an outage is unconfirmed.** Automatic commands wait for a second report or the maximum
  hold (`input_recovery.py`).
- **The sent setpoint can differ from the target.** Setpoint boost changes only what is sent. The ledger records
  the sent value; the band, the published target and run verification use the plain one. See
  `docs/adr/0001-setpoint-boost-sent-setpoint.md`.
- **Enabled off is shadow mode.** The decision is published, nothing is sent. The documented exceptions
  are morning cooling and an accepted phone offer.
- **Manual changes are attributed by context only**, never by comparing values. Every command goes out
  with a context from `_new_command_context`.
- **Heat and cool are guarded by the direction lock.** Off, fan and dry are not directions and must not
  reset or bypass it.
- **Every send or skip is recorded** in the command ledger with a plain-sentence reason.
- **An options save does not reload the entry.** `update_listener` copies values onto the running
  coordinator; a reload would restart the startup gate.
- **Storage is backward compatible.** Read stored keys defensively and drop implausible values. Keep
  unknown old keys. Changing the shape needs a `STORAGE_VERSION` bump and a migration test.
- **Retired options are migrated** in `async_migrate_entry` with a `MINOR_VERSION` bump, and orphaned registry
  entries are removed at setup.
- Listeners and timers are released on unload.

## Decision records

A choice that is hard to reverse, or that looks wrong without its reason, gets a short `docs/adr/NNNN-<title>.md`:
context, decision, consequences. Read the existing ones before changing what they cover.

## Style

Home Assistant APIs and entity patterns are in `home-assistant.md`.

- Each file starts with `# SPDX-License-Identifier: Apache-2.0`, a docstring, then
  `from __future__ import annotations`.
- Full type hints. Imports used only for typing go under `if TYPE_CHECKING:`.
- Ruff settings are in `pyproject.toml` (100 columns). Fix a finding rather than adding `noqa`.
- Comments say why, not what. Thresholds are named constants with their unit in the name or comment.
- Timezone-aware datetimes only.
- No blocking I/O on the event loop. No new runtime requirements in `manifest.json` without asking.
