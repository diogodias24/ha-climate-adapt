# SPDX-License-Identifier: Apache-2.0
"""Comfort offset: a signed shift of Tc asked for from outside.

One number per room, -3.0..+3.0 K in 0.5 steps, default 0.0. Positive is a warmer
target (more heat), negative a cooler one (more cool). The shift is applied to Tc after
the adaptive value and the morning cooling start, so every band edge moves with it, and
it never pushes Tc past the comfort limits (21.0..25.5). It is kept in memory only: a
restart or a reload is pure ClimateAdapt again. In a night or dusk coast window it is
not applied at all. Setting it sends nothing and is not a manual change; the next
normal tick decides.

Hybrid tests pin Tc to the target: band [Tc - 2.0, Tc + 1.5], cooling starts over
Tc + 0.8, heat sends Tc - 0.5, cool sends Tc + 0.5.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.climate_adapt import RETIRED_DUSK_SETTING, async_remove_retired_numbers
from custom_components.climate_adapt.comfort import (
    COMFORT_OFFSET_MAX_C,
    COMFORT_OFFSET_MIN_C,
    COMFORT_OFFSET_STEP_C,
    OFFSET_CLAMPED,
    OFFSET_COAST,
    OFFSET_NONE,
    TC_MAX_C,
    TC_MIN_C,
    apply_comfort_offset,
    comfort_band,
)
from custom_components.climate_adapt.const import (
    DOMAIN,
    HVAC_MODE_COOL,
    HVAC_MODE_HEAT,
    MIN_COOLING_PERCEIVED_TEMP,
    MODE_AUTO,
)
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator

from .comfort_helpers import decide, prepare_live, register_climate, seed_running_mean

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

PREFIX = DOMAIN.lower()
NUMBER = f"number.{PREFIX}_comfort_offset"
SUN = "sun.sun"
TC = 23.0
LOW = 21.0
DAY = {"elevation": 40.0, "rising": False}
#: A low setting sun; the tests put the outside cooler than the room by more than the gap.
DUSK = {"elevation": 4.0, "rising": False}


class TestTheShift:
    def test_the_range_and_step(self) -> None:
        limits = (COMFORT_OFFSET_MIN_C, COMFORT_OFFSET_MAX_C, COMFORT_OFFSET_STEP_C)
        assert limits == (-3.0, 3.0, 0.5)

    def test_zero_leaves_tc_exactly_as_it_was(self) -> None:
        for tc in (21.0, 23.123456, 25.5, 18.0, 30.0):
            offset = apply_comfort_offset(tc, 0.0, coasting=False)
            assert offset.tc is tc or offset.tc == tc
            assert (offset.base_tc, offset.requested, offset.applied, offset.not_applied) == (
                tc,
                0.0,
                0.0,
                OFFSET_NONE,
            )

    @pytest.mark.parametrize("shift", [0.5, 1.0, 2.0, -0.5, -1.0, -1.5])
    def test_inside_the_limits_tc_moves_by_the_shift(self, shift: float) -> None:
        offset = apply_comfort_offset(TC, shift, coasting=False)
        assert offset.tc == TC + shift
        assert offset.applied == shift
        assert offset.not_applied == OFFSET_NONE

    def test_a_positive_shift_stops_at_the_upper_limit(self) -> None:
        offset = apply_comfort_offset(25.0, 1.0, coasting=False)
        assert offset.tc == TC_MAX_C
        assert offset.applied == pytest.approx(0.5)
        assert offset.not_applied == OFFSET_CLAMPED

    def test_a_negative_shift_stops_at_the_lower_limit(self) -> None:
        offset = apply_comfort_offset(21.5, -3.0, coasting=False)
        assert offset.tc == TC_MIN_C
        assert offset.applied == pytest.approx(-0.5)
        assert offset.not_applied == OFFSET_CLAMPED

    @pytest.mark.parametrize(("tc", "shift"), [(TC_MAX_C, 3.0), (TC_MIN_C, -3.0)])
    def test_at_the_limit_nothing_is_applied(self, tc: float, shift: float) -> None:
        offset = apply_comfort_offset(tc, shift, coasting=False)
        assert offset.tc == tc
        assert offset.applied == 0.0
        assert offset.not_applied == OFFSET_CLAMPED

    @pytest.mark.parametrize(("tc", "shift"), [(18.0, -1.0), (28.0, 1.0)])
    def test_a_tc_already_past_a_limit_is_never_pushed_further(
        self, tc: float, shift: float
    ) -> None:
        # A Hybrid target can sit outside 21..25.5; the shift must not jump it to the limit
        # either, which would move it the other way.
        offset = apply_comfort_offset(tc, shift, coasting=False)
        assert offset.tc == tc
        assert offset.applied == 0.0
        assert offset.not_applied == OFFSET_CLAMPED

    @pytest.mark.parametrize(("tc", "shift", "expected"), [(18.0, 1.0, 19.0), (28.0, -1.0, 27.0)])
    def test_a_tc_past_a_limit_may_move_back_towards_the_range(
        self, tc: float, shift: float, expected: float
    ) -> None:
        offset = apply_comfort_offset(tc, shift, coasting=False)
        assert offset.tc == expected
        assert offset.not_applied == OFFSET_NONE

    @pytest.mark.parametrize("shift", [1.0, -1.0, 3.0])
    def test_a_coast_window_ignores_it(self, shift: float) -> None:
        offset = apply_comfort_offset(TC, shift, coasting=True)
        assert offset.tc == TC
        assert offset.requested == shift
        assert offset.applied == 0.0
        assert offset.not_applied == OFFSET_COAST

    def test_zero_in_a_coast_window_has_nothing_to_hold_back(self) -> None:
        assert apply_comfort_offset(TC, 0.0, coasting=True).not_applied == OFFSET_NONE

    @pytest.mark.parametrize("shift", [1.0, -1.0, 2.5, -2.0])
    @pytest.mark.parametrize(("idle", "zone"), [(False, 0.0), (False, 0.4), (True, 0.4)])
    def test_every_band_edge_moves_by_the_applied_shift(
        self, shift: float, idle: bool, zone: float
    ) -> None:
        base = comfort_band(TC, idle, zone)
        moved = comfort_band(apply_comfort_offset(TC, shift, coasting=False).tc, idle, zone)
        assert moved.tc - base.tc == pytest.approx(shift)
        assert moved.low - base.low == pytest.approx(shift)
        assert moved.high - base.high == pytest.approx(shift)
        assert moved.heat_start - base.heat_start == pytest.approx(shift)
        assert moved.cool_start - base.cool_start == pytest.approx(shift)

    def test_a_clamped_shift_moves_the_edges_by_what_was_applied(self) -> None:
        base = comfort_band(25.0)
        moved = comfort_band(apply_comfort_offset(25.0, 2.0, coasting=False).tc)
        assert moved.low - base.low == pytest.approx(0.5)
        assert moved.cool_start - base.cool_start == pytest.approx(0.5)


@pytest.fixture
def calls(hass: HomeAssistant) -> list:
    recorded: list = []
    register_climate(hass, recorded)
    return recorded


@pytest.fixture
def office(hass: HomeAssistant, mock_config_entry, calls) -> Any:
    mock_config_entry.add_to_hass(hass)
    coordinator = ClimateAdaptCoordinator(hass, mock_config_entry)
    prepare_live(coordinator, target=TC, room=TC)
    coordinator.heat_dead_zone = 0.0
    hass.states.async_set("sensor.office_temperature", str(TC))
    hass.states.async_set("sensor.office_humidity", "50.0")
    hass.states.async_set(SUN, "above_horizon", DAY)
    yield coordinator
    coordinator.async_stop_periodic()


async def _tick(hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, room: float) -> None:
    coordinator.temperature = room
    coordinator.perceived_temp = room
    coordinator.last_adaptation = None
    hass.states.async_set("sensor.office_temperature", str(room))
    await decide(hass, coordinator, "off")


def _sent(calls: list) -> list[tuple[str, float]]:
    return [
        (c.data["hvac_mode"], c.data.get("temperature")) for c in calls if "hvac_mode" in c.data
    ]


class TestThroughTheCoordinator:
    @pytest.mark.asyncio
    async def test_a_positive_offset_heats_a_room_inside_the_old_band(
        self, hass: HomeAssistant, office, calls
    ) -> None:
        await _tick(hass, office, 21.3)
        assert calls == []

        office.comfort_offset = 1.0
        await _tick(hass, office, 21.3)
        assert _sent(calls) == [(HVAC_MODE_HEAT, TC + 1.0 - 0.5)]
        assert office.comfort["comfort_temperature"] == TC + 1.0
        assert office.comfort["band_low"] == LOW + 1.0

    @pytest.mark.asyncio
    async def test_a_negative_offset_cools_a_room_inside_the_old_band(
        self, hass: HomeAssistant, office, calls
    ) -> None:
        await _tick(hass, office, 23.5)
        assert calls == []

        office.comfort_offset = -1.0
        await _tick(hass, office, 23.5)
        # The cooling floor still bounds the setpoint: an offset never cools below it.
        assert _sent(calls) == [(HVAC_MODE_COOL, max(TC - 1.0 + 0.5, MIN_COOLING_PERCEIVED_TEMP))]
        assert office.comfort["cool_starts_above"] == pytest.approx(TC - 1.0 + 0.8)

    @pytest.mark.asyncio
    async def test_a_room_already_at_the_shifted_target_starts_nothing(
        self, hass: HomeAssistant, office, calls
    ) -> None:
        office.comfort_offset = 1.0
        await _tick(hass, office, TC + 1.0)
        assert calls == []
        assert office.comfort["action"] == "off"

    @pytest.mark.asyncio
    async def test_the_comfort_view_shows_base_asked_applied_and_why(
        self, hass: HomeAssistant, office
    ) -> None:
        office.comfort_offset = 1.0
        await _tick(hass, office, TC)
        assert office.comfort["comfort_offset"] == {
            "base_comfort_temperature": TC,
            "requested": 1.0,
            "applied": 1.0,
            "not_applied": OFFSET_NONE,
        }

    @pytest.mark.asyncio
    async def test_the_view_says_none_with_no_offset(self, hass: HomeAssistant, office) -> None:
        await _tick(hass, office, TC)
        assert office.comfort["comfort_offset"] == {
            "base_comfort_temperature": TC,
            "requested": 0.0,
            "applied": 0.0,
            "not_applied": OFFSET_NONE,
        }

    @pytest.mark.asyncio
    async def test_the_view_says_clamped_at_the_limit(
        self, hass: HomeAssistant, office
    ) -> None:
        office.target_temp = 25.0
        office.comfort_offset = 2.0
        await _tick(hass, office, 25.0)
        view = office.comfort["comfort_offset"]
        assert view["applied"] == 0.5
        assert view["not_applied"] == OFFSET_CLAMPED
        assert office.comfort["comfort_temperature"] == TC_MAX_C

    @pytest.mark.asyncio
    async def test_auto_mode_shifts_the_adaptive_tc(
        self, hass: HomeAssistant, office, calls
    ) -> None:
        office.mode = MODE_AUTO
        seed_running_mean(office, 16.0)  # Tc = 0.31 * 16 + 17.8 = 22.76
        await _tick(hass, office, 22.0)
        base = office.comfort["comfort_temperature"]
        assert base == pytest.approx(22.76, abs=0.01)
        assert calls == []

        office.comfort_offset = 1.5
        await _tick(hass, office, 22.0)
        assert office.comfort["comfort_temperature"] == pytest.approx(base + 1.5)
        assert office.comfort["comfort_offset"]["base_comfort_temperature"] == base
        assert [c.data["hvac_mode"] for c in calls] == [HVAC_MODE_HEAT]

    @pytest.mark.asyncio
    async def test_morning_cooling_is_shifted_after_its_own_adjustment(
        self, hass: HomeAssistant, office
    ) -> None:
        office.mode = MODE_AUTO
        seed_running_mean(office, 25.0)  # Tc 25.55 -> 25.5
        office.morning_cool_start = 24.0
        with patch.object(type(office), "morning_cooling_active", return_value=True):
            await _tick(hass, office, 23.0)
            morning = office.comfort["comfort_temperature"]
            assert morning == pytest.approx(24.0 - 0.8)
            office.comfort_offset = -1.0
            await _tick(hass, office, 23.0)
        assert office.comfort["comfort_temperature"] == pytest.approx(morning - 1.0)
        view = office.comfort["comfort_offset"]
        assert view["base_comfort_temperature"] == pytest.approx(morning)


class TestCoast:
    @pytest.mark.asyncio
    async def test_at_night_it_is_ignored(self, hass: HomeAssistant, office, calls) -> None:
        hass.states.async_set(SUN, "below_horizon", {"elevation": -10.0, "rising": False})
        office.comfort_offset = 1.0
        await _tick(hass, office, 21.3)
        assert calls == []
        assert office.comfort["comfort_temperature"] == TC
        assert office.comfort["comfort_offset"] == {
            "base_comfort_temperature": TC,
            "requested": 1.0,
            "applied": 0.0,
            "not_applied": OFFSET_COAST,
        }

    @pytest.mark.asyncio
    async def test_at_dusk_it_is_ignored(self, hass: HomeAssistant, office, calls) -> None:
        hass.states.async_set(SUN, "above_horizon", DUSK)
        office.comfort_offset = -1.0
        with patch.object(office, "usable_outside_temp", return_value=15.0):
            await _tick(hass, office, 23.5)
        assert office.comfort["night_coast"]["dusk"] is True
        assert calls == []
        assert office.comfort["comfort_offset"]["not_applied"] == OFFSET_COAST
        assert office.comfort["cool_starts_above"] == pytest.approx(TC + 0.8)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("room", [20.5, 21.3, 23.0, 23.9, 25.0])
    @pytest.mark.parametrize("shift", [2.0, -2.0])
    async def test_in_coast_an_offset_decides_exactly_like_none(
        self,
        *,
        hass: HomeAssistant,
        office,
        mock_config_entry,
        calls,
        freezer,
        room: float,
        shift: float,
    ) -> None:
        freezer.move_to("2031-11-12T22:00:00+00:00")
        hass.states.async_set(SUN, "below_horizon", {"elevation": -10.0, "rising": False})
        await _tick(hass, office, room)
        plain = ({**office.comfort, "comfort_offset": None}, _sent(calls))
        calls.clear()

        twin = ClimateAdaptCoordinator(hass, mock_config_entry)
        prepare_live(twin, target=TC, room=room)
        twin.heat_dead_zone = 0.0
        twin.comfort_offset = shift
        await _tick(hass, twin, room)
        twin.async_stop_periodic()
        shifted = ({**twin.comfort, "comfort_offset": None}, _sent(calls))
        assert shifted == plain
        assert twin.comfort["comfort_offset"]["not_applied"] == OFFSET_COAST

    @pytest.mark.asyncio
    async def test_with_coast_switched_off_the_night_does_not_hold_it(
        self, hass: HomeAssistant, office, calls
    ) -> None:
        # No coast to fight: the room's coast switch is off. The HA side ends runs at sunset.
        hass.states.async_set(SUN, "below_horizon", {"elevation": -10.0, "rising": False})
        office.night_coast_enabled = False
        office.comfort_offset = 1.0
        await _tick(hass, office, 21.3)
        assert office.comfort["comfort_offset"]["applied"] == 1.0
        assert _sent(calls) == [(HVAC_MODE_HEAT, TC + 0.5)]

    @pytest.mark.asyncio
    async def test_a_view_without_a_room_reading_still_honours_coast(
        self, hass: HomeAssistant, office
    ) -> None:
        hass.states.async_set(SUN, "below_horizon", {"elevation": -10.0, "rising": False})
        office.comfort_offset = 1.0
        office.perceived_temp_valid = False
        await decide(hass, office, "off")
        assert office.comfort["comfort_temperature"] == TC
        assert office.comfort["comfort_offset"]["not_applied"] == OFFSET_COAST


class TestTheNumberEntity:
    @pytest.mark.asyncio
    async def test_it_has_its_range_step_default_unit_and_mode(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        state = hass.states.get(NUMBER)
        assert state is not None
        assert float(state.state) == 0.0
        assert state.attributes["min"] == -3.0
        assert state.attributes["max"] == 3.0
        assert state.attributes["step"] == 0.5
        assert state.attributes["unit_of_measurement"] == "K"
        assert state.attributes["mode"] == "box"

    @pytest.mark.asyncio
    async def test_setting_it_sends_nothing_and_is_not_a_manual_change(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        calls = await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        before = coordinator.last_adaptation
        with (
            patch.object(coordinator, "async_on_manual_change", AsyncMock()) as manual,
            patch.object(coordinator, "make_decision", AsyncMock()) as tick,
            patch.object(coordinator, "async_save", AsyncMock()) as save,
        ):
            await hass.services.async_call(
                "number", "set_value", {"entity_id": NUMBER, "value": -1.5}, blocking=True
            )
            await hass.async_block_till_done()
        assert coordinator.comfort_offset == -1.5
        assert float(hass.states.get(NUMBER).state) == -1.5
        assert calls == []
        manual.assert_not_called()
        tick.assert_not_called()
        save.assert_not_called()
        assert coordinator.manual_override_until is None
        assert coordinator.last_adaptation == before

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(5.0, 3.0), (-7.0, -3.0), (0.7, 0.5), (0.8, 1.0), (-0.3, -0.5), (0.1 + 0.2, 0.5)],
    )
    @pytest.mark.asyncio
    async def test_the_coordinator_clamps_and_snaps_to_the_step(
        self, hass: HomeAssistant, mock_config_entry, value: float, expected: float
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_comfort_offset(value)
        assert coordinator.comfort_offset == expected

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    @pytest.mark.asyncio
    async def test_a_value_that_is_not_a_number_is_none(
        self, hass: HomeAssistant, mock_config_entry, value: float
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        coordinator.comfort_offset = 1.0
        await coordinator.async_set_comfort_offset(value)
        assert coordinator.comfort_offset == 0.0

    @pytest.mark.parametrize("value", [3.5, -4.0])
    @pytest.mark.asyncio
    async def test_the_service_refuses_a_value_out_of_range(
        self, hass: HomeAssistant, mock_config_entry, value: float
    ) -> None:
        await _setup(hass, mock_config_entry)
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                "number", "set_value", {"entity_id": NUMBER, "value": value}, blocking=True
            )
        assert float(hass.states.get(NUMBER).state) == 0.0

    @pytest.mark.asyncio
    async def test_a_reload_resets_it_to_zero(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        await hass.services.async_call(
            "number", "set_value", {"entity_id": NUMBER, "value": 2.0}, blocking=True
        )
        assert float(hass.states.get(NUMBER).state) == 2.0
        await hass.config_entries.async_reload(mock_config_entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        assert coordinator.comfort_offset == 0.0
        assert float(hass.states.get(NUMBER).state) == 0.0

    @pytest.mark.asyncio
    async def test_it_is_never_written_to_the_store(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_comfort_offset(2.0)
        with patch.object(coordinator.store, "async_save", AsyncMock()) as save:
            await coordinator.async_save()
        stored = save.call_args.args[0]
        assert not any("offset" in key for key in stored)

    @pytest.mark.asyncio
    async def test_a_store_holding_an_offset_does_not_restore_it(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        # Belt and braces: even a hand-edited store cannot bring an offset back.
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        stored = {"enabled": True, "comfort_offset": 2.0}
        with patch.object(coordinator.store, "async_load", AsyncMock(return_value=stored)):
            await coordinator.async_setup()
        assert coordinator.comfort_offset == 0.0

    @pytest.mark.asyncio
    async def test_diagnostics_report_it(self, hass: HomeAssistant, mock_config_entry) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_comfort_offset(-0.5)
        assert coordinator.build_diagnostics()["modes"]["comfort_offset"] == -0.5

    def test_the_name_is_in_the_translations(self) -> None:
        path = Path("custom_components/climate_adapt/translations/en.json")
        entity = json.loads(path.read_text())["entity"]
        assert entity["number"]["comfort_offset"]["name"] == "Comfort offset"


class TestTheRetiredNumber:
    """Before 2026.11.30.2 the number had another unique_id, ending in `_boost`.

    Setup removes those registry entries before the platforms load, so the old entity is
    not left as an orphan. Only number entries of this integration and this config entry
    are touched; no other entity of the integration ever had a unique_id ending in
    `_boost`.
    """

    @staticmethod
    def _retired(registry: er.EntityRegistry, entry, unique_id: str) -> str:
        return registry.async_get_or_create(
            "number",
            DOMAIN,
            unique_id,
            config_entry=entry,
            suggested_object_id=f"{PREFIX}_earlier_boost",
        ).entity_id

    @pytest.mark.asyncio
    async def test_setup_removes_it_and_adds_the_comfort_offset(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        mock_config_entry.add_to_hass(hass)
        registry = er.async_get(hass)
        old = self._retired(
            registry, mock_config_entry, f"{mock_config_entry.entry_id}_x_boost"
        )
        await _setup(hass, mock_config_entry)
        assert registry.async_get(old) is None
        assert hass.states.get(old) is None
        new = registry.async_get(NUMBER)
        assert new is not None
        assert new.unique_id == f"{mock_config_entry.entry_id}_comfort_offset"
        assert float(hass.states.get(NUMBER).state) == 0.0

    @pytest.mark.asyncio
    async def test_setup_removes_the_retired_dusk_number_too(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        mock_config_entry.add_to_hass(hass)
        registry = er.async_get(hass)
        own = mock_config_entry.entry_id
        old = registry.async_get_or_create(
            "number", DOMAIN, f"{own}_{RETIRED_DUSK_SETTING}", config_entry=mock_config_entry
        ).entity_id
        await _setup(hass, mock_config_entry)
        assert registry.async_get(old) is None
        assert hass.states.get(old) is None
        dusk_numbers = sorted(
            e.unique_id.removeprefix(f"{own}_")
            for e in er.async_entries_for_config_entry(registry, own)
            if e.domain == "number" and "dusk_coast" in e.unique_id
        )
        assert dusk_numbers == ["dusk_coast_outside_gap", "dusk_coast_sun_elevation"]

    @pytest.mark.asyncio
    async def test_it_touches_nothing_else(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        mock_config_entry.add_to_hass(hass)
        # Disabled, so it is not set up here and its own cleanup does not run.
        other_entry = MockConfigEntry(
            domain=DOMAIN, title="Other", disabled_by=ConfigEntryDisabler.USER
        )
        other_entry.add_to_hass(hass)
        registry = er.async_get(hass)
        own = mock_config_entry.entry_id
        kept = [
            # Another room's entry: its own setup handles it.
            registry.async_get_or_create(
                "number",
                DOMAIN,
                f"{other_entry.entry_id}_x_boost",
                config_entry=other_entry,
            ),
            # Same ending, but not a number.
            registry.async_get_or_create(
                "sensor", DOMAIN, f"{own}_x_boost", config_entry=mock_config_entry
            ),
            # Same ending, but another integration's number.
            registry.async_get_or_create(
                "number",
                "other_integration",
                f"{own}_x_boost",
                config_entry=mock_config_entry,
            ),
            # Same ending, but not built on this entry's id.
            registry.async_get_or_create(
                "number", DOMAIN, "elsewhere_x_boost", config_entry=mock_config_entry
            ),
            # This room's other numbers, under an entity_id a re-creation would not give.
            registry.async_get_or_create(
                "number",
                DOMAIN,
                f"{own}_heat_dead_zone",
                config_entry=mock_config_entry,
                suggested_object_id="kept_dead_zone",
            ),
            registry.async_get_or_create(
                "number", DOMAIN, f"{own}_x_offset", config_entry=mock_config_entry
            ),
            # The dusk numbers that stay, under entity_ids a re-creation would not give.
            registry.async_get_or_create(
                "number",
                DOMAIN,
                f"{own}_dusk_coast_sun_elevation",
                config_entry=mock_config_entry,
                suggested_object_id="kept_dusk_elevation",
            ),
            registry.async_get_or_create(
                "number",
                DOMAIN,
                f"{own}_dusk_coast_outside_gap",
                config_entry=mock_config_entry,
                suggested_object_id="kept_dusk_gap",
            ),
            # The retired dusk store key as a sensor: not a number, kept.
            registry.async_get_or_create(
                "sensor", DOMAIN, f"{own}_{RETIRED_DUSK_SETTING}", config_entry=mock_config_entry
            ),
        ]
        await _setup(hass, mock_config_entry)
        for reg_entry in kept:
            still = registry.async_get(reg_entry.entity_id)
            assert still is not None
            assert still.unique_id == reg_entry.unique_id

    @pytest.mark.asyncio
    async def test_it_is_idempotent(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        mock_config_entry.add_to_hass(hass)
        registry = er.async_get(hass)
        self._retired(
            registry, mock_config_entry, f"{mock_config_entry.entry_id}_x_boost"
        )
        assert async_remove_retired_numbers(hass, mock_config_entry) == 1
        assert async_remove_retired_numbers(hass, mock_config_entry) == 0
        await _setup(hass, mock_config_entry)
        before = {e.entity_id for e in registry.entities.values()}
        await hass.config_entries.async_reload(mock_config_entry.entry_id)
        await hass.async_block_till_done()
        assert {e.entity_id for e in registry.entities.values()} == before
        assert registry.async_get(NUMBER) is not None

    @pytest.mark.asyncio
    async def test_a_room_without_one_sets_up_as_before(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        mock_config_entry.add_to_hass(hass)
        assert async_remove_retired_numbers(hass, mock_config_entry) == 0
        await _setup(hass, mock_config_entry)
        assert float(hass.states.get(NUMBER).state) == 0.0


async def _setup(hass: HomeAssistant, entry) -> list:
    calls: list = []
    register_climate(hass, calls)
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.office_temperature", "26.0")
    hass.states.async_set("sensor.office_humidity", "65.0")
    hass.states.async_set("climate.office_ac", "off")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return calls
