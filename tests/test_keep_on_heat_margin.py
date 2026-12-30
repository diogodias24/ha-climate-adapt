# SPDX-License-Identifier: Apache-2.0
"""Keep On heat margin: Keep Climate On holds heat a little over the comfort temperature.

Tc is 22.2 unless a test says otherwise: band 20.2 - 23.7, heat setpoint 21.5, cooling
starts over 23.0. Without a margin a heating unit is turned off the moment the room is
over Tc. With a margin of 0.5 it is held until the room is over 22.7. Only heat is held
longer: cooling, coast, the direction guard and the fresh-air pause are what they were.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest
from homeassistant.util import dt as dt_util

from custom_components.climate_adapt.comfort import (
    DEFAULT_KEEP_ON_HEAT_MARGIN_C,
    HUMIDITY_HUMID,
    HUMIDITY_NORMAL,
    KEEP_ON_HEAT_MARGIN_MAX_C,
    KEEP_ON_HEAT_MARGIN_MIN_C,
    KEEP_ON_HEAT_MARGIN_STEP_C,
    comfort_band,
)
from custom_components.climate_adapt.const import DOMAIN
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.decision import (
    ACTION_COOL,
    ACTION_DRY,
    ACTION_FAN,
    ACTION_HEAT,
    ACTION_OFF,
    KEEP_ON_MARGIN_GAP_C,
    Decision,
    DecisionInputs,
    DecisionState,
    decide,
    effective_keep_on_margin,
    opposes_room,
)
from custom_components.climate_adapt.night_coast import CoastInputs
from custom_components.climate_adapt.outcome import unit_matches

from .comfort_helpers import FULL_UNIT, prepare_live, register_climate
from .comfort_helpers import decide as drive

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

NOW = datetime(2031, 12, 3, 22, 0, tzinfo=UTC)
TC = 22.2
NUMBER = f"number.{DOMAIN.lower()}_keep_on_heat_margin"
LONG_AGO = NOW - timedelta(hours=10)
NIGHT = CoastInputs(night=True, forecast_min=5.0, forecast_hours=8, ceiling=25.0, margin=0.0)

HEATING = DecisionState(running=ACTION_HEAT, last_run=ACTION_HEAT, last_direction_change=LONG_AGO)
COOLING = DecisionState(running=ACTION_COOL, last_run=ACTION_COOL, last_direction_change=LONG_AGO)


def _go(
    room: float,
    margin: float | None = None,
    state: DecisionState = HEATING,
    *,
    keep_on: bool = True,
    tc: float = TC,
    idle: bool = False,
    humidity: str = HUMIDITY_NORMAL,
    coast: CoastInputs | None = None,
    commands_unit: bool = True,
) -> Decision:
    extra = {} if margin is None else {"keep_on_heat_margin": margin}
    return decide(
        DecisionInputs(
            now=NOW,
            room_temp=room,
            band=comfort_band(tc, idle),
            humidity=humidity,
            unit_running=state.running is not None,
            keep_on=keep_on,
            commands_unit=commands_unit,
            coast=coast,
            **extra,
        ),
        state,
    )


def _held(decision: Decision) -> bool:
    """The unit is left as it is: no off, nothing sent."""
    return decision.action == ACTION_OFF and not decision.send


def _turned_off(decision: Decision) -> bool:
    return decision.action == ACTION_OFF and decision.send


class TestTheNumberRange:
    def test_default_range_and_step(self) -> None:
        assert DEFAULT_KEEP_ON_HEAT_MARGIN_C == 0.0
        assert KEEP_ON_HEAT_MARGIN_MIN_C == 0.0
        assert KEEP_ON_HEAT_MARGIN_MAX_C == 1.5
        assert KEEP_ON_HEAT_MARGIN_STEP_C == 0.1


class TestHeatIsHeldOverComfort:
    """Rows 2 and 3 of the plan: held up to Tc + margin, off over it."""

    @pytest.mark.parametrize("room", [22.2, 22.3, 22.5, 22.69])
    def test_held_up_to_the_margin(self, room: float) -> None:
        assert _held(_go(room, 0.5))

    @pytest.mark.parametrize("room", [22.71, 22.8, 22.9, 23.0])
    def test_off_over_the_margin(self, room: float) -> None:
        assert _turned_off(_go(room, 0.5))

    def test_a_zero_margin_turns_it_off_right_over_comfort(self) -> None:
        assert _turned_off(_go(22.3, 0.0))
        assert _turned_off(_go(22.3))

    @pytest.mark.parametrize("margin", [0.1, 0.5, 0.7])
    def test_the_edge_is_comfort_plus_margin(self, margin: float) -> None:
        edge = TC + margin
        assert _held(_go(round(edge - 0.02, 2), margin))
        assert _turned_off(_go(round(edge + 0.02, 2), margin))

    @pytest.mark.parametrize("room", [16.0, 19.0, 20.2, 21.0, 21.5, 22.0, 22.2])
    def test_at_and_under_comfort_nothing_changes(self, room: float) -> None:
        assert _go(room, 0.5) == _go(room, 0.0)

    def test_the_heat_run_under_the_setpoint_still_runs(self) -> None:
        for room in (19.0, 20.5, 21.4):
            held = _go(room, 0.5)
            assert held == _go(room, 0.0)
            assert held.action == ACTION_HEAT
            assert held.setpoint == 21.5

    @pytest.mark.parametrize("keep_on", [False])
    @pytest.mark.parametrize("room", [22.1, 22.3, 22.5, 22.8, 23.5])
    def test_with_keep_climate_on_off_the_margin_is_ignored(
        self, room: float, keep_on: bool
    ) -> None:
        assert _go(room, 0.5, keep_on=keep_on) == _go(room, 0.0, keep_on=keep_on)
        assert _go(room, 1.5, keep_on=keep_on) == _go(room, None, keep_on=keep_on)

    def test_a_shadow_room_never_commands_the_unit(self) -> None:
        assert not _go(22.8, 0.5, commands_unit=False).send
        assert _go(22.3, 0.5, commands_unit=False) == _go(22.3, 0.0, commands_unit=False)


class TestTheCap:
    """Row 4: the hold never reaches the cooling start."""

    def test_the_cap_is_a_tenth_under_the_cooling_start(self) -> None:
        band = comfort_band(TC)
        assert KEEP_ON_MARGIN_GAP_C == 0.1
        assert effective_keep_on_margin(band, 1.5, True) == pytest.approx(0.7)
        assert effective_keep_on_margin(band, 0.7, True) == pytest.approx(0.7)
        assert effective_keep_on_margin(band, 0.5, True) == 0.5

    def test_a_widened_start_lifts_the_cap(self) -> None:
        band = comfort_band(TC, motion_idle=True)
        assert band.cool_start > comfort_band(TC).cool_start
        cap = band.cool_start - band.tc - KEEP_ON_MARGIN_GAP_C
        assert effective_keep_on_margin(band, 1.5, True) == 1.5
        assert effective_keep_on_margin(band, 9.0, True) == pytest.approx(cap)

    def test_off_when_keep_climate_on_is_off(self) -> None:
        assert effective_keep_on_margin(comfort_band(TC), 0.5, False) == 0.0

    @pytest.mark.parametrize("margin", [0.0, -1.0, float("nan")])
    def test_no_margin_is_no_hold(self, margin: float) -> None:
        assert effective_keep_on_margin(comfort_band(TC), margin, True) == 0.0

    def test_the_room_at_the_cap_is_held_and_just_over_it_is_not(self) -> None:
        assert _held(_go(22.89, 1.5))
        assert _turned_off(_go(22.91, 1.5))

    @pytest.mark.parametrize("idle", [False, True])
    @pytest.mark.parametrize("tc", [21.0, 22.2, 24.0])
    def test_heat_is_never_held_where_cooling_starts(self, idle: bool, tc: float) -> None:
        band = comfort_band(tc, idle)
        for margin, step in product((0.0, 0.5, 1.0, 1.5), range(120)):
            room = round(tc + step * 0.05, 2)
            decision = _go(room, margin, tc=tc, idle=idle)
            if room >= band.cool_start - 1e-9:
                assert not _held(decision), f"held at {room} with margin {margin}"
            effective = effective_keep_on_margin(band, margin, True)
            assert effective < band.cool_start - band.tc
            assert effective >= 0.0


class TestWhatTheMarginDoesNotTouch:
    """Rows 5 and 7 on the ladder: cooling, coast, dry and the guard are as they were."""

    COOL_SIDE: ClassVar[dict[str, DecisionState]] = {
        "off": DecisionState(),
        "off_after_cool": DecisionState(
            last_run=ACTION_COOL, last_direction_change=NOW - timedelta(minutes=30)
        ),
        "cool": COOLING,
        "dry_after_cool": DecisionState(
            running=ACTION_DRY, last_run=ACTION_COOL, last_direction_change=LONG_AGO
        ),
        "fan_after_cool": DecisionState(
            running=ACTION_FAN,
            fan_since=NOW - timedelta(minutes=10),
            fan_start_temp=24.0,
            last_run=ACTION_COOL,
            last_direction_change=LONG_AGO,
        ),
        "off_after_heat": DecisionState(last_run=ACTION_HEAT, last_direction_change=LONG_AGO),
    }

    @pytest.mark.parametrize("coast", [None, NIGHT], ids=["day", "night_coast"])
    @pytest.mark.parametrize("keep_on", [False, True])
    def test_every_state_that_is_not_a_heat_hold_is_identical(
        self, coast: CoastInputs | None, keep_on: bool
    ) -> None:
        for name, state in self.COOL_SIDE.items():
            for room, humidity in product(
                [round(17.0 + 0.1 * i, 1) for i in range(100)], (HUMIDITY_NORMAL, HUMIDITY_HUMID)
            ):
                with_margin = _go(room, 0.5, state, keep_on=keep_on, coast=coast, humidity=humidity)
                without = _go(room, 0.0, state, keep_on=keep_on, coast=coast, humidity=humidity)
                assert with_margin == without, f"{name} at {room}"

    def test_a_cooling_unit_is_still_turned_off_under_comfort(self) -> None:
        assert _turned_off(_go(21.9, 0.5, COOLING))

    def test_coast_stops_a_cooling_unit_as_before(self) -> None:
        stop = _go(22.5, 0.5, COOLING, coast=NIGHT)
        assert stop == _go(22.5, 0.0, COOLING, coast=NIGHT)

    def test_a_humid_room_still_dries_before_it_holds(self) -> None:
        decision = _go(22.3, 0.5, humidity=HUMIDITY_HUMID)
        assert decision.action == ACTION_DRY
        assert decision == _go(22.3, 0.0, humidity=HUMIDITY_HUMID)

    def test_the_direction_guard_still_refuses_a_change_to_heat(self) -> None:
        stopped_cooling = self.COOL_SIDE["off_after_cool"]
        cold = _go(19.0, 0.5, stopped_cooling)
        assert cold.refusal is not None
        assert cold == _go(19.0, 0.0, stopped_cooling)

    def test_the_heat_setpoint_is_not_moved(self) -> None:
        assert _go(21.0, 1.5).setpoint == _go(21.0, 0.0).setpoint == 21.5


class TestLeavingDryOrFan:
    """The margin holds only a heating unit: leaving dry or fan after heat is as without it."""

    @staticmethod
    def _after_heat(running: str) -> DecisionState:
        return DecisionState(
            running=running,
            fan_since=NOW - timedelta(minutes=10) if running == ACTION_FAN else None,
            fan_start_temp=24.0 if running == ACTION_FAN else None,
            last_run=ACTION_HEAT,
            last_direction_change=LONG_AGO,
        )

    @pytest.mark.parametrize("running", [ACTION_DRY, ACTION_FAN])
    @pytest.mark.parametrize("room", [22.21, 22.3, 22.4, 22.5, 22.69, 22.7])
    def test_inside_the_margin_it_is_turned_off(self, running: str, room: float) -> None:
        decision = _go(room, 0.5, self._after_heat(running))
        assert _turned_off(decision)
        assert decision.setpoint is None

    @pytest.mark.parametrize("running", [ACTION_DRY, ACTION_FAN])
    @pytest.mark.parametrize("margin", [0.1, 0.5, 1.5])
    def test_every_room_decides_as_it_does_without_a_margin(
        self, running: str, margin: float
    ) -> None:
        state = self._after_heat(running)
        for room, humidity in product(
            [round(19.0 + 0.05 * i, 2) for i in range(100)], (HUMIDITY_NORMAL, HUMIDITY_HUMID)
        ):
            assert _go(room, margin, state, humidity=humidity) == _go(
                room, 0.0, state, humidity=humidity
            ), f"{running} at {room}"

    @pytest.mark.parametrize("running", [ACTION_DRY, ACTION_FAN])
    def test_the_reason_does_not_name_the_margin(self, running: str) -> None:
        reason = _go(22.4, 0.5, self._after_heat(running)).reason
        assert "margin" not in reason
        assert "(22.2 C): turning the unit off." in reason


class TestTheReason:
    def test_the_hold_says_why_and_up_to_where(self) -> None:
        reason = _go(22.3, 0.5).reason
        assert "Keep Climate On holds heat until the room is over 22.7 C" in reason
        assert "0.5 K" in reason

    def test_the_hold_says_the_capped_figure(self) -> None:
        assert "until the room is over 22.9 C" in _go(22.3, 1.5).reason
        assert "0.7 K" in _go(22.3, 1.5).reason

    def test_the_turn_off_over_the_margin_names_the_margin(self) -> None:
        reason = _go(22.8, 0.5).reason
        assert "turning the unit off" in reason
        assert "22.7 C" in reason
        assert "margin" in reason

    def test_no_margin_reads_as_it_always_did(self) -> None:
        reason = _go(22.3, 0.0).reason
        assert reason.endswith("above the comfort temperature (22.2 C): turning the unit off.")
        assert "margin" not in reason
        assert _go(22.3, 0.0).reason == _go(22.3).reason

    def test_a_hold_under_comfort_says_nothing_of_the_margin(self) -> None:
        assert "margin" not in _go(22.0, 0.5).reason


class TestOutcome:
    """The unit's mode is compared with the decision: held heat is not a mismatch."""

    def test_heat_inside_the_margin_matches_an_off_decision(self) -> None:
        assert unit_matches(ACTION_OFF, "heat", room=22.3, tc=TC, keep_on=True, heat_margin=0.5)
        assert unit_matches(ACTION_OFF, "heat", room=22.3, tc=TC, keep_on=True) is False

    def test_heat_over_the_margin_does_not(self) -> None:
        assert (
            unit_matches(ACTION_OFF, "heat", room=22.8, tc=TC, keep_on=True, heat_margin=0.5)
            is False
        )

    def test_cool_is_not_helped_by_the_margin(self) -> None:
        assert (
            unit_matches(ACTION_OFF, "cool", room=21.9, tc=TC, keep_on=True, heat_margin=0.5)
            is False
        )


