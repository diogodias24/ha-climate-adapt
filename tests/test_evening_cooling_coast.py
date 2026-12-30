# SPDX-License-Identifier: Apache-2.0
"""The evening cooling coast (the dusk start of night coast) only ever holds cooling back.

A room on the heating side, a unit running heat or a room under the comfort temperature
(the one with the comfort offset applied), is never held by it: the offset applies, heat
starts where it normally does and nothing says "Coasting". On the cooling side nothing
differs from before. Tc is pinned (Hybrid) so every edge is a fixed number:
Tc 22.2, heat edge Tc - 1.0, comfort offset +1.0 in the evening tests (Tc 23.2 with it).

``tests/fixtures/evening_cooling_coast_golden.json`` holds one hash per group of decisions
taken with the ladder as it was before this change. Every decision outside the dusk
window, with the switch off, or on the cooling side must still hash the same; the ones
the change is allowed to move are exactly the dusk-window ticks on the heating side.
To rebuild it (only for a change meant to move such a decision), run ``grid_hashes``
against the old ladder and write the result.
"""

from __future__ import annotations

import hashlib
import json
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from unittest.mock import patch

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.climate_adapt.comfort import OFFSET_COAST, OFFSET_NONE
from custom_components.climate_adapt.const import DOMAIN, STORAGE_VERSION
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.night_coast import (
    DUSK_HEATING_SIDE_EXIT_K,
    DuskSettings,
    on_heating_side,
    read_dusk,
)

from .comfort_helpers import FULL_UNIT, decide, prepare_live, register_climate, set_room

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

CLIMATE = "climate.office_ac"
SUN = "sun.sun"
TC = 22.2
OFFSET = 1.0
TC_EFF = TC + OFFSET
HEAT_START = 22.0
GOLDEN = Path(__file__).parent / "fixtures" / "evening_cooling_coast_golden.json"
NOON = "2031-12-03T12:00:00+00:00"
EVENING = "2031-12-03T16:00:00+00:00"
DUSK_SKY = ("above_horizon", {"elevation": 8.0, "rising": False})
DAY_SKY = ("above_horizon", {"elevation": 40.0, "rising": False})
MORNING_SKY = ("above_horizon", {"elevation": 8.0, "rising": True})
NIGHT_SKY = ("below_horizon", {"elevation": -10.0, "rising": False})
COLD_OUTSIDE = 12.0


def _outside(coordinator: ClimateAdaptCoordinator, value: float | None) -> Any:
    return patch.object(coordinator, "usable_outside_temp", return_value=value)


def _sky(hass: HomeAssistant, sky: tuple[str, dict[str, Any]]) -> None:
    hass.states.async_set(SUN, sky[0], sky[1])


@pytest.fixture
def calls(hass: HomeAssistant) -> list:
    recorded: list = []
    register_climate(hass, recorded)
    return recorded


@pytest.fixture
def office(hass, mock_config_entry, calls, freezer):
    mock_config_entry.add_to_hass(hass)
    freezer.move_to(EVENING)
    coordinator = ClimateAdaptCoordinator(hass, mock_config_entry)
    coordinator.recovery_hold_minutes = 0
    prepare_live(coordinator, target=TC, room=24.0)
    coordinator.heat_dead_zone = 0.0
    coordinator.heat_start_below = 1.0
    coordinator.comfort_offset = OFFSET
    hass.states.async_set("sensor.office_temperature", "24.0")
    hass.states.async_set("sensor.office_humidity", "50.0")
    _sky(hass, DUSK_SKY)
    yield coordinator
    coordinator.async_stop_periodic()


async def _tick(
    hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, room: float, unit: str = "off"
) -> None:
    set_room(hass, coordinator, room)
    coordinator.last_adaptation = None
    with _outside(coordinator, COLD_OUTSIDE):
        await decide(hass, coordinator, unit, FULL_UNIT)


def _sent(calls: list) -> list[str]:
    return [c.data.get("hvac_mode") or c.service for c in calls]


