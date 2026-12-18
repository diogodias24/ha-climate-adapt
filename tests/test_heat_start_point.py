# SPDX-License-Identifier: Apache-2.0
"""Heat start below comfort: how far under Tc heating starts, per room.

Tc is 21.0 throughout unless a test says otherwise: band 19.0 - 22.5, heat setpoint
20.5. The default, 2.0 K, starts heat at the band's low edge as before. 1.0 K starts
it under 20.0. Only the start moves: the band, the setpoint, cooling and the coast
window (judged on the band's low edge) stay where they are.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from custom_components.climate_adapt.comfort import (
    BAND_BELOW_C,
    DEFAULT_HEAT_START_BELOW_C,
    HEAT_START_BELOW_MAX_C,
    HEAT_START_BELOW_MIN_C,
    HEAT_START_BELOW_STEP_C,
    HUMIDITY_NORMAL,
    comfort_band,
)
from custom_components.climate_adapt.const import DOMAIN, HVAC_MODE_HEAT
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.decision import (
    ACTION_COOL,
    ACTION_FAN,
    ACTION_HEAT,
    ACTION_OFF,
    HEAT_EXIT_OUTSIDE_C,
    HEAT_START_GAP_C,
    Decision,
    DecisionInputs,
    DecisionState,
    decide,
    heat_band,
)
from custom_components.climate_adapt.factors import round_half_to_step
from custom_components.climate_adapt.night_coast import CoastInputs
from custom_components.climate_adapt.setpoint_boost import HEAT, MOVED_UP, BoostState, step_boost

from .comfort_helpers import FULL_UNIT, prepare_live, register_climate
from .comfort_helpers import decide as drive

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from custom_components.climate_adapt.comfort import Band

NOW = datetime(2031, 12, 3, 22, 0, tzinfo=UTC)
TC = 21.0
LOW = 19.0
SETPOINT = 20.5
NIGHT = CoastInputs(night=True, forecast_min=5.0, forecast_hours=8, ceiling=25.0, margin=0.0)
DUSK = CoastInputs(
    night=False, dusk=True, forecast_min=5.0, forecast_hours=8, ceiling=25.0, margin=0.0
)
NUMBER = f"number.{DOMAIN.lower()}_heat_start_below_comfort"


def _band(below: float = 1.0, *, zone: float = 0.0, idle: bool = False, tc: float = TC) -> Band:
    return comfort_band(tc, idle, zone, below)


def _heating(minutes: float = 10.0) -> DecisionState:
    return DecisionState(
        running=ACTION_HEAT,
        last_run=ACTION_HEAT,
        last_direction_change=NOW - timedelta(minutes=minutes),
    )


def _cooling() -> DecisionState:
    return DecisionState(
        running=ACTION_COOL,
        last_run=ACTION_COOL,
        last_direction_change=NOW - timedelta(hours=10),
    )


def _go(
    temp: float,
    below: float = 1.0,
    *,
    zone: float = 0.0,
    idle: bool = False,
    tc: float = TC,
    coast: CoastInputs | None = None,
    state: DecisionState | None = None,
    outside: float | None = None,
    step: float = 0.5,
    now: datetime = NOW,
    keep_on: bool = False,
    fan_offered: bool = False,
) -> Decision:
    state = state or DecisionState()
    inputs = DecisionInputs(
        now=now,
        room_temp=temp,
        band=_band(below, zone=zone, idle=idle, tc=tc),
        humidity=HUMIDITY_NORMAL,
        outside_temp=outside,
        fan_offered=fan_offered,
        unit_running=state.running is not None,
        keep_on=keep_on,
        step=step,
        coast=coast,
    )
    return decide(inputs, state)


def _run(
    readings: list[float], below: float = 1.0, **kw: object
) -> list[tuple[float, str]]:
    """Feed readings tick after tick, carrying the ladder's state; return (room, action)."""
    state = DecisionState()
    out = []
    for index, room in enumerate(readings):
        decision = _go(room, below, state=state, now=NOW + timedelta(minutes=index), **kw)
        state = decision.state
        out.append((room, decision.action))
    return out