class TestOpposesRoom:
    def test_the_margin_only_moves_the_heat_edge(self) -> None:
        assert opposes_room(ACTION_HEAT, 22.5, TC) is True
        assert opposes_room(ACTION_HEAT, 22.5, TC, 0.5) is False
        assert opposes_room(ACTION_HEAT, 22.8, TC, 0.5) is True
        assert opposes_room(ACTION_COOL, 21.9, TC, 0.5) is True
        assert opposes_room(ACTION_COOL, 22.5, TC, 0.5) is False
        assert opposes_room(ACTION_DRY, 25.0, TC, 0.5) is False
        assert opposes_room(None, 25.0, TC, 0.5) is False


# --- On a running room ---------------------------------------------------------------

HEAT_UNIT = {**FULL_UNIT, "temperature": 21.5}


@pytest.fixture
def coordinator(hass: HomeAssistant, mock_config_entry) -> ClimateAdaptCoordinator:
    mock_config_entry.add_to_hass(hass)
    return ClimateAdaptCoordinator(hass, mock_config_entry)


@pytest.fixture
def calls(hass: HomeAssistant) -> list[ServiceCall]:
    recorded: list[ServiceCall] = []
    register_climate(hass, recorded)
    return recorded


def _pin_heat(coordinator: ClimateAdaptCoordinator, room: float) -> None:
    prepare_live(
        coordinator, target=TC, room=room, humidity=75.0, keep_on=True, hvac_mode="heat", dry=True
    )


