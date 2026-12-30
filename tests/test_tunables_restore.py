# SPDX-License-Identifier: Apache-2.0
"""Every runtime number, switch and select of a room survives a restart or a reload.

The room's settings are saved in its store (`async_save`) and read back in
`async_setup`, before the first decision. A restart is simulated by reloading
the config entry over a store that holds what the first run saved; a missing,
garbled or out-of-range stored value must fall back to the default or be
clamped, never raise.
"""

from __future__ import annotations

from itertools import product
from typing import TYPE_CHECKING, Any, NamedTuple
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.climate_adapt.const import DOMAIN, STORAGE_VERSION
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator

from .comfort_helpers import decide, register_climate

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


class Number(NamedTuple):
    """A number: unique-id suffix, attribute (= store key), a value to set, its default,
    an out-of-range stored value and what it is clamped to."""

    suffix: str
    attr: str
    value: float
    default: float
    outside: float
    clamped: float


class Switch(NamedTuple):
    """A switch: unique-id suffix, attribute (= store key) and default."""

    suffix: str
    attr: str
    default: bool


class Select(NamedTuple):
    """A select: unique-id suffix, attribute (= store key), an option to set and the default."""

    suffix: str
    attr: str
    option: str
    default: str


NUMBERS = [
    Number("target_temp", "target_temp", 22.5, 25.0, 99.0, 30.0),
    Number("night_coast_ceiling", "night_coast_ceiling", 27.0, 25.0, 99.0, 30.0),
    Number("night_coast_forecast_hours", "night_coast_forecast_hours", 6, 8, 99, 12),
    Number("night_coast_margin", "night_coast_margin", 1.5, 0.0, 50.0, 5.0),
    Number("dusk_coast_sun_elevation", "dusk_coast_sun_elevation", 15, 10, 99, 30),
    Number("dusk_coast_outside_gap", "dusk_coast_outside_gap", 3.5, 2.0, 99.0, 10.0),
    Number("coast_fan_minutes", "coast_fan_minutes", 30, 20, 999, 60),
    Number("heat_dead_zone", "heat_dead_zone", 0.7, 0.4, 5.0, 1.0),
    Number("heat_start_below", "heat_start_below", 1.0, 2.0, 9.0, 3.0),
    Number("keep_on_heat_margin", "keep_on_heat_margin", 0.7, 0.0, 9.0, 1.5),
    Number("setpoint_boost_max", "setpoint_boost_max", 1.5, 2.0, 9.0, 3.0),
    Number("input_recovery_hold", "recovery_hold_minutes", 90, 60, 999, 240),
    Number("comfort_offset", "comfort_offset", 0.5, 0.0, 9.0, 3.0),
    Number("fresh_air_minutes", "fresh_air_minutes", 120, 60, 9999, 480),
    Number("morning_cool_start", "morning_cool_start", 26.0, 24.3, 99.0, 28.0),
]
#: The offset is signed: the negative end is checked as well.
NEGATIVE_OFFSET = Number("comfort_offset", "comfort_offset", -1.5, 0.0, -9.0, -3.0)

SWITCHES = [
    Switch("enabled", "enabled", False),
    Switch("keep_climate_on", "keep_climate_on", False),
    Switch("dry_mode", "dry_mode_enabled", False),
    Switch("night_coast", "night_coast_enabled", True),
    Switch("dusk_coast", "dusk_coast_enabled", True),
    Switch("coast_fan_step", "coast_fan_step", True),
    Switch("fresh_air_pause", "fresh_air_enabled", True),
    Switch("morning_cooling", "morning_cooling_enabled", False),
    Switch("setpoint_boost", "setpoint_boost_enabled", True),
]

SELECTS = [
    Select("hvac_mode", "hvac_mode", "cool", "heat_cool"),
    Select("coast_fan_speed", "coast_fan_speed", "high", "low"),
]

NUMBER_GARBAGE = ["not a number", None, True, [1], {"a": 1}, float("nan"), float("inf")]
SWITCH_GARBAGE = ["yes", "false", 1, 0, None, [True]]
SELECT_GARBAGE = [None, 7, True, [], "  "]


def _ids(cases: list[Any]) -> list[str]:
    return [
        f"{case.suffix}={getattr(case, 'value', getattr(case, 'option', case.default))}"
        for case in cases
    ]


def _with(cases: list[Any], garbage: list[Any]) -> tuple[list[Any], list[str]]:
    pairs = list(product(cases, garbage))
    return pairs, [f"{case.suffix}-{value!r}" for case, value in pairs]


@pytest.fixture
def seed(hass_storage: dict, mock_config_entry: Any) -> Any:
    """Write what the last run saved into the room's store."""

    def _seed(data: dict[str, Any]) -> None:
        key = f"{DOMAIN}_{mock_config_entry.entry_id}"
        hass_storage[key] = {
            "version": STORAGE_VERSION,
            "minor_version": 1,
            "key": key,
            "data": data,
        }

    return _seed


