# SPDX-License-Identifier: Apache-2.0
"""Night and dusk coast never stand in the way of heating.

Coast only ever holds cooling back. Two rules follow:

- In a coast window (night or dusk, forecast colder than the band's low edge) the heat
  dead-zone does not delay heat: the dips it waits out recover with the sun, and in a
  coast window there is none. Heat starts under the band's low edge.
- A room under the band's low edge is never in a coast window: no 'Coasting' reason, no
  coast fan-step latch, no ceiling latch. Heat is the story there.

By day, with coast switched off, or with no forecast colder than the band, the dead-zone
applies exactly as before.

Tc is 23.5, so the band's low edge is 21.5; the dead-zone is 0.4, so by day heat starts
under 21.1. The heat setpoint is 23.0. The forecast minimum is 9.0 C.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.climate_adapt.comfort import HUMIDITY_NORMAL, comfort_band
from custom_components.climate_adapt.decision import (
    ACTION_COOL,
    ACTION_FAN,
    ACTION_HEAT,
    ACTION_OFF,
    Decision,
    DecisionInputs,
    DecisionState,
    decide,
    heat_band,
)
from custom_components.climate_adapt.night_coast import SOURCE_OUTSIDE, CoastInputs

NOW = datetime(2031, 10, 22, 22, 0, tzinfo=UTC)
TC = 23.5
LOW = 21.5
ZONE = 0.4
HEAT_START_BY_DAY = 21.1
HEAT_SETPOINT = 23.0
NIGHT = CoastInputs(night=True, forecast_min=9.0, forecast_hours=8, ceiling=25.0, margin=0.0)
DUSK = replace(NIGHT, night=False, dusk=True, dusk_note="sun 4.0 deg, outside 6.0 K cooler")
FALLBACK = replace(NIGHT, forecast_min=8.0, forecast_source=SOURCE_OUTSIDE)
DAY = replace(NIGHT, night=False)
#: Just under the band's low edge, inside the old dead-zone.
DIP = round(LOW - 0.2, 6)
#: Under the dead-zone's edge.
DEEP = round(LOW - 0.5, 6)
HEAT_REASON = (
    "Room {room} C is below the comfort band (band 21.5-25.0, comfort 23.5, "
    "cooling starts over 24.3): heating to 23.0 C."
)
DEAD_ZONE_REASON = (
    "Room 21.3 C is below the comfort band (band 21.5-25.0, comfort 23.5, cooling starts "
    "over 24.3) by 0.2 K, within the 0.4 K heat dead-zone, so heating only starts under "
    "21.1 C: nothing to do."
)


def _go(
    temp: float,
    *,
    coast: CoastInputs | None = NIGHT,
    zone: float = ZONE,
    idle: bool = False,
    state: DecisionState | None = None,
    **kw: object,
) -> Decision:
    kw.setdefault("unit_running", False)
    kw.setdefault("fan_offered", True)
    inputs = DecisionInputs(
        now=NOW,
        room_temp=temp,
        band=comfort_band(TC, idle, zone),
        humidity=HUMIDITY_NORMAL,
        coast=coast,
        **kw,  # type: ignore[arg-type]
    )
    return decide(inputs, state or DecisionState())


class TestNoDeadZoneInACoastWindow:
    @pytest.mark.parametrize("coast", [NIGHT, DUSK, FALLBACK], ids=["night", "dusk", "fallback"])
    def test_a_dip_inside_the_old_dead_zone_is_heated(self, coast: CoastInputs) -> None:
        decision = _go(DIP, coast=coast)
        assert decision.action == ACTION_HEAT
        assert decision.setpoint == HEAT_SETPOINT
        assert decision.send is True
        assert decision.row == 1
        assert decision.reason == HEAT_REASON.format(room="21.3")
        assert "Coasting" not in decision.reason

    def test_just_under_the_low_edge_is_heated(self) -> None:
        assert _go(LOW - 0.01).action == ACTION_HEAT

    @pytest.mark.parametrize("coast", [NIGHT, DUSK, None], ids=["night", "dusk", "off"])
    def test_a_room_under_the_dead_zone_heats_as_before(self, coast: CoastInputs | None) -> None:
        decision = _go(DEEP, coast=coast)
        assert decision.action == ACTION_HEAT
        assert decision.setpoint == HEAT_SETPOINT
        assert decision.reason == HEAT_REASON.format(room="21.0")

    def test_the_heat_is_the_one_a_room_with_no_dead_zone_gets(self) -> None:
        with_zone = _go(DIP)
        without = _go(DIP, zone=0.0, coast=None)
        assert (with_zone.action, with_zone.setpoint, with_zone.send, with_zone.row) == (
            without.action,
            without.setpoint,
            without.send,
            without.row,
        )
        assert with_zone.reason == without.reason

    def test_the_heat_latch_and_its_release_are_unchanged(self) -> None:
        running = DecisionState(running=ACTION_HEAT, last_run=ACTION_HEAT)
        # Latched inside the band: heat goes on to the setpoint, coast or not.
        assert _go(22.3, state=running).action == ACTION_HEAT
        assert _go(22.3, state=running, coast=None).action == ACTION_HEAT
        # At the setpoint the latch lets go, as today.
        assert _go(HEAT_SETPOINT, state=running).action == ACTION_OFF


class TestTheBandLowEdge:
    def test_exactly_at_the_low_edge_does_not_heat_and_coasts_as_today(self) -> None:
        decision = _go(LOW)
        assert decision.action == ACTION_OFF
        assert decision.send is False
        assert decision.reason == (
            "Coasting: night, forecast min 9.0 C < band 21.5, room 21.5 C < 25.0; "
            "heating starts under 21.5 C"
        )
        assert decision.coast is not None
        assert decision.coast.window is True
        assert decision.coast.active is True

    def test_exactly_at_the_low_edge_with_coast_off_is_inside_the_band(self) -> None:
        decision = _go(LOW, coast=None)
        assert decision.action == ACTION_OFF
        assert "inside the comfort band" in decision.reason

    def test_the_band_edges_do_not_move(self) -> None:
        band = heat_band(comfort_band(TC, False, ZONE), NIGHT)
        assert band.low == LOW
        assert band.heat_start == LOW
        assert band.high == comfort_band(TC).high
        assert band.cool_start == comfort_band(TC).cool_start
        assert band.tc == TC


class TestNoCoastUnderTheLowEdge:
    @pytest.mark.parametrize("temp", [DIP, DEEP, 17.0])
    def test_the_window_is_shut_and_nothing_says_coasting(self, temp: float) -> None:
        decision = _go(temp)
        assert decision.coast is not None
        assert decision.coast.window is False
        assert decision.coast.active is False
        assert decision.coast.overridden is False
        assert decision.coast.fan_done is False
        assert "Coasting" not in decision.reason

    def test_the_fan_step_latch_is_not_set(self) -> None:
        stepped = DecisionState(coast_fan_done=True, last_run=ACTION_COOL)
        decision = _go(DIP, state=stepped)
        assert decision.state.coast_fan_done is False

    def test_a_coast_stop_from_cool_does_not_latch_under_the_low_edge(self) -> None:
        cooling = DecisionState(
            running=ACTION_COOL,
            last_run=ACTION_COOL,
            last_direction_change=NOW - timedelta(hours=10),
        )
        decision = _go(DIP, state=cooling, unit_running=True)
        assert decision.state.coast_fan_done is False
        assert decision.state.coast_fan_timed is False
        assert "Coasting" not in decision.reason

    def test_a_running_coast_fan_step_does_not_go_on_under_the_low_edge(self) -> None:
        stepping = DecisionState(
            running=ACTION_FAN,
            fan_since=NOW - timedelta(minutes=5),
            fan_start_temp=22.0,
            coast_fan_timed=True,
        )
        decision = _go(DIP, state=stepping, unit_running=True)
        assert decision.action == ACTION_HEAT
        assert decision.state.coast_fan_timed is False
        assert decision.state.coast_fan_done is False

    def test_the_ceiling_latch_is_not_carried(self) -> None:
        latched = DecisionState(coast_overridden=True)
        decision = _go(DIP, state=latched)
        assert decision.action == ACTION_HEAT
        assert decision.state.coast_overridden is False

    @pytest.mark.parametrize("temp", [DIP, DEEP, 20.4])
    def test_an_empty_room_heats_and_is_not_coasting(self, temp: float) -> None:
        decision = _go(temp, idle=True)
        assert decision.action == ACTION_HEAT
        assert "room is empty" not in decision.reason
        assert "Coasting" not in decision.reason


class TestEmptyRoomInACoastWindow:
    """An empty room in a coast window starts heat at the band's low edge, like an occupied one."""

    @pytest.mark.parametrize("coast", [NIGHT, DUSK, FALLBACK], ids=["night", "dusk", "fallback"])
    @pytest.mark.parametrize("zone", [0.0, ZONE, 1.0], ids=["zone-0", "zone-0.4", "zone-1.0"])
    def test_an_idle_room_a_little_under_tc_minus_2_heats(
        self, coast: CoastInputs, zone: float
    ) -> None:
        # The shape of the recorded case: idle room, Tc - 2.2, in a coast window.
        temp = round(TC - 2.2, 6)
        decision = _go(temp, coast=coast, zone=zone, idle=True)
        assert decision.action == ACTION_HEAT
        assert decision.setpoint == HEAT_SETPOINT
        assert decision.send is True
        assert decision.reason.startswith("Room 21.3 C is below the comfort band")
        assert decision.reason.endswith("heating to 23.0 C.")
        assert "room is empty" not in decision.reason

    def test_an_idle_room_at_the_low_edge_does_not_heat_and_coasts(self) -> None:
        decision = _go(LOW, idle=True)
        assert decision.action == ACTION_OFF
        assert decision.reason.startswith("Coasting: night")

    def test_an_idle_room_heats_at_the_same_temperature_as_an_occupied_one(self) -> None:
        for temp in (LOW - 0.01, DIP, DEEP, 20.0):
            assert _go(temp, idle=True).action == _go(temp).action == ACTION_HEAT

    def test_the_idle_heat_edge_is_the_low_edge(self) -> None:
        for zone in (0.0, ZONE, 1.0):
            band = heat_band(comfort_band(TC, True, zone), NIGHT)
            assert band.heat_start == LOW
            assert band.heat_dead_zone == 0.0

    def test_cooling_keeps_the_empty_room_widening(self) -> None:
        idle = heat_band(comfort_band(TC, True, ZONE), NIGHT)
        assert idle.cool_start == comfort_band(TC, True).cool_start
        assert idle.cool_start > comfort_band(TC, False).cool_start
        assert idle.low == LOW
        assert idle.high == comfort_band(TC, True).high