def _services(calls: list[ServiceCall]) -> list[str]:
    return [c.service for c in calls]


class TestTheRoomDecides:
    """Rows 2, 3, 5 and 6 through the coordinator."""

    async def test_a_heating_unit_is_held_inside_the_margin(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        prepare_live(coordinator, target=TC, room=22.3, keep_on=True)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert calls == []
        assert coordinator.comfort["action"] == "off"
        assert "holds heat until the room is over 22.7 C" in coordinator.comfort["reason"]

    async def test_and_turned_off_over_it(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        prepare_live(coordinator, target=TC, room=22.8, keep_on=True)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert _services(calls) == ["turn_off"]

    async def test_the_default_turns_it_off_over_comfort_as_before(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        assert coordinator.keep_on_heat_margin == 0.0
        prepare_live(coordinator, target=TC, room=22.3, keep_on=True)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert _services(calls) == ["turn_off"]

    async def test_keep_climate_on_off_ignores_the_margin(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        prepare_live(coordinator, target=TC, room=22.3, keep_on=False)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert _services(calls) == ["turn_off"]
        assert coordinator.comfort["keep_on_heat_margin"] == 0.5
        assert coordinator.comfort["keep_on_heat_margin_effective"] == 0.0

    async def test_the_effective_margin_is_published_capped(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 1.5
        prepare_live(coordinator, target=TC, room=22.3, keep_on=True)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert coordinator.comfort["keep_on_heat_margin"] == 1.5
        assert coordinator.comfort["keep_on_heat_margin_effective"] == pytest.approx(0.7)
        assert calls == []

    async def test_a_unit_the_user_took_over_is_not_touched_either_way(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        for margin in (0.0, 0.5):
            coordinator.keep_on_heat_margin = margin
            coordinator.manual_override_until = dt_util.now() + timedelta(hours=1)
            prepare_live(coordinator, target=TC, room=22.8, keep_on=True)
            await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert calls == []

    async def test_a_pinned_selector_honours_the_margin(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        # Humid and over Tc the ladder picks dry, which a heat selector does not allow:
        # Keep Climate On decides between holding the heat and turning the unit off.
        coordinator.keep_on_heat_margin = 0.5
        _pin_heat(coordinator, 22.3)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert "selector is set to heat" in coordinator.comfort["reason"]
        assert calls == []

        _pin_heat(coordinator, 22.8)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert _services(calls) == ["turn_off"]

    @pytest.mark.parametrize(("room", "held"), [(22.85, True), (22.95, False), (23.1, False)])
    async def test_a_pinned_selector_holds_only_up_to_the_capped_margin(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls, room, held
    ) -> None:
        # Margin 1.5 is capped to 0.7 (cooling starts at 23.0): the hold ends at 22.9, not 23.7.
        coordinator.keep_on_heat_margin = 1.5
        _pin_heat(coordinator, room)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert coordinator.comfort["keep_on_heat_margin_effective"] == pytest.approx(0.7)
        assert (calls == []) is held
        assert (_services(calls) == ["turn_off"]) is not held

    @pytest.mark.parametrize("unit_mode", ["fan_only", "dry"])
    async def test_a_pinned_selector_does_not_hold_a_unit_in_fan_or_dry(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls, unit_mode
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        _pin_heat(coordinator, 22.4)
        await drive(hass, coordinator, unit_mode, {**FULL_UNIT, "temperature": 21.5})
        assert coordinator.comfort["action"] == "off"
        assert "heat" not in [c.data.get("hvac_mode") for c in calls]

    async def test_a_pinned_selector_without_a_margin_turns_it_off(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        _pin_heat(coordinator, 22.3)
        await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert _services(calls) == ["turn_off"]

    async def test_a_held_unit_is_not_a_mismatch_on_the_next_tick(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        for _ in range(2):
            prepare_live(coordinator, target=TC, room=22.3, keep_on=True)
            await drive(hass, coordinator, "heat", HEAT_UNIT)
        assert calls == []
        assert coordinator.comfort["unit_matches_decision"] is True

    async def test_the_fresh_air_pause_still_turns_it_off(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, calls
    ) -> None:
        coordinator.keep_on_heat_margin = 0.5
        prepare_live(coordinator, target=TC, room=22.3, keep_on=True)
        hass.states.async_set("climate.office_ac", "heat", HEAT_UNIT)
        await coordinator.async_start_fresh_air_pause(datetime.now(UTC))
        assert _services(calls) == ["turn_off"]


# --- The number ------------------------------------------------------------------------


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


class TestTheNumber:
    async def test_the_entity_has_its_range_step_default_and_unit(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        state = hass.states.get(NUMBER)
        assert state is not None
        assert float(state.state) == 0.0
        assert state.attributes["min"] == 0.0
        assert state.attributes["max"] == 1.5
        assert state.attributes["step"] == 0.1
        assert state.attributes["unit_of_measurement"] == "K"

    async def test_setting_it_stores_it_and_sends_nothing(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        calls = await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await hass.services.async_call(
            "number", "set_value", {"entity_id": NUMBER, "value": 0.5}, blocking=True
        )
        assert coordinator.keep_on_heat_margin == 0.5
        assert float(hass.states.get(NUMBER).state) == 0.5
        assert calls == []

    async def test_a_value_off_the_grid_is_snapped_and_clamped(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_keep_on_heat_margin(0.34)
        assert coordinator.keep_on_heat_margin == 0.3
        await coordinator.async_set_keep_on_heat_margin(-2.0)
        assert coordinator.keep_on_heat_margin == 0.0
        await coordinator.async_set_keep_on_heat_margin(9.0)
        assert coordinator.keep_on_heat_margin == 1.5

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            (0.5, 0.5),
            (0.0, 0.0),
            (1.5, 1.5),
            (0.34, 0.3),
            (-1.0, 0.0),
            (9.0, 1.5),
            ("x", 0.0),
            (True, 0.0),
            (None, 0.0),
            (float("nan"), 0.0),
        ],
    )
    async def test_a_stray_stored_value_is_clamped_or_defaulted(
        self, hass: HomeAssistant, mock_config_entry, stored, expected
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        coordinator._load_keep_on_heat_margin({"keep_on_heat_margin": stored})
        assert coordinator.keep_on_heat_margin == expected
        coordinator._load_keep_on_heat_margin({})
        assert coordinator.keep_on_heat_margin == 0.0

    async def test_the_value_is_saved_in_the_store(
        self, hass: HomeAssistant, mock_config_entry, hass_storage
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_keep_on_heat_margin(0.8)
        saved = next(v for k, v in hass_storage.items() if k.startswith(DOMAIN))
        assert saved["data"]["keep_on_heat_margin"] == 0.8

    async def test_diagnostics_report_it(self, hass: HomeAssistant, mock_config_entry) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_keep_on_heat_margin(0.6)
        assert coordinator.build_diagnostics()["modes"]["keep_on_heat_margin"] == 0.6

    def test_the_name_is_in_the_translations(self) -> None:
        path = Path("custom_components/climate_adapt/translations/en.json")
        entity = json.loads(path.read_text())["entity"]
        assert entity["number"]["keep_on_heat_margin"]["name"] == "Keep On Heat Margin"