class TestTheNumber:
    def test_default_range_and_step(self) -> None:
        assert DEFAULT_HEAT_START_BELOW_C == BAND_BELOW_C == 2.0
        assert (HEAT_START_BELOW_MIN_C, HEAT_START_BELOW_MAX_C) == (1.0, 3.0)
        assert HEAT_START_BELOW_STEP_C == 0.5

    @pytest.mark.parametrize("below", [1.0, 1.5, 2.0, 2.5, 3.0])
    @pytest.mark.parametrize("idle", [False, True])
    @pytest.mark.parametrize("zone", [0.0, 0.4, 1.0])
    def test_only_the_heat_start_moves(self, below: float, idle: bool, zone: float) -> None:
        moved, default = _band(below, zone=zone, idle=idle), _band(2.0, zone=zone, idle=idle)
        assert (moved.tc, moved.low, moved.high, moved.cool_start) == (
            default.tc,
            default.low,
            default.high,
            default.cool_start,
        )
        assert moved.heat_start == pytest.approx(default.heat_start + (2.0 - below))

    def test_the_default_is_the_old_band(self) -> None:
        for idle, zone in [(False, 0.0), (True, 0.0), (False, 0.4), (True, 1.0)]:
            assert comfort_band(TC, idle, zone, 2.0) == comfort_band(TC, idle, zone)

    def test_one_kelvin_starts_under_20(self) -> None:
        assert _band(1.0).heat_start == 20.0
        assert _band(1.0, zone=0.4).heat_start == pytest.approx(19.6)
        assert _band(1.0, idle=True).heat_start == 19.0
        # The dead-zone and the empty-room widening still do not add.
        assert _band(1.0, zone=0.4, idle=True).heat_start == 19.0

    def test_three_kelvin_starts_under_the_band(self) -> None:
        assert _band(3.0).heat_start == 18.0
        assert _band(3.0, zone=0.4).heat_start == pytest.approx(17.6)


class TestNightCoast:
    """1.0 K, Tc 21, night coast: 20.1 stays off, 19.9 heats, the run stops at 20.5."""

    def test_20_1_stays_off(self) -> None:
        decision = _go(20.1, coast=NIGHT)
        assert decision.action == ACTION_OFF
        assert decision.send is False
        assert decision.coast is not None
        assert decision.coast.active is True

    def test_19_9_heats(self) -> None:
        decision = _go(19.9, coast=NIGHT)
        assert (decision.action, decision.setpoint, decision.send) == (
            ACTION_HEAT,
            SETPOINT,
            True,
        )
        assert decision.coast is not None
        assert decision.coast.active is False

    @pytest.mark.parametrize("coast", [NIGHT, DUSK], ids=["night", "dusk"])
    def test_the_run_holds_until_the_setpoint_and_stops_there(self, coast: CoastInputs) -> None:
        assert [action for _, action in _run([20.1, 19.9, 20.2, 20.4, 20.5], coast=coast)] == [
            ACTION_OFF,
            ACTION_HEAT,
            ACTION_HEAT,
            ACTION_HEAT,
            ACTION_OFF,
        ]

    @pytest.mark.parametrize("zone", [0.0, 0.4, 1.0])
    @pytest.mark.parametrize("idle", [False, True])
    def test_in_the_window_heat_starts_at_the_new_edge(self, zone: float, idle: bool) -> None:
        band = heat_band(_band(1.0, zone=zone, idle=idle), NIGHT)
        assert band.heat_start == 20.0
        assert band.heat_dead_zone == 0.0
        assert _go(19.9, zone=zone, idle=idle, coast=NIGHT).action == ACTION_HEAT

    def test_the_default_still_starts_at_the_low_edge(self) -> None:
        assert heat_band(_band(2.0, zone=0.4, idle=True), NIGHT).heat_start == LOW

    @pytest.mark.parametrize("below", [1.0, 2.0, 3.0])
    def test_the_coast_window_is_still_judged_on_the_band_low_edge(self, below: float) -> None:
        decision = _go(21.0, below, coast=NIGHT)
        assert decision.coast is not None
        assert decision.coast.threshold == LOW
        assert decision.coast.active is True

    def test_three_kelvin_in_the_window_starts_under_18(self) -> None:
        assert heat_band(_band(3.0, zone=0.4), NIGHT).heat_start == 18.0
        assert _go(18.1, 3.0, coast=NIGHT).action == ACTION_OFF
        assert _go(17.9, 3.0, coast=NIGHT).action == ACTION_HEAT


