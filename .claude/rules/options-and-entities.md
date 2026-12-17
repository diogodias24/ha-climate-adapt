---
description: Files that must change together when an option, entity or user-facing text changes
paths:
  - "custom_components/climate_adapt/config_flow.py"
  - "custom_components/climate_adapt/const.py"
  - "custom_components/climate_adapt/{binary_sensor,button,number,select,sensor,switch}.py"
  - "custom_components/climate_adapt/translations/*.json"
---

# Options, entities and translations

## Adding or changing an option

1. `const.py`: `CONF_*` key, `DEFAULT_*`, and limits.
2. `coordinator.py`: one `OptionSpec` row in `OPTION_SPECS`. This is the only place an option is
   resolved. Precedence is options, then data, then default, for every key.
3. `config_flow.py`: the field, prefilled from the resolved value, including the fallback to `data`.
4. `translations/en.json`: label and description under `options` (and `config` if it is in setup).
5. `__init__.py` `update_listener`: only if the value drives a timer or a listener.
6. Tests: the option takes effect without a reload, and clearing an optional field clears it.
7. Docs: `docs/configuration.md` (options), `docs/entities.md` (entities), `docs/how-it-works.md` (behaviour), and
   `README.md` if most users would change it. Name, default and range must match the code.

Removing an option: add its key to `RETIRED_OPTION_KEYS` and migrate the entry.

## Entities

- Every runtime number, switch and select is saved, and restored before the first decision. Out-of-range stored
  values are clamped, unreadable ones fall back to the default. Add a new one to `tests/test_tunables_restore.py`.
- Never change an existing `unique_id`: it orphans users' entities and history. If it is unavoidable, migrate the
  entity registry. Renaming a translation key means renaming it in the code and every translation file together.
- New entities need a name in `translations/en.json` under `entity`. Category, icon and device class: see
  `home-assistant.md`.
- Entity states are limited to 255 characters. Put long text in an attribute.
- Repairs issues need an entry under `issues`, and must be cleared on recovery and on unload.

Home Assistant 2026.10+ types `data_schema` as `probatio` while the flow builds `voluptuous` schemas.
`mypy.ini` disables `arg-type` for that module only. Do not widen the override.