def _entity(hass: HomeAssistant, entry: Any, domain: str, suffix: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{suffix}")
    assert entity_id is not None, f"no {domain} with unique id ..._{suffix}"
    return entity_id


async def _setup(hass: HomeAssistant, entry: Any) -> list:
    calls: list = []
    register_climate(hass, calls)
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.office_temperature", "26.0")
    hass.states.async_set("sensor.office_humidity", "65.0")
    hass.states.async_set("climate.office_ac", "off")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return calls


async def _restart(hass: HomeAssistant, entry: Any) -> ClimateAdaptCoordinator:
    """Unload and set the entry up again: the new coordinator only has the store."""
    old = hass.data[DOMAIN][entry.entry_id]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    new = hass.data[DOMAIN][entry.entry_id]
    assert new is not old
    return new


def _base(suffix: str) -> dict[str, Any]:
    """A saved room in which the entity under test is available."""
    if suffix == "enabled":
        return {}
    if suffix == "target_temp":
        return {"enabled": True, "mode": "hybrid"}
    return {"enabled": True}


def _same(value: Any, expected: Any) -> bool:
    return float(value) == pytest.approx(float(expected))


def _coordinator(hass: HomeAssistant, entry: Any) -> ClimateAdaptCoordinator:
    return hass.data[DOMAIN][entry.entry_id]


NUMBER_GARBAGE_CASES, NUMBER_GARBAGE_IDS = _with(NUMBERS, NUMBER_GARBAGE)
SWITCH_GARBAGE_CASES, SWITCH_GARBAGE_IDS = _with(SWITCHES, SWITCH_GARBAGE)
SELECT_GARBAGE_CASES, SELECT_GARBAGE_IDS = _with(SELECTS, SELECT_GARBAGE)


class TestNumbersSurviveARestart:
    @pytest.mark.parametrize(
        "case", [*NUMBERS, NEGATIVE_OFFSET], ids=_ids([*NUMBERS, NEGATIVE_OFFSET])
    )
    @pytest.mark.asyncio
    async def test_a_set_value_comes_back_in_the_entity_and_the_coordinator(
        self, hass: HomeAssistant, mock_config_entry, seed, case: Number
    ) -> None:
        seed(_base(case.suffix))
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "number", case.suffix)
        await hass.services.async_call(
            "number", "set_value", {"entity_id": entity_id, "value": case.value}, blocking=True
        )
        assert _same(hass.states.get(entity_id).state, case.value)
        assert _same(getattr(_coordinator(hass, mock_config_entry), case.attr), case.value)

        coordinator = await _restart(hass, mock_config_entry)

        assert _same(getattr(coordinator, case.attr), case.value)
        assert _same(hass.states.get(entity_id).state, case.value)

    @pytest.mark.usefixtures("hass_storage")
    @pytest.mark.parametrize("case", NUMBERS, ids=_ids(NUMBERS))
    @pytest.mark.asyncio
    async def test_no_saved_state_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, case: Number
    ) -> None:
        await _setup(hass, mock_config_entry)
        assert _same(getattr(_coordinator(hass, mock_config_entry), case.attr), case.default)
        if case.suffix != "target_temp":  # unavailable in Auto, which an unsaved room is in
            entity_id = _entity(hass, mock_config_entry, "number", case.suffix)
            assert _same(hass.states.get(entity_id).state, case.default)

    @pytest.mark.parametrize("pair", NUMBER_GARBAGE_CASES, ids=NUMBER_GARBAGE_IDS)
    @pytest.mark.asyncio
    async def test_a_garbled_saved_value_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, seed, pair: tuple[Number, Any]
    ) -> None:
        case, garbage = pair
        seed({**_base(case.suffix), case.attr: garbage})
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "number", case.suffix)
        assert _same(getattr(_coordinator(hass, mock_config_entry), case.attr), case.default)
        assert _same(hass.states.get(entity_id).state, case.default)

    @pytest.mark.parametrize(
        "case", [*NUMBERS, NEGATIVE_OFFSET], ids=_ids([*NUMBERS, NEGATIVE_OFFSET])
    )
    @pytest.mark.asyncio
    async def test_a_saved_value_outside_the_range_is_clamped(
        self, hass: HomeAssistant, mock_config_entry, seed, case: Number
    ) -> None:
        seed({**_base(case.suffix), case.attr: case.outside})
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "number", case.suffix)
        assert _same(getattr(_coordinator(hass, mock_config_entry), case.attr), case.clamped)
        assert _same(hass.states.get(entity_id).state, case.clamped)

    @pytest.mark.parametrize("stored", [0.7, 1.2, -0.3, 2.74, -2.74])
    @pytest.mark.asyncio
    async def test_a_comfort_offset_off_the_step_grid_is_snapped(
        self, hass: HomeAssistant, mock_config_entry, seed, stored: float
    ) -> None:
        seed({"enabled": True, "comfort_offset": stored})
        await _setup(hass, mock_config_entry)
        value = _coordinator(hass, mock_config_entry).comfort_offset
        assert value == round(stored * 2) / 2


