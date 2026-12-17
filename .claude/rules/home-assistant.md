---
description: Current Home Assistant patterns for new code, and how to treat the older ones still in use
paths:
  - "custom_components/climate_adapt/**/*.py"
---

# Home Assistant patterns

Based on the official quality scale: https://developers.home-assistant.io/docs/core/integration-quality-scale/
It is mandatory only for core integrations; here it is the target for new code. An API must exist in the minimum
version in `hacs.json`, not only in the version installed in `.venv`.

## New code

- **User actions report failure.** A button, switch, number or select that cannot do what was asked raises
  `ServiceValidationError` (the request is not valid now) or `HomeAssistantError` (it failed), with
  `translation_domain`, `translation_key` and an `exceptions` entry in `translations/en.json`. The control loop is
  different: it logs, records the skip and carries on.
- **Entities**: `_attr_has_entity_name = True`, `_attr_translation_key`, a stable `_attr_unique_id` and `device_info`.
  Set `_attr_entity_category` for settings (`CONFIG`) and for read-only internals (`DIAGNOSTIC`). Use device classes
  and units. Entities that only help debugging are disabled by default.
- **Entity properties only read** coordinator state. No I/O and no calculation that belongs in a decision.
- **Config flow**: every field has a label and a `data_description`. Use selectors. `unique_id` is the climate entity.
- **Exceptions**: catch the narrowest type. A broad `except Exception` is only for keeping the control loop alive, and
  must log with `_LOGGER.exception`. Never return silently.
- **Logging**: lazy `%s` arguments. An input that goes away is logged once, and once when it returns, not every tick.
- **Event loop**: `@callback` for handlers that do not await. Tasks belong to the entry
  (`entry.async_create_task`), and listeners go through `entry.async_on_unload`.

## Older patterns still in use

Follow what the file does today. Replace a pattern everywhere in its own change, never half of it along the way.

| Today | Target |
|---|---|
| `hass.data[DOMAIN][entry.entry_id]` in `__init__.py`, `diagnostics.py` and all platforms | `entry.runtime_data` with a typed `ClimateAdaptConfigEntry` alias |
| Coordinator created without `config_entry` | `super().__init__(..., config_entry=entry, ...)` |
| `AddEntitiesCallback` | `AddConfigEntryEntitiesCallback` |
| `@config_entries.HANDLERS.register(DOMAIN)` | `class ClimateAdaptConfigFlow(ConfigFlow, domain=DOMAIN)` |
| `_attr_icon` in code | `icons.json`, keyed by translation key |
| No `PARALLEL_UPDATES` | Set in every platform file: `0` for read-only coordinator platforms, chosen on purpose for those that act |
| Send Now reports errors only in a sensor and the log | Also raises, as above |
| No reconfigure step | `async_step_reconfigure`, see below |

Remove a row when its change lands.

**Reconfigure needs care.** The entry's `unique_id` is the climate entity, so `_abort_if_unique_id_mismatch` would
block the main use case. Refuse a climate entity another entry already uses, then pass the new `unique_id` and
`data_updates` to `async_update_reload_and_abort`. Saved state that describes the old unit (last direction, manual
hold) must not carry over to a new one.

Current developer docs use `probatio` schemas. Keep `voluptuous` while the minimum version needs it.