class TestByDay:
    """No coast window: the dead-zone and the empty-room widening measure from the new edge."""

    def test_with_the_dead_zone(self) -> None:
        assert _go(19.7, zone=0.4).action == ACTION_OFF
        assert _go(19.6, zone=0.4).action == ACTION_OFF
        assert _go(19.5, zone=0.4).action == ACTION_HEAT

    def test_with_the_room_empty(self) -> None:
        assert _go(19.1, idle=True).action == ACTION_OFF
        assert _go(19.0, idle=True).action == ACTION_OFF
        assert _go(18.9, idle=True).action == ACTION_HEAT

    def test_with_both_the_larger_rules(self) -> None:
        assert _go(19.1, zone=0.4, idle=True).action == ACTION_OFF
        assert _go(18.9, zone=0.4, idle=True).action == ACTION_HEAT

    def test_the_setpoint_and_cooling_do_not_move(self) -> None:
        assert _go(19.5, zone=0.4).setpoint == SETPOINT
        for below in (1.0, 3.0):
            moved, default = _go(24.0, below, outside=30.0), _go(24.0, 2.0, outside=30.0)
            assert moved.action == ACTION_COOL
            assert (moved.action, moved.setpoint, moved.reason) == (
                default.action,
                default.setpoint,
                default.reason,
            )


class TestMildWeather:
    """Outside at or above 18.0: the early exit must not release a run right after it starts."""

    @pytest.mark.parametrize("outside", [HEAT_EXIT_OUTSIDE_C, 22.0])
    @pytest.mark.parametrize("coast", [None, NIGHT], ids=["day", "night"])
    def test_one_kelvin_runs_to_the_setpoint(
        self, outside: float, coast: CoastInputs | None
    ) -> None:
        rising = [20.1, 19.9, 20.0, 20.1, 20.2, 20.3, 20.4, 20.5]
        assert [action for _, action in _run(rising, outside=outside, coast=coast)] == [
            ACTION_OFF,
            *[ACTION_HEAT] * 6,
            ACTION_OFF,
        ]

    @pytest.mark.parametrize("outside", [HEAT_EXIT_OUTSIDE_C, 22.0])
    def test_one_and_a_half_kelvin_exits_half_a_kelvin_over_its_start(
        self, outside: float
    ) -> None:
        # Starts under 19.5, released at 20.0, then off until under 19.5 again.
        readings = [19.6, 19.4, 19.6, 19.9, 20.0, 19.9, 19.6, 19.5, 19.4]
        assert [action for _, action in _run(readings, 1.5, outside=outside)] == [
            ACTION_OFF,
            ACTION_HEAT,
            ACTION_HEAT,
            ACTION_HEAT,
            ACTION_OFF,
            ACTION_OFF,
            ACTION_OFF,
            ACTION_OFF,
            ACTION_HEAT,
        ]

    @pytest.mark.parametrize("below", [1.0, 1.5, 2.0, 2.5, 3.0])
    @pytest.mark.parametrize("zone", [0.0, 0.4])
    @pytest.mark.parametrize("coast", [None, NIGHT], ids=["day", "night"])
    def test_no_start_stop_flapping_on_a_slow_wobble(
        self, below: float, zone: float, coast: CoastInputs | None
    ) -> None:
        # The room wobbles by 0.1 K around every reading from 17.0 to 21.0: a run that
        # starts must not be released on the next tick, at any setting.
        readings = []
        for tenth in range(170, 211):
            readings += [tenth / 10, (tenth + 1) / 10, tenth / 10]
        actions = [a for _, a in _run(readings, below, zone=zone, outside=20.0, coast=coast)]
        starts = [i for i in range(1, len(actions)) if actions[i] == ACTION_HEAT != actions[i - 1]]
        stops = [i for i in range(1, len(actions)) if actions[i] == ACTION_OFF != actions[i - 1]]
        assert len(starts) <= 1
        assert len(stops) <= 1

    def test_the_default_exit_is_where_it_was(self) -> None:
        assert _go(19.4, 2.0, state=_heating(), outside=20.0).action == ACTION_HEAT
        assert _go(19.5, 2.0, state=_heating(), outside=20.0).action == ACTION_OFF

    def test_a_start_under_the_band_is_never_released_under_the_band(self) -> None:
        # 3.0 K starts under 18.0; the exit stays half a kelvin over the band's low edge.
        assert _go(19.0, 3.0, state=_heating(), outside=20.0).action == ACTION_HEAT
        assert _go(19.4, 3.0, state=_heating(), outside=20.0).action == ACTION_HEAT
        assert _go(19.5, 3.0, state=_heating(), outside=20.0).action == ACTION_OFF