class TestSwitchesSurviveARestart:
    @pytest.mark.parametrize("case", SWITCHES, ids=_ids(SWITCHES))
    @pytest.mark.asyncio
    async def test_a_flipped_switch_stays_flipped(
        self, hass: HomeAssistant, mock_config_entry, seed, case: Switch
    ) -> None:
        seed(_base(case.suffix))
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "switch", case.suffix)
        flipped = not case.default
        await hass.services.async_call(
            "switch",
            "turn_on" if flipped else "turn_off",
            {"entity_id": entity_id},
            blocking=True,
        )
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) is flipped

        coordinator = await _restart(hass, mock_config_entry)

        assert getattr(coordinator, case.attr) is flipped
        assert hass.states.get(entity_id).state == ("on" if flipped else "off")

    @pytest.mark.usefixtures("hass_storage")
    @pytest.mark.parametrize("case", SWITCHES, ids=_ids(SWITCHES))
    @pytest.mark.asyncio
    async def test_no_saved_state_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, case: Switch
    ) -> None:
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "switch", case.suffix)
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) is case.default
        assert hass.states.get(entity_id).state == ("on" if case.default else "off")

    @pytest.mark.parametrize("pair", SWITCH_GARBAGE_CASES, ids=SWITCH_GARBAGE_IDS)
    @pytest.mark.asyncio
    async def test_a_garbled_saved_value_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, seed, pair: tuple[Switch, Any]
    ) -> None:
        case, garbage = pair
        seed({**_base(case.suffix), case.attr: garbage})
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "switch", case.suffix)
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) is case.default
        assert hass.states.get(entity_id).state == ("on" if case.default else "off")

    @pytest.mark.asyncio
    async def test_the_auto_hybrid_switch_stays_on_hybrid(
        self, hass: HomeAssistant, mock_config_entry, seed
    ) -> None:
        seed({"enabled": True})
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "switch", "mode")
        assert hass.states.get(entity_id).state == "on"
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": entity_id}, blocking=True
        )

        coordinator = await _restart(hass, mock_config_entry)

        assert coordinator.mode == "hybrid"
        assert hass.states.get(entity_id).state == "off"

    @pytest.mark.parametrize("garbage", ["dynamic", None, 3, True, ["auto"]], ids=repr)
    @pytest.mark.asyncio
    async def test_a_garbled_saved_mode_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, seed, garbage: Any
    ) -> None:
        seed({"enabled": True, "mode": garbage})
        await _setup(hass, mock_config_entry)
        assert _coordinator(hass, mock_config_entry).mode == "auto"


class TestSelectsSurviveARestart:
    @pytest.mark.parametrize("case", SELECTS, ids=_ids(SELECTS))
    @pytest.mark.asyncio
    async def test_a_chosen_option_comes_back(
        self, hass: HomeAssistant, mock_config_entry, seed, case: Select
    ) -> None:
        seed(_base(case.suffix))
        await _setup(hass, mock_config_entry)
        entity_id = _entity(hass, mock_config_entry, "select", case.suffix)
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity_id, "option": case.option},
            blocking=True,
        )
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) == case.option

        coordinator = await _restart(hass, mock_config_entry)

        assert getattr(coordinator, case.attr) == case.option
        assert hass.states.get(entity_id).state == case.option

    @pytest.mark.usefixtures("hass_storage")
    @pytest.mark.parametrize("case", SELECTS, ids=_ids(SELECTS))
    @pytest.mark.asyncio
    async def test_no_saved_state_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, case: Select
    ) -> None:
        await _setup(hass, mock_config_entry)
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) == case.default

    @pytest.mark.parametrize("pair", SELECT_GARBAGE_CASES, ids=SELECT_GARBAGE_IDS)
    @pytest.mark.asyncio
    async def test_a_garbled_saved_value_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, seed, pair: tuple[Select, Any]
    ) -> None:
        case, garbage = pair
        seed({**_base(case.suffix), case.attr: garbage})
        await _setup(hass, mock_config_entry)
        assert getattr(_coordinator(hass, mock_config_entry), case.attr) == case.default

    @pytest.mark.asyncio
    async def test_an_hvac_mode_the_select_does_not_offer_is_the_default(
        self, hass: HomeAssistant, mock_config_entry, seed
    ) -> None:
        seed({"enabled": True, "hvac_mode": "heat_pump"})
        await _setup(hass, mock_config_entry)
        assert _coordinator(hass, mock_config_entry).hvac_mode == "heat_cool"


