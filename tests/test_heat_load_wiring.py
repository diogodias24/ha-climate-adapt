# SPDX-License-Identifier: Apache-2.0
"""Sun load read off the room's Sun on window entity reaches the ladder."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.climate_adapt.const import CONF_SUN_ON_WINDOW, DOMAIN
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.heat_load import NO_HEAT_LOAD, read_heat_load

from .comfort_helpers import decide, prepare_live, register_climate
from .external_entities import SUN_ENTITY, SUN_ON_WINDOW


class _S:
    def __init__(self, state: str) -> None:
        self.state = state


class TestReadHeatLoad:
    def test_on_is_load(self) -> None:
        got = read_heat_load(SUN_ON_WINDOW, _S("on"))
        assert got.active is True
        assert got.note == f"sun on the window ({SUN_ON_WINDOW})"
        assert got.inputs == {"sun_on_window": SUN_ON_WINDOW, "state": "on"}

    def test_on_in_any_case_and_padding_is_load(self) -> None:
        assert read_heat_load(SUN_ON_WINDOW, _S(" ON ")).active

    def test_off_is_no_load(self) -> None:
        got = read_heat_load(SUN_ON_WINDOW, _S("off"))
        assert got.active is False
        assert got.note is None
        assert got.inputs == {"sun_on_window": SUN_ON_WINDOW, "state": "off"}

    @pytest.mark.parametrize("bad", [None, "unavailable", "unknown", "", "none", "42", "open"])
    def test_anything_but_on_is_no_load_and_never_raises(self, bad: str | None) -> None:
        got = read_heat_load(SUN_ON_WINDOW, None if bad is None else _S(bad))
        assert got.active is False
        assert got.note is None

    def test_unreadable_is_published_as_none(self) -> None:
        got = read_heat_load(SUN_ON_WINDOW, _S("unavailable"))
        assert got.inputs == {"sun_on_window": SUN_ON_WINDOW, "state": None}

    @pytest.mark.parametrize("entity_id", [None, "", "   "])
    def test_a_room_without_the_entity_never_has_load(self, entity_id: str | None) -> None:
        assert read_heat_load(entity_id, _S("on")) is NO_HEAT_LOAD


@pytest.fixture
def coordinator(hass, mock_config_entry) -> ClimateAdaptCoordinator:
    mock_config_entry.add_to_hass(hass)
    return ClimateAdaptCoordinator(hass, mock_config_entry)


@pytest.fixture
def calls(hass) -> list:
    recorded: list = []
    register_climate(hass, recorded)
    return recorded


def _hot_room(coordinator: ClimateAdaptCoordinator) -> None:
    # Hybrid pins Tc to the target: Tc 23.2 gives trigger 24.0, ceiling 24.7.
    prepare_live(coordinator, target=23.2, room=24.3)


class TestTheConfiguredRoom:
    @pytest.mark.asyncio
    async def test_no_input_in_ha_gives_the_fan(self, hass, coordinator, calls) -> None:
        _hot_room(coordinator)
        await decide(hass, coordinator, "off")
        assert calls[0].data["hvac_mode"] == "fan_only"
        assert coordinator.comfort["heat_load"] is False
        assert coordinator.comfort["heat_load_inputs"] == {
            "sun_on_window": SUN_ON_WINDOW,
            "state": None,
        }

    @pytest.mark.asyncio
    async def test_sun_load_cools_at_once_and_publishes_the_input(
        self, hass, coordinator, calls
    ) -> None:
        _hot_room(coordinator)
        hass.states.async_set(SUN_ON_WINDOW, "on")
        await decide(hass, coordinator, "off")
        assert calls[0].data["hvac_mode"] == "cool"
        assert coordinator.comfort["heat_load"] is True
        assert coordinator.comfort["heat_load_inputs"]["state"] == "on"
        assert "not fan first" in coordinator.command_history[-1]["reason"]
        assert SUN_ON_WINDOW in coordinator.command_history[-1]["reason"]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("calls")
    async def test_the_sun_entity_is_not_read_for_sun_load(self, hass, coordinator) -> None:
        # Whatever sets the input decides; the integration does not second-guess it.
        _hot_room(coordinator)
        hass.states.async_set(SUN_ENTITY, "below_horizon")
        hass.states.async_set(SUN_ON_WINDOW, "on")
        await decide(hass, coordinator, "off")
        assert coordinator.comfort["heat_load"] is True

    @pytest.mark.asyncio
    async def test_off_gives_the_fan(self, hass, coordinator, calls) -> None:
        _hot_room(coordinator)
        hass.states.async_set(SUN_ON_WINDOW, "off")
        await decide(hass, coordinator, "off")
        assert calls[0].data["hvac_mode"] == "fan_only"
        assert coordinator.comfort["heat_load"] is False

    @pytest.mark.asyncio
    async def test_an_unavailable_input_gives_the_fan_and_does_not_raise(
        self, hass, coordinator, calls
    ) -> None:
        _hot_room(coordinator)
        hass.states.async_set(SUN_ON_WINDOW, "unavailable")
        await decide(hass, coordinator, "off")
        assert calls[0].data["hvac_mode"] == "fan_only"
        assert coordinator.comfort["heat_load"] is False
        assert coordinator.comfort["heat_load_inputs"]["state"] is None


@pytest.mark.asyncio
async def test_a_room_without_the_input_has_no_load_and_publishes_none(
    hass, mock_config_entry, calls
) -> None:
    data = {k: v for k, v in mock_config_entry.data.items() if k != CONF_SUN_ON_WINDOW}
    entry = MockConfigEntry(domain=DOMAIN, title="Office", data=data, options={})
    entry.add_to_hass(hass)
    coordinator = ClimateAdaptCoordinator(hass, entry)
    _hot_room(coordinator)
    hass.states.async_set(SUN_ON_WINDOW, "on")
    await decide(hass, coordinator, "off")
    assert calls[0].data["hvac_mode"] == "fan_only"
    assert coordinator.comfort["heat_load"] is False
    assert coordinator.comfort["heat_load_inputs"] is None