class TestTheLatchAndTheGuard:
    def test_a_latched_run_under_the_setpoint_holds(self) -> None:
        for room in (19.9, 20.0, 20.3, 20.4):
            decision = _go(room, state=_heating())
            assert (decision.action, decision.setpoint) == (ACTION_HEAT, SETPOINT)
        assert _go(20.5, state=_heating()).action == ACTION_OFF

    def test_a_latched_run_holds_in_a_coast_window(self) -> None:
        decision = _go(20.3, state=_heating(), coast=NIGHT)
        assert decision.action == ACTION_HEAT
        assert decision.coast is not None
        assert decision.coast.active is False

    def test_the_direction_guard_still_holds_heat_after_cooling(self) -> None:
        after_cool = DecisionState(
            last_run=ACTION_COOL, last_direction_change=NOW - timedelta(minutes=30)
        )
        decision = _go(19.9, state=after_cool)
        assert decision.action == ACTION_OFF
        assert decision.refusal is not None
        assert decision.refusal.startswith("change from cool to heat refused")
        assert decision.send is False

    def test_after_the_dwell_and_the_ticks_heat_starts(self) -> None:
        after_cool = DecisionState(
            last_run=ACTION_COOL,
            last_direction_change=NOW - timedelta(hours=3),
            pending=ACTION_HEAT,
            pending_ticks=1,
        )
        decision = _go(19.9, state=after_cool)
        assert (decision.action, decision.refusal) == (ACTION_HEAT, None)

    def test_the_guard_bypass_is_still_measured_from_the_band_low_edge(self) -> None:
        # The bypass skips the dwell only; the second confirming tick is given here.
        after_cool = DecisionState(
            last_run=ACTION_COOL,
            last_direction_change=NOW - timedelta(minutes=30),
            pending=ACTION_HEAT,
            pending_ticks=1,
        )
        assert _go(16.1, 1.0, state=after_cool).refusal is not None
        assert _go(15.9, 1.0, state=after_cool).refusal is None


class TestTheGapToTheSetpoint:
    """Heat never starts closer than HEAT_START_GAP_C under the heat setpoint it runs to."""

    def test_the_gap_is_half_a_kelvin(self) -> None:
        assert HEAT_START_GAP_C == 0.5

    @pytest.mark.parametrize("step", [0.1, 0.5, 1.0])
    @pytest.mark.parametrize("below", [1.0, 1.5, 2.0, 2.5, 3.0])
    @pytest.mark.parametrize("coast", [None, NIGHT], ids=["day", "night"])
    def test_on_every_unit_grid(self, step: float, below: float, coast: CoastInputs | None) -> None:
        for hundredth in range(2100, 2200):
            tc = hundredth / 100
            band = heat_band(_band(below, tc=tc), coast, step)
            setpoint = round_half_to_step(tc - 0.5, step)
            assert band.heat_start <= setpoint - HEAT_START_GAP_C + 1e-9, (tc, step, below)
            assert band.heat_start <= band.low + 1e-9 or below < 2.0

    def test_a_whole_degree_unit_starts_a_kelvin_lower_when_the_setpoint_rounds_down(
        self,
    ) -> None:
        # Tc 21.9 on a 1 K unit: the setpoint 21.4 is sent as 21.0, so heat starts
        # under 20.5, not 20.9.
        assert _go(20.6, tc=21.9, step=1.0).action == ACTION_OFF
        decision = _go(20.4, tc=21.9, step=1.0)
        assert (decision.action, decision.setpoint) == (ACTION_HEAT, 21.0)
        assert heat_band(_band(1.0, tc=21.9), NIGHT, 1.0).heat_start == 20.5

    def test_it_never_moves_the_start_under_the_band(self) -> None:
        for tc in (21.0, 21.2, 21.7, 21.9):
            band = heat_band(_band(1.0, tc=tc), None, 1.0)
            assert band.heat_start >= band.low


