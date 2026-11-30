# SPDX-License-Identifier: Apache-2.0
"""Config entry 1.1 -> 1.2: the retired sun-load and dusk options are dropped.

An entry saved by an earlier version may hold the retired options in ``data``
(the config flow) or ``options`` (the options flow). It must load, lose exactly
those keys, say so once in the log, and leave nothing to repair.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.climate_adapt import RETIRED_OPTION_KEYS, async_migrate_entry
from custom_components.climate_adapt.config_flow import ClimateAdaptConfigFlow
from custom_components.climate_adapt.const import (
    CONF_CLIMATE_ENTITY,
    CONF_HUMIDITY_SENSOR,
    CONF_SUN_ON_WINDOW,
    CONF_TEMP_SENSOR,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)

from .comfort_helpers import register_climate

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

BASE = {
    CONF_NAME: "Office",
    CONF_CLIMATE_ENTITY: "climate.office_ac",
    CONF_TEMP_SENSOR: "sensor.office_temperature",
    CONF_HUMIDITY_SENSOR: "sensor.office_humidity",
}
# What an earlier version saved, with made-up ids: two entities and a number.
RETIRED = dict(
    zip(RETIRED_OPTION_KEYS, ("sensor.roof_power", "cover.office_window", 1.0), strict=True)
)
LOGGER = "custom_components.climate_adapt"


def _entry(
    data: dict | None = None, options: dict | None = None, *, version: int = 1, minor: int = 1
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Office",
        data={**BASE, **(data or {})},
        options=options or {},
        version=version,
        minor_version=minor,
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    register_climate(hass, [])
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.office_temperature", "24.0")
    hass.states.async_set("sensor.office_humidity", "50.0")
    hass.states.async_set("climate.office_ac", "off")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == LOGGER and r.levelno >= logging.WARNING
    ]


def test_the_flow_is_at_1_2() -> None:
    assert (ClimateAdaptConfigFlow.VERSION, ClimateAdaptConfigFlow.MINOR_VERSION) == (1, 2)


class TestAnEntryWithTheRetiredOptions:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("data", "options"),
        [
            (RETIRED, {}),
            ({}, RETIRED),
            (RETIRED, RETIRED),
            ({RETIRED_OPTION_KEYS[0]: "sensor.roof_power"}, {RETIRED_OPTION_KEYS[2]: 2.5}),
            ({RETIRED_OPTION_KEYS[1]: None}, {}),
        ],
        ids=["in_data", "in_options", "in_both", "split", "saved_as_none"],
    )
    async def test_it_loads_without_them_and_logs_once(
        self, hass: HomeAssistant, caplog, data, options
    ) -> None:
        entry = _entry(
            {**data, CONF_WEATHER_ENTITY: "weather.home"},
            {**options, CONF_SUN_ON_WINDOW: "binary_sensor.office_window_sun"},
        )
        with caplog.at_level(logging.WARNING):
            await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        assert (entry.version, entry.minor_version) == (1, 2)
        for key in RETIRED_OPTION_KEYS:
            assert key not in entry.data
            assert key not in entry.options
        assert {k: entry.data[k] for k in BASE} == BASE
        assert entry.data[CONF_WEATHER_ENTITY] == "weather.home"
        assert entry.options[CONF_SUN_ON_WINDOW] == "binary_sensor.office_window_sun"
        coordinator = hass.data[DOMAIN][entry.entry_id]
        assert coordinator.sun_on_window_entity == "binary_sensor.office_window_sun"

        warnings = _warnings(caplog)
        assert len(warnings) == 1, warnings
        dropped = sorted({*data, *options})
        assert warnings[0].startswith(f"Office: removed the retired options {', '.join(dropped)}.")
        assert "Sun on window" in warnings[0]

        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        assert _warnings(caplog) == []

    @pytest.mark.asyncio
    async def test_it_leaves_no_repair_issue(self, hass: HomeAssistant) -> None:
        entry = _entry(RETIRED, RETIRED)
        await _setup(hass, entry)
        issues = [key for key in ir.async_get(hass).issues if key[0] == DOMAIN]
        assert issues == []

    @pytest.mark.asyncio
    async def test_the_migration_is_idempotent(self, hass: HomeAssistant) -> None:
        entry = _entry(RETIRED, RETIRED)
        entry.add_to_hass(hass)
        assert await async_migrate_entry(hass, entry) is True
        after = (dict(entry.data), dict(entry.options), entry.minor_version)
        assert await async_migrate_entry(hass, entry) is True
        assert (dict(entry.data), dict(entry.options), entry.minor_version) == after


class TestOtherEntries:
    @pytest.mark.asyncio
    async def test_an_entry_without_them_is_moved_to_1_2_silently(
        self, hass: HomeAssistant, caplog
    ) -> None:
        entry = _entry(options={CONF_WEATHER_ENTITY: "weather.home"})
        with caplog.at_level(logging.WARNING):
            await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        assert entry.minor_version == 2
        assert dict(entry.data) == BASE
        assert dict(entry.options) == {CONF_WEATHER_ENTITY: "weather.home"}
        assert _warnings(caplog) == []

    @pytest.mark.asyncio
    async def test_an_entry_already_at_1_2_is_not_touched(self, hass: HomeAssistant) -> None:
        # A 1.2 entry is never migrated again, whatever it holds.
        entry = _entry({RETIRED_OPTION_KEYS[0]: "sensor.roof_power"}, minor=2)
        entry.add_to_hass(hass)
        assert await async_migrate_entry(hass, entry) is True
        assert dict(entry.data) == {**BASE, RETIRED_OPTION_KEYS[0]: "sensor.roof_power"}
        assert entry.minor_version == 2

    @pytest.mark.asyncio
    async def test_a_newer_major_version_is_refused_without_a_crash(
        self, hass: HomeAssistant
    ) -> None:
        entry = _entry(RETIRED, version=2)
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.MIGRATION_ERROR
        assert entry.data[RETIRED_OPTION_KEYS[0]] == "sensor.roof_power"