class TestTheHeatingSide:
    """Test matrix rows 1 and 3: dusk window, the room needs heat."""

    @pytest.mark.asyncio
    async def test_a_room_under_the_comfort_temperature_heats_from_the_normal_start(
        self, hass, office, calls
    ) -> None:
        # Tc 23.2 with the offset, heat starts under 22.0: a room at 21.5 is heated.
        # With the offset dropped (Tc 22.2, start 21.0) it would be left alone.
        await _tick(hass, office, 21.5)
        view = office.comfort
        assert _sent(calls) == ["heat"]
        assert view["comfort_temperature"] == TC_EFF
        assert view["heat_starts_below"] == pytest.approx(HEAT_START)
        assert view["comfort_offset"]["applied"] == OFFSET
        assert view["comfort_offset"]["not_applied"] == OFFSET_NONE
        assert "Coasting" not in view["reason"]

    @pytest.mark.asyncio
    async def test_dusk_does_not_hold_on_the_heating_side_and_says_why(
        self, hass, office
    ) -> None:
        await _tick(hass, office, 21.5)
        view = office.comfort["night_coast"]
        assert (view["dusk"], view["dusk_heating_side"], view["active"]) == (False, True, False)
        assert office._dusk_active is False

    @pytest.mark.asyncio
    async def test_the_heat_start_is_the_daytime_value(self, hass, office) -> None:
        await _tick(hass, office, 21.5)
        at_dusk = {k: office.comfort[k] for k in ("heat_starts_below", "band_low", "band_high")}
        _sky(hass, DAY_SKY)
        await _tick(hass, office, 21.5)
        by_day = {k: office.comfort[k] for k in ("heat_starts_below", "band_low", "band_high")}
        assert at_dusk == by_day

    @pytest.mark.asyncio
    async def test_a_room_just_under_the_comfort_temperature_is_not_coasted(
        self, hass, office
    ) -> None:
        await _tick(hass, office, TC_EFF - 0.1)
        assert office.comfort["night_coast"]["dusk"] is False
        assert office.comfort["comfort_temperature"] == TC_EFF
        assert "Coasting" not in office.comfort["reason"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("room", [21.4, 22.0, 23.0, 24.0])
    async def test_a_unit_running_heat_is_not_stopped_early_by_the_coast(
        self, hass, office, calls, room: float
    ) -> None:
        # Room 21.4 is inside the band and under the heat setpoint (Tc 23.2 - 0.5):
        # the heat keeps running. Above it the normal ladder decides, not the coast.
        await _tick(hass, office, room, "heat")
        assert office.comfort["night_coast"]["dusk"] is False
        assert "Coasting" not in office.comfort["reason"]
        assert office.comfort["comfort_offset"]["applied"] == OFFSET
        if room < TC_EFF - 0.5:
            assert office.comfort["action"] == "heat"
            assert "turn_off" not in _sent(calls)


class TestTheCoolingSide:
    """Test matrix rows 2 and 4: dusk window, the room is warm."""

    @pytest.mark.asyncio
    async def test_a_warm_room_is_not_cooled_and_the_offset_is_dropped_as_before(
        self, hass, office, calls
    ) -> None:
        await _tick(hass, office, 24.0)
        view = office.comfort
        assert "heat" not in _sent(calls)
        assert "cool" not in _sent(calls)
        assert view["reason"].startswith("Coasting: evening cooling coast (sun 8.0 deg, outside")
        assert view["night_coast"]["dusk"] is True
        assert view["night_coast"]["dusk_heating_side"] is False
        assert view["comfort_temperature"] == TC
        assert view["comfort_offset"]["not_applied"] == OFFSET_COAST

    @pytest.mark.asyncio
    async def test_the_coast_fan_step_runs_as_before(self, hass, office, calls) -> None:
        await _tick(hass, office, 24.0)
        assert _sent(calls) == ["fan_only", "set_fan_mode"]
        assert "Coast fan step" in office.comfort["reason"]

    @pytest.mark.asyncio
    async def test_a_unit_that_is_cooling_is_coasted_off_as_before(
        self, hass, office
    ) -> None:
        await _tick(hass, office, 23.5, "cool")
        assert office.comfort["reason"].startswith("Coasting: evening cooling coast")
        assert office.comfort["night_coast"]["active"] is True
        assert office.comfort["comfort_temperature"] == TC

    @pytest.mark.asyncio
    async def test_a_room_exactly_at_the_comfort_temperature_is_on_the_cooling_side(
        self, hass, office
    ) -> None:
        await _tick(hass, office, TC_EFF)
        assert office.comfort["night_coast"]["dusk"] is True
        assert office.comfort["night_coast"]["dusk_heating_side"] is False

    @pytest.mark.asyncio
    async def test_a_negative_offset_judges_the_side_against_the_lowered_tc(
        self, hass, office
    ) -> None:
        office.comfort_offset = -1.0
        await _tick(hass, office, 21.5)  # over Tc_eff 21.2: cooling side
        assert office.comfort["night_coast"]["dusk"] is True
        await _tick(hass, office, 21.0)  # under it: heating side
        assert office.comfort["night_coast"]["dusk"] is False
        assert office.comfort["comfort_offset"]["applied"] == -1.0


class TestTheEdge:
    """Test matrix row 4 of the contract: no flip at the comfort temperature."""

    @pytest.mark.asyncio
    async def test_a_room_hovering_at_the_comfort_temperature_does_not_flip_the_coast(
        self, hass, office, calls
    ) -> None:
        seen = []
        for room in (TC_EFF + 0.1, TC_EFF - 0.1) * 6:
            await _tick(hass, office, room)
            seen.append(office.comfort["night_coast"]["dusk"])
        # Cooling side first, then the heating side holds for every later tick.
        assert seen == [True] + [False] * 11
        assert "cool" not in _sent(calls)

    @pytest.mark.asyncio
    async def test_the_heating_side_is_left_only_above_the_exit_margin(
        self, hass, office
    ) -> None:
        await _tick(hass, office, TC_EFF - 0.1)
        for room in (TC_EFF, TC_EFF + DUSK_HEATING_SIDE_EXIT_K - 0.1):
            await _tick(hass, office, room)
            assert office.comfort["night_coast"]["dusk"] is False
        await _tick(hass, office, TC_EFF + DUSK_HEATING_SIDE_EXIT_K)
        assert office.comfort["night_coast"]["dusk"] is True
        assert office.comfort["comfort_temperature"] == TC

    @pytest.mark.asyncio
    async def test_the_heating_side_forgets_the_hysteresis_of_dusk(self, hass, office) -> None:
        # Dusk holds at 9 deg, is vetoed on the heating side, and then has to be entered
        # afresh: 11 deg is inside the loosened exit (13) but not under the entry (10).
        _sky(hass, ("above_horizon", {"elevation": 9.0, "rising": False}))
        await _tick(hass, office, 24.0)
        assert office.comfort["night_coast"]["dusk"] is True
        await _tick(hass, office, 21.5)
        assert office._dusk_active is False
        _sky(hass, ("above_horizon", {"elevation": 11.0, "rising": False}))
        await _tick(hass, office, 24.0)
        assert office.comfort["night_coast"]["dusk"] is False
        assert office.comfort["comfort_temperature"] == TC_EFF

    @pytest.mark.asyncio
    async def test_dusk_that_is_not_vetoed_keeps_its_own_hysteresis(self, hass, office) -> None:
        _sky(hass, ("above_horizon", {"elevation": 9.0, "rising": False}))
        await _tick(hass, office, 24.0)
        _sky(hass, ("above_horizon", {"elevation": 11.0, "rising": False}))
        await _tick(hass, office, 24.0)
        assert office.comfort["night_coast"]["dusk"] is True


class TestOutsideTheChange:
    """Test matrix row 6, and night: not touched by this change."""

    @pytest.mark.asyncio
    async def test_with_the_switch_off_nothing_coasts_and_the_offset_applies(
        self, hass, office, calls
    ) -> None:
        office.dusk_coast_enabled = False
        await _tick(hass, office, 21.5)
        assert _sent(calls) == ["heat"]
        assert office.comfort["night_coast"]["dusk_heating_side"] is False
        assert office.comfort["comfort_offset"]["applied"] == OFFSET

    @pytest.mark.asyncio
    async def test_at_night_the_offset_is_still_dropped_whatever_the_room_needs(
        self, hass, office
    ) -> None:
        _sky(hass, NIGHT_SKY)
        await _tick(hass, office, 21.5)
        assert office.comfort["comfort_offset"]["not_applied"] == OFFSET_COAST
        assert office.comfort["night_coast"]["dusk_heating_side"] is False

    @pytest.mark.asyncio
    async def test_with_night_coast_off_the_memory_is_cleared(self, hass, office) -> None:
        await _tick(hass, office, 21.5)
        assert office._dusk_heating_side is True
        office.night_coast_enabled = False
        await _tick(hass, office, 21.5)
        assert (office._dusk_active, office._dusk_heating_side) == (False, False)

    @pytest.mark.asyncio
    async def test_after_the_dusk_window_the_side_memory_is_forgotten(self, hass, office) -> None:
        await _tick(hass, office, 21.5)
        assert office._dusk_heating_side is True
        _sky(hass, DAY_SKY)
        await _tick(hass, office, 21.5)
        assert office._dusk_heating_side is False


class TestThePureParts:
    SETTINGS = DuskSettings(True, 10.0, 2.0)
    SKY: ClassVar[dict[str, Any]] = {
        "sun_state": "above_horizon",
        "rising": False,
        "elevation": 5.0,
        "room": 21.0,
        "outside": 15.0,
        "was_active": False,
    }

    def test_dusk_that_would_hold_is_vetoed_on_the_heating_side(self) -> None:
        reading = read_dusk(self.SETTINGS, **self.SKY, heating_side=True)
        assert (reading.holds, reading.heating_side) == (False, True)
        assert reading.note is None

    def test_the_default_leaves_dusk_as_it_was(self) -> None:
        reading = read_dusk(self.SETTINGS, **self.SKY)
        assert (reading.holds, reading.heating_side) == (True, False)

    def test_a_veto_is_only_reported_where_dusk_would_have_held(self) -> None:
        sky = {**self.SKY, "elevation": 45.0}
        reading = read_dusk(self.SETTINGS, **sky, heating_side=True)
        assert (reading.holds, reading.heating_side) == (False, False)

    def test_a_missing_gap_is_no_veto(self) -> None:
        sky = {**self.SKY, "outside": None}
        assert read_dusk(self.SETTINGS, **sky, heating_side=True).heating_side is False

    @pytest.mark.parametrize(
        ("unit_heating", "room", "was", "expected"),
        [
            (True, 30.0, False, True),
            (False, 22.9, False, True),
            (False, 23.0, False, False),
            (False, 23.0, True, True),
            (False, 23.0 + DUSK_HEATING_SIDE_EXIT_K - 0.01, True, True),
            (False, 23.0 + DUSK_HEATING_SIDE_EXIT_K, True, False),
        ],
    )
    def test_the_side_is_the_unit_or_the_room_under_tc(
        self, unit_heating: bool, room: float, was: bool, expected: bool
    ) -> None:
        assert (
            on_heating_side(unit_heating=unit_heating, room=room, tc=23.0, was_heating_side=was)
            is expected
        )

    @pytest.mark.parametrize(("above_tc", "expected"), [(0.29, True), (0.31, False)])
    def test_the_exit_margin_is_three_tenths_of_a_kelvin(
        self, above_tc: float, expected: bool
    ) -> None:
        room = TC_EFF + above_tc
        assert (
            on_heating_side(unit_heating=False, room=room, tc=TC_EFF, was_heating_side=True)
            is expected
        )


class TestTheStoreAndTheNames:
    """Test matrix row 7: what a store of the old release wrote lands in the renamed entities."""

    STORED: ClassVar[dict[str, Any]] = {
        "dusk_coast_enabled": False,
        "dusk_coast_sun_elevation": 12.0,
        "dusk_coast_outside_gap": 3.5,
    }

    @pytest.mark.asyncio
    async def test_a_store_written_before_the_rename_keeps_its_values(
        self, hass, hass_storage, mock_config_entry
    ) -> None:
        key = f"{DOMAIN}_{mock_config_entry.entry_id}"
        hass_storage[key] = {
            "version": STORAGE_VERSION,
            "minor_version": 1,
            "key": key,
            "data": dict(self.STORED),
        }
        old_ids = {
            ("switch", "dusk_coast"): "switch.office_dusk_coast",
            ("number", "dusk_coast_sun_elevation"): "number.office_dusk_coast_sun_elevation",
            ("number", "dusk_coast_outside_gap"): "number.office_dusk_coast_outside_gap",
        }
        mock_config_entry.add_to_hass(hass)
        registry = er.async_get(hass)
        for (domain, suffix), entity_id in old_ids.items():
            registry.async_get_or_create(
                domain,
                DOMAIN,
                f"{mock_config_entry.entry_id}_{suffix}",
                config_entry=mock_config_entry,
                suggested_object_id=entity_id.split(".", 1)[1],
            )
        register_climate(hass, [])
        hass.states.async_set("sensor.office_temperature", "26.0")
        hass.states.async_set("sensor.office_humidity", "65.0")
        hass.states.async_set(CLIMATE, "off")
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

        for (domain, suffix), entity_id in old_ids.items():
            entry = registry.async_get_entity_id(
                domain, DOMAIN, f"{mock_config_entry.entry_id}_{suffix}"
            )
            assert entry == entity_id, "the registered entity id must not move"
        assert hass.states.get("switch.office_dusk_coast").state == "off"
        assert float(hass.states.get("number.office_dusk_coast_sun_elevation").state) == 12.0
        assert float(hass.states.get("number.office_dusk_coast_outside_gap").state) == 3.5
        names = {
            entity_id: hass.states.get(entity_id).attributes["friendly_name"]
            for entity_id in old_ids.values()
        }
        assert all("Evening Cooling Coast" in name for name in names.values())
        assert not any("Dusk" in name for name in names.values())

    def test_the_stored_keys_and_unique_ids_are_the_ones_the_old_release_wrote(self) -> None:
        source = Path("custom_components/climate_adapt")
        coordinator = (source / "coordinator.py").read_text()
        for key in self.STORED:
            assert f'"{key}": self.{key}' in coordinator
        assert 'f"{entry.entry_id}_dusk_coast"' in (source / "switch.py").read_text()
        assert 'f"{entry.entry_id}_{spec.group}_{spec.key}"' in (source / "number.py").read_text()
        assert 'group = "dusk_coast"' not in (source / "number.py").read_text()

    def test_no_user_facing_text_says_dusk_coast_any_more(self) -> None:
        text = Path("custom_components/climate_adapt/translations/en.json").read_text()
        assert "Dusk Coast" not in text
        assert "dusk outside gap" not in text


# --- Row 5: the grid against the ladder as it was -----------------------------------------

GRID_ROOMS = [18.0 + 0.5 * i for i in range(17)]
GRID_UNITS = ("off", "heat", "cool", "fan_only")
GRID_SKIES = {
    "day": DAY_SKY,
    "dusk": DUSK_SKY,
    "morning": MORNING_SKY,
    "night": NIGHT_SKY,
}
GRID_OFFSETS = (-1.0, 0.0, 1.0)
GRID_OUTSIDE = (6.0, 12.0, 21.0)
GRID_SWITCH = (True, False)


def _vetoed(
    *, sky: str, switch: bool, room: float, outside: float, unit: str, offset: float
) -> bool:
    """The dusk-window ticks on the heating side: the only ones the change may move."""
    if sky != "dusk" or not switch or room - outside < 2.0:
        return False
    return unit == "heat" or room < TC + offset


def _fingerprint(office: ClimateAdaptCoordinator, evaluation: Any) -> str:
    decision, band = evaluation.decision, evaluation.band
    return repr(
        (
            decision.action,
            decision.setpoint,
            decision.fan_mode,
            decision.reason,
            decision.advice,
            decision.refusal,
            decision.send,
            decision.row,
            decision.dwell_remaining_min,
            decision.state,
            decision.coast,
            (band.tc, band.low, band.high, band.heat_start, band.cool_start, band.heat_edge),
            office.comfort["comfort_offset"],
        )
    ).replace("evening cooling coast", "dusk")


async def grid_hashes(
    hass: HomeAssistant, office: ClimateAdaptCoordinator
) -> tuple[dict[str, str], int]:
    """One hash per group over every unchanged tick, and how many ticks the change may move."""
    hashes: dict[str, hashlib._Hash] = {}
    moved = 0
    for sky, switch, unit, offset, outside in product(
        GRID_SKIES, GRID_SWITCH, GRID_UNITS, GRID_OFFSETS, GRID_OUTSIDE
    ):
        _sky(hass, GRID_SKIES[sky])
        office.dusk_coast_enabled = switch
        office.comfort_offset = offset
        hass.states.async_set(CLIMATE, unit, FULL_UNIT)
        group = hashlib.sha256()
        for room in GRID_ROOMS:
            if _vetoed(
                sky=sky, switch=switch, room=room, outside=outside, unit=unit, offset=offset
            ):
                moved += 1
                continue
            set_room(hass, office, room)
            office._dusk_active = False
            office._dusk_heating_side = False
            with _outside(office, outside):
                evaluation = office._evaluate_comfort(
                    dt_util.utcnow(), hass.states.get(CLIMATE), shadow=False, allow_stale=False
                )
            assert evaluation is not None
            group.update(_fingerprint(office, evaluation).encode())
        hashes[f"{sky}/{int(switch)}/{unit}/{offset}/{outside}"] = group
    return {key: value.hexdigest()[:16] for key, value in hashes.items()}, moved


@pytest.mark.asyncio
async def test_every_decision_off_the_heating_side_is_what_it_was(hass, office) -> None:
    expected = json.loads(GOLDEN.read_text())
    actual, moved = await grid_hashes(hass, office)
    assert moved == expected["moved"], "the grid is not the one the hashes were taken on"
    changed = sorted(key for key, value in actual.items() if value != expected["groups"][key])
    assert changed == [], f"decisions moved outside the heating side of the dusk window: {changed}"
    assert sorted(actual) == sorted(expected["groups"])