class TestCoarseAndSlowSensors:
    def test_a_sensor_in_half_kelvin_steps(self) -> None:
        readings = [20.5, 20.0, 19.5, 20.0, 20.5, 21.0, 20.5, 20.0, 19.5]
        assert _run(readings, coast=NIGHT) == [
            (20.5, ACTION_OFF),
            (20.0, ACTION_OFF),
            (19.5, ACTION_HEAT),
            (20.0, ACTION_HEAT),
            (20.5, ACTION_OFF),
            (21.0, ACTION_OFF),
            (20.5, ACTION_OFF),
            (20.0, ACTION_OFF),
            (19.5, ACTION_HEAT),
        ]

    @pytest.mark.parametrize("outside", [None, 20.0])
    def test_a_sensor_that_reports_every_21_minutes(self, outside: float | None) -> None:
        # One tick a minute, a new reading every 21 minutes: the run neither stops
        # between readings nor outlives the reading that reaches the setpoint.
        values = [20.1, 19.9, 20.2, 20.4, 20.6]
        readings = [value for value in values for _ in range(21)]
        actions = [a for _, a in _run(readings, coast=NIGHT, outside=outside)]
        assert actions == [ACTION_OFF] * 21 + [ACTION_HEAT] * 63 + [ACTION_OFF] * 21


class TestSetpointBoost:
    def test_the_heat_setpoint_is_the_same_at_every_setting(self) -> None:
        for below in (1.0, 1.5, 2.0, 2.5, 3.0):
            decision = _go(17.5, below)
            assert (decision.action, decision.setpoint) == (ACTION_HEAT, SETPOINT)

    def test_a_run_started_one_kelvin_under_comfort_is_not_boosted(self) -> None:
        # The boost waits for a room more than 1 K short of the setpoint; a start at
        # 19.9 is 0.6 K short, so a stalled run keeps the plain setpoint.
        state = BoostState()
        for minute in range(0, 61, 5):
            result = step_boost(
                state,
                now=NOW + timedelta(minutes=minute),
                direction=HEAT,
                may_step=True,
                fresh=True,
                room=19.9,
                setpoint=SETPOINT,
                limit=2.0,
                bound=None,
                step=0.5,
            )
            assert result.moved != MOVED_UP
            state = result.state
        assert state.level == 0.0


class TestReasons:
    def test_off_and_coasting_says_where_heat_starts(self) -> None:
        assert _go(20.1, coast=NIGHT).reason == (
            "Coasting: night, forecast min 5.0 C < band 19.0, room 20.1 C < 25.0; "
            "heating starts under 20.0 C"
        )

    def test_the_default_says_it_too(self) -> None:
        assert _go(20.1, 2.0, coast=NIGHT).reason.endswith("; heating starts under 19.0 C")

    def test_a_running_coast_fan_step_says_nothing_about_heat(self) -> None:
        decision = _go(24.0, coast=NIGHT, state=_cooling(), fan_offered=True)
        assert decision.action == ACTION_FAN
        assert "heating starts under" not in decision.reason

    def test_a_skipped_coast_fan_step_says_where_heat_starts(self) -> None:
        decision = _go(24.0, coast=NIGHT, state=_cooling())
        assert decision.action == ACTION_OFF
        assert decision.reason.endswith(
            "off until the coast ends; heating starts under 20.0 C"
        )

    def test_a_start_inside_the_band_says_so(self) -> None:
        assert _go(19.9).reason == (
            "Room 19.9 C is under the heat start 20.0 C (band 19.0-22.5, comfort 21.0, "
            "cooling starts over 21.8): heating to 20.5 C."
        )

    def test_a_room_under_the_band_above_the_start(self) -> None:
        assert _go(18.5, 3.0).reason == (
            "Room 18.5 C is below the comfort band (band 19.0-22.5, comfort 21.0, cooling "
            "starts over 21.8) by 0.5 K, but heating is set to start 3.0 K under comfort, "
            "so it only starts under 18.0 C: nothing to do."
        )

    def test_a_latched_run_reason_is_unchanged(self) -> None:
        assert _go(20.2, state=_heating()).reason.endswith(
            "; continuing to heat to 20.5 C (latched)."
        )


@pytest.fixture
def coordinator(hass: HomeAssistant, mock_config_entry) -> ClimateAdaptCoordinator:
    mock_config_entry.add_to_hass(hass)
    return ClimateAdaptCoordinator(hass, mock_config_entry)