class TestCoastStillHoldsCooling:
    def test_a_warm_night_is_not_cooled(self) -> None:
        decision = _go(24.6, fan_offered=False)
        assert decision.action == ACTION_OFF
        assert decision.reason.startswith("Coasting: night")
        assert _go(24.6, fan_offered=False, coast=None).action == ACTION_COOL

    def test_a_room_inside_the_band_coasts_as_today(self) -> None:
        for temp in (22.0, TC, 24.0):
            decision = _go(temp)
            assert decision.action == ACTION_OFF
            assert decision.reason.startswith("Coasting: night")
            assert decision.coast is not None
            assert decision.coast.active is True

    def test_a_cooling_unit_is_still_stepped_down(self) -> None:
        cooling = DecisionState(
            running=ACTION_COOL,
            last_run=ACTION_COOL,
            last_direction_change=NOW - timedelta(hours=10),
        )
        decision = _go(24.0, state=cooling, unit_running=True)
        assert decision.action == ACTION_FAN
        assert decision.state.coast_fan_timed is True


class TestOutsideAWindowTheDeadZoneIsUnchanged:
    @pytest.mark.parametrize(
        "coast",
        [
            DAY,
            None,
            replace(NIGHT, forecast_min=None),
            replace(NIGHT, forecast_min=LOW),
            replace(NIGHT, forecast_min=21.0, margin=1.0),
        ],
        ids=["by-day", "switched-off", "no-forecast", "forecast-at-edge", "margin"],
    )
    def test_a_dip_inside_the_dead_zone_is_not_heated(self, coast: CoastInputs | None) -> None:
        decision = _go(DIP, coast=coast)
        assert decision.action == ACTION_OFF
        assert decision.send is False
        assert decision.reason == DEAD_ZONE_REASON

    def test_by_day_the_band_is_the_same_object(self) -> None:
        band = comfort_band(TC, False, ZONE)
        assert heat_band(band, DAY) is band
        assert heat_band(band, None) is band
        assert band.heat_start == HEAT_START_BY_DAY

    def test_a_zero_dead_zone_in_a_window_is_unchanged_for_an_occupied_room(self) -> None:
        band = comfort_band(TC, False, 0.0)
        assert heat_band(band, NIGHT) is band
        for temp in (DIP, LOW - 0.01, DEEP):
            coasting, today = _go(temp, zone=0.0), _go(temp, zone=0.0, coast=None)
            assert coasting.action == today.action == ACTION_HEAT
            assert coasting.reason == today.reason
        assert _go(LOW, zone=0.0).action == ACTION_OFF

    @pytest.mark.parametrize(
        "coast",
        [DAY, None, replace(NIGHT, forecast_min=None), replace(NIGHT, forecast_min=LOW)],
        ids=["by-day", "switched-off", "no-forecast", "forecast-at-edge"],
    )
    def test_an_empty_room_outside_a_window_keeps_its_kelvin(
        self, coast: CoastInputs | None
    ) -> None:
        band = comfort_band(TC, True, ZONE)
        assert heat_band(band, coast) is band
        assert band.heat_start == LOW - 1.0
        decision = _go(DIP, coast=coast, idle=True)
        assert decision.action == ACTION_OFF
        assert "room is empty" in decision.reason
        assert _go(20.4, coast=coast, idle=True).action == ACTION_HEAT