class TestTheFirstTickAfterARestart:
    @pytest.mark.asyncio
    async def test_every_tunable_is_restored_before_the_first_decision(
        self, hass: HomeAssistant, mock_config_entry, seed
    ) -> None:
        saved = {
            "enabled": True,
            "mode": "hybrid",
            "hvac_mode": "cool",
            "keep_climate_on": True,
            "dry_mode_enabled": True,
            "night_coast_enabled": False,
            "dusk_coast_enabled": False,
            "coast_fan_step": False,
            "fresh_air_enabled": False,
            "morning_cooling_enabled": True,
            "setpoint_boost_enabled": False,
            "coast_fan_speed": "high",
            **{case.attr: case.value for case in NUMBERS},
        }
        seed(saved)
        seen: list[dict[str, Any]] = []
        original = ClimateAdaptCoordinator.make_decision

        async def spy(self: ClimateAdaptCoordinator, *args: Any, **kwargs: Any) -> Any:
            seen.append({key: getattr(self, key) for key in saved})
            return await original(self, *args, **kwargs)

        with patch.object(ClimateAdaptCoordinator, "make_decision", spy):
            await _setup(hass, mock_config_entry)
            await _coordinator(hass, mock_config_entry).async_refresh()
            await hass.async_block_till_done()

        assert seen, "no decision tick ran"
        for snapshot in seen:
            assert snapshot == saved

    @pytest.fixture
    def calls(self, hass: HomeAssistant) -> list:
        recorded: list = []
        register_climate(hass, recorded)
        return recorded

    async def _first_tick(
        self, hass: HomeAssistant, entry, saved: dict[str, Any], room: float
    ) -> ClimateAdaptCoordinator:
        """A coordinator that only has `saved` from the store, then its first real decision."""
        saved = {"enabled": True, "mode": "hybrid", "target_temp": 23.0, **saved}
        if hass.config_entries.async_get_entry(entry.entry_id) is None:
            entry.add_to_hass(hass)
        coordinator = ClimateAdaptCoordinator(hass, entry)
        with patch.object(coordinator.store, "async_load", AsyncMock(return_value=saved)):
            await coordinator.async_setup()
        coordinator.temperature = coordinator.perceived_temp = room
        coordinator.perceived_temp_valid = True
        coordinator.humidity = 50.0
        coordinator.last_adaptation = None
        coordinator._startup_complete = True
        hass.states.async_set("sensor.office_temperature", str(room))
        hass.states.async_set("sensor.office_humidity", "50.0")
        hass.states.async_set("sensor.outside_temperature", "12.6")
        hass.states.async_set("sensor.outside_humidity", "60.0")
        hass.states.async_set("sun.sun", "above_horizon", {"elevation": 40.0, "rising": False})
        await decide(hass, coordinator, "off")
        coordinator.async_stop_periodic()
        return coordinator

    @pytest.mark.asyncio
    async def test_a_restored_positive_offset_shapes_the_first_heat_setpoint(
        self, hass: HomeAssistant, mock_config_entry_with_outside, calls
    ) -> None:
        # Room 21.3 is inside the band around 23.0 (low edge 21.0): no heat without an offset.
        await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.0},
            21.3,
        )
        assert calls == []
        calls.clear()
        await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.0, "comfort_offset": 1.0},
            21.3,
        )
        sent = [c.data for c in calls if "hvac_mode" in c.data]
        assert [(d["hvac_mode"], d["temperature"]) for d in sent] == [("heat", 23.0 + 1.0 - 0.5)]

    @pytest.mark.asyncio
    async def test_a_restored_negative_offset_shapes_the_first_cool_setpoint(
        self, hass: HomeAssistant, mock_config_entry_with_outside, calls
    ) -> None:
        await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.0},
            23.5,
        )
        assert calls == []
        calls.clear()
        await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.0, "comfort_offset": -1.0},
            23.5,
        )
        sent = [c.data for c in calls if "hvac_mode" in c.data]
        assert [d["hvac_mode"] for d in sent] == ["cool"]

    @pytest.mark.asyncio
    async def test_a_restored_dead_zone_holds_back_the_first_heat(
        self, hass: HomeAssistant, mock_config_entry_with_outside, calls
    ) -> None:
        # 20.8 is 0.2 K under the low edge 21.0: heat starts at once with no dead-zone.
        await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.0},
            20.8,
        )
        assert [c.data["hvac_mode"] for c in calls if "hvac_mode" in c.data] == ["heat"]
        calls.clear()
        coordinator = await self._first_tick(
            hass,
            mock_config_entry_with_outside,
            {"enabled": True, "heat_dead_zone": 0.5},
            20.8,
        )
        assert coordinator.heat_dead_zone == 0.5
        assert calls == []