class TestTheRoom:
    """The number on a running room: stored, restored, read at the next decision."""

    async def test_the_entity_has_its_range_step_default_and_unit(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        state = hass.states.get(NUMBER)
        assert state is not None
        assert float(state.state) == 2.0
        assert state.attributes["min"] == 1.0
        assert state.attributes["max"] == 3.0
        assert state.attributes["step"] == 0.5
        assert state.attributes["unit_of_measurement"] == "K"

    async def test_setting_it_stores_it_and_sends_nothing(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        calls = await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await hass.services.async_call(
            "number", "set_value", {"entity_id": NUMBER, "value": 1.0}, blocking=True
        )
        assert coordinator.heat_start_below == 1.0
        assert float(hass.states.get(NUMBER).state) == 1.0
        assert calls == []

    async def test_a_value_off_the_grid_is_snapped(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_heat_start_below(1.4)
        assert coordinator.heat_start_below == 1.5
        await coordinator.async_set_heat_start_below(0.2)
        assert coordinator.heat_start_below == 1.0
        await coordinator.async_set_heat_start_below(7.0)
        assert coordinator.heat_start_below == 3.0

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            (1.0, 1.0),
            (2.5, 2.5),
            (1.2, 1.0),
            (0.0, 1.0),
            (9.0, 3.0),
            ("x", 2.0),
            (True, 2.0),
            (None, 2.0),
            (float("nan"), 2.0),
        ],
    )
    async def test_a_stray_stored_value_is_clamped_or_defaulted(
        self, hass: HomeAssistant, mock_config_entry, stored, expected
    ) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        coordinator._load_heat_start_below({"heat_start_below": stored})
        assert coordinator.heat_start_below == expected
        coordinator._load_heat_start_below({})
        assert coordinator.heat_start_below == 2.0

    async def test_it_moves_where_the_room_starts_heat(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator
    ) -> None:
        register_climate(hass, calls := [])
        prepare_live(coordinator, target=TC, room=19.7)
        await drive(hass, coordinator, "off")
        assert calls == []

        coordinator.heat_start_below = 1.0
        prepare_live(coordinator, target=TC, room=19.5)
        await drive(hass, coordinator, "off")
        assert [(c.data["hvac_mode"], c.data["temperature"]) for c in calls] == [
            (HVAC_MODE_HEAT, SETPOINT)
        ]
        assert coordinator.comfort["heat_starts_below"] == pytest.approx(19.6)
        assert coordinator.comfort["heat_start_below"] == 1.0
        assert coordinator.comfort["band_low"] == LOW

    @pytest.mark.parametrize(
        ("step", "starts_below"),
        [(1.0, 19.8), (0.5, 19.6), (0.25, 19.8), (0.1, 19.8)],
    )
    async def test_the_gap_is_kept_on_the_units_own_step(
        self,
        hass: HomeAssistant,
        coordinator: ClimateAdaptCoordinator,
        step: float,
        starts_below: float,
    ) -> None:
        # Tc 21.2 at 1.0 K: edge 20.2, and the 0.4 K dead zone starts heat under 19.8.
        # The 20.7 setpoint is 21.0 on a 1.0 grid and 20.75 on a 0.25 grid, both clear of
        # the gap; on a 0.5 grid it is 20.5, so the edge comes down to 20.0.
        unit = {**FULL_UNIT, "target_temp_step": step}
        register_climate(hass, calls := [])
        coordinator.heat_start_below = 1.0
        prepare_live(coordinator, target=21.2, room=starts_below)
        await drive(hass, coordinator, "off", unit)
        assert calls == []
        assert coordinator.comfort["heat_starts_below"] == pytest.approx(starts_below)

        prepare_live(coordinator, target=21.2, room=round(starts_below - 0.1, 1))
        await drive(hass, coordinator, "off", unit)
        assert [(c.data["hvac_mode"], c.data["temperature"]) for c in calls] == [
            (HVAC_MODE_HEAT, pytest.approx(round_half_to_step(20.7, step)))
        ]

    async def test_diagnostics_report_it(self, hass: HomeAssistant, mock_config_entry) -> None:
        await _setup(hass, mock_config_entry)
        coordinator = hass.data[DOMAIN][mock_config_entry.entry_id]
        await coordinator.async_set_heat_start_below(1.5)
        assert coordinator.build_diagnostics()["modes"]["heat_start_below"] == 1.5

    def test_the_name_is_in_the_translations(self) -> None:
        path = Path("custom_components/climate_adapt/translations/en.json")
        entity = json.loads(path.read_text())["entity"]
        assert entity["number"]["heat_start_below"]["name"] == "Heat Start Below Comfort"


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
