# SPDX-License-Identifier: Apache-2.0
"""Setpoint boost through the real decision path: what is sent, what is shown.

The behaviour classes run twice, for a heat run and for a cool run. A cool run is the
heat run reflected about the setpoint (heat 21.0 C, cool 23.5 C), so the numbers a test
reads and writes are the HEAT numbers: `run` returns what was sent as its heat
equivalent, and the room it is given is turned into the cool room. The sign of the
level is read through `lvl` and `bst`, which give it as a size.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.climate_adapt import coordinator as coordinator_module
from custom_components.climate_adapt.const import DOMAIN
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.night_coast import CoastInputs
from custom_components.climate_adapt.setpoint_boost import BoostState

from .comfort_helpers import FULL_UNIT, prepare_live, register_climate

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

CLIMATE = "climate.office_ac"
ROOM = "sensor.office_temperature"
HEAT_SP = 21.0
COOL_SP = 23.5
_STATE = {"d": 1}


@pytest.fixture(params=[1, -1], ids=["heat", "cool"])
def both(request: pytest.FixtureRequest):
    """Run the test for a heat run, then for its cool mirror."""
    _STATE["d"] = request.param
    yield request.param
    _STATE["d"] = 1


def d() -> int:
    return _STATE["d"]


def unit_mode() -> str:
    return "heat" if d() == 1 else "cool"


def heq(value: float | None) -> float | None:
    """A cool-run number as its heat equivalent (and back: it is its own inverse)."""
    if value is None or d() == 1:
        return value
    return round(HEAT_SP + COOL_SP - value, 6)


def lvl(c: ClimateAdaptCoordinator) -> float:
    return c._boost.level * d() + 0.0


def bst(c: ClimateAdaptCoordinator) -> float:
    return c.comfort["setpoint_boost"] * d() + 0.0


def bound(value: float) -> dict[str, Any]:
    """The unit's own limit, given as a heat `max_temp`, as the run under test sees it."""
    key = "max_temp" if d() == 1 else "min_temp"
    return {**FULL_UNIT, key: heq(value)}


@pytest.fixture
def calls() -> list[ServiceCall]:
    return []


@pytest.fixture
def coordinator(hass: HomeAssistant, mock_config_entry, calls) -> ClimateAdaptCoordinator:
    mock_config_entry.add_to_hass(hass)
    register_climate(hass, calls)
    hass.states.async_set(ROOM, "19.0")
    hass.states.async_set("sensor.office_humidity", "50.0")
    c = ClimateAdaptCoordinator(hass, mock_config_entry)
    prepare_live(c, target=21.5, room=19.0)
    return c


async def tick(
    hass: HomeAssistant,
    c: ClimateAdaptCoordinator,
    freezer: Any,
    room: float,
    *,
    minutes: float = 15,
    unit: str = "heat",
    attrs: dict[str, Any] | None = None,
    mirror: bool = True,
    **kwargs: Any,
) -> None:
    freezer.tick(timedelta(minutes=minutes))
    room = heq(room) if mirror else room
    unit = unit_mode() if unit == "heat" else unit
    hass.states.async_set(ROOM, str(room))
    c.temperature = c.perceived_temp = room
    c.perceived_temp_valid = True
    hass.states.async_set(CLIMATE, unit, attrs or FULL_UNIT)
    await c.make_decision(hass.states.get(CLIMATE), **kwargs)



def _sent(calls: list[ServiceCall], before: int) -> float | None:
    """The temperature of the call a tick made, None when it sent nothing."""
    if len(calls) == before:
        return None
    return heq(calls[-1].data.get("temperature"))


async def run(
    hass: HomeAssistant,
    c: ClimateAdaptCoordinator,
    calls: list[ServiceCall],
    freezer: Any,
    rooms: list[float],
    **kwargs: Any,
) -> list[float | None]:
    """Tick every 15 minutes through `rooms`; return what each tick sent."""
    sent: list[float | None] = []
    for room in rooms:
        before = len(calls)
        await tick(hass, c, freezer, room, **kwargs)
        sent.append(_sent(calls, before))
    return sent


FLAT = [19.0] * 10
STAIRCASE = [21.0, 21.0, 21.5, 21.5, 22.0, 22.0, 22.5, 22.5, 23.0, 23.0]


@pytest.mark.usefixtures("both")
class TestTheStaircase:
    async def test_steps_every_thirty_minutes_to_the_limit_and_stops(
        self, hass, coordinator, calls, freezer
    ) -> None:
        sent = await run(hass, coordinator, calls, freezer, FLAT + [19.0] * 4)
        assert sent == STAIRCASE + [23.0] * 4

    async def test_nothing_is_sent_above_the_limit_even_after_hours(
        self, hass, coordinator, calls, freezer
    ) -> None:
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 40)
        assert max(s for s in sent if s is not None) == 23.0

    @pytest.mark.parametrize(
        ("limit", "top"), [(1.0, 22.0), (0.5, 21.5), (0.0, 21.0), (3.0, 24.0)]
    )
    async def test_the_limit_follows_the_number(
        self, hass, coordinator, calls, freezer, *, limit, top
    ) -> None:
        coordinator.setpoint_boost_max = limit
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 16)
        assert max(s for s in sent if s is not None) == top

    async def test_the_unit_max_temp_stops_it_and_the_stored_boost_is_honest(
        self, hass, coordinator, calls, freezer
    ) -> None:
        attrs = bound(22.5)
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 14, attrs=attrs)
        assert max(s for s in sent if s is not None) == 22.5
        assert lvl(coordinator) == 1.5
        assert bst(coordinator) == 1.5
        assert heq(coordinator.comfort["unit_setpoint"]) == 22.5

    async def test_a_max_temp_between_steps_is_floored_to_the_unit_grid(
        self, hass, coordinator, calls, freezer
    ) -> None:
        attrs = bound(22.7)
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 14, attrs=attrs)
        assert max(s for s in sent if s is not None) == 22.5
        assert bst(coordinator) == 1.5

    async def test_a_max_temp_just_under_a_step_is_floored_not_rounded(
        self, hass, coordinator, calls, freezer
    ) -> None:
        attrs = bound(22.9)
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 14, attrs=attrs)
        assert max(s for s in sent if s is not None) == 22.5

    async def test_no_max_temp_means_only_the_limit_applies(
        self, hass, coordinator, calls, freezer
    ) -> None:
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 14)
        assert max(s for s in sent if s is not None) == 23.0

    async def test_a_room_that_is_rising_is_not_boosted(
        self, hass, coordinator, calls, freezer
    ) -> None:
        rooms = [19.0 + 0.15 * i for i in range(12)]
        sent = await run(hass, coordinator, calls, freezer, rooms)
        assert set(sent) == {21.0}
        assert lvl(coordinator) == 0.0

    async def test_a_room_close_to_the_setpoint_is_not_boosted(
        self, hass, coordinator, calls, freezer
    ) -> None:
        # Heat running at 20.1 (0.9 under the 21.0 setpoint, as after a restart): no gap.
        sent = await run(hass, coordinator, calls, freezer, [20.1] * 8, unit="heat")
        assert set(sent) == {21.0}
        assert lvl(coordinator) == 0.0

    async def test_a_stale_reading_never_steps_but_the_next_fresh_one_does(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await tick(hass, coordinator, freezer, 19.0)
        # An hour passes with no report from the sensor: its last report is 60 min old.
        freezer.tick(timedelta(minutes=60))
        hass.states.async_set(CLIMATE, unit_mode(), FULL_UNIT)
        await coordinator.make_decision(hass.states.get(CLIMATE))
        assert lvl(coordinator) == 0.0
        assert all(heq(c.data["temperature"]) <= 21.0 for c in calls if "temperature" in c.data)
        await tick(hass, coordinator, freezer, 19.0, minutes=16)
        assert lvl(coordinator) == 0.5

    async def test_a_forced_tick_resends_the_level_but_does_not_step(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, [19.0] * 3)
        assert lvl(coordinator) == 0.5
        await tick(hass, coordinator, freezer, 19.0, force=True)
        assert heq(calls[-1].data["temperature"]) == 21.5
        await tick(hass, coordinator, freezer, 19.0, force=True)
        assert lvl(coordinator) == 0.5
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 2)
        assert sent[-1] == 22.0


@pytest.mark.usefixtures("both")
class TestTheBackOff:
    async def test_it_steps_down_once_per_tick_and_holds_between(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT)
        rooms = [20.0, 20.5, 20.7, 20.8, 20.8, 20.8, 20.8]
        sent = await run(hass, coordinator, calls, freezer, rooms)
        # 20.0 and 20.5 are inside the hold zone (heat setpoint - 1.0 .. - 0.3).
        assert sent == [23.0, 23.0, 22.5, 22.0, 21.5, 21.0, 21.0]

    async def test_it_never_goes_under_the_normal_setpoint(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:4])
        sent = await run(hass, coordinator, calls, freezer, [20.9] * 6)
        assert min(s for s in sent if s is not None) == 21.0

    async def test_each_step_down_restarts_the_up_timer(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT)
        await run(hass, coordinator, calls, freezer, [20.8])
        assert lvl(coordinator) == 1.5
        # The room falls back to 19.0: the boost waits a full 30 min after the step down.
        sent = await run(hass, coordinator, calls, freezer, [19.0, 19.0, 19.0])
        assert sent == [22.5, 23.0, 23.0]


VARIANT_A = [19.0, 18.9, 19.1, 18.8, 19.2, 19.0, 18.9, 19.25, 18.8, 19.1, 19.0, 18.9, 19.2]
VARIANT_B = [19.0, 19.25, 18.75, 19.0, 18.75, 19.25, 19.0, 18.75, 19.25, 19.0, 18.75, 19.25, 19.0]


@pytest.mark.usefixtures("both")
class TestReplayWithSensorJitter:
    @pytest.mark.parametrize("rooms", [VARIANT_A, VARIANT_B], ids=["18.8-19.25", "plus-minus-0.25"])
    async def test_the_staircase_goes_up_holds_and_walks_back_down(
        self, hass, coordinator, calls, freezer, rooms
    ) -> None:
        assert len(rooms) == 13  # 180 min of 15-min ticks, both ends included
        up = await run(hass, coordinator, calls, freezer, rooms)
        assert up == [21.0, 21.0, 21.5, 21.5, 22.0, 22.0, 22.5, 22.5, 23.0, 23.0, 23.0, 23.0, 23.0]
        assert bst(coordinator) == 2.0
        recovery = await run(hass, coordinator, calls, freezer, [20.8] * 5)
        assert recovery == [22.5, 22.0, 21.5, 21.0, 21.0]
        assert bst(coordinator) == 0.0


@pytest.mark.usefixtures("both")
class TestResets:
    async def test_the_run_ending_resets_it_and_the_next_run_starts_from_zero(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        # The room is warm and the unit is off: the run is over.
        await tick(hass, coordinator, freezer, 22.0, unit="off")
        assert lvl(coordinator) == 0.0
        assert bst(coordinator) == 0.0
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 3)
        assert sent == [21.0, 21.0, 21.5]

    async def test_a_room_switched_off_mid_run_starts_from_zero_when_switched_on(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        await coordinator.async_set_enabled(False)
        assert lvl(coordinator) == 0.0
        await run(hass, coordinator, calls, freezer, [19.0] * 4)
        assert lvl(coordinator) == 0.0
        await coordinator.async_set_enabled(True)
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 3)
        assert sent == [21.0, 21.0, 21.5]

    async def test_switching_on_a_room_that_is_already_on_keeps_the_boost(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        await coordinator.async_set_enabled(True)
        assert lvl(coordinator) == 1.0
        sent = await run(hass, coordinator, calls, freezer, [19.0])
        assert sent == [22.5]

    async def test_a_fresh_air_pause_ends_it_and_the_next_run_starts_from_zero(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        await coordinator.async_start_fresh_air_pause(dt_util.utcnow())
        assert calls[-1].service == "turn_off"
        assert lvl(coordinator) == 0.0
        before = len(calls)
        await tick(hass, coordinator, freezer, 19.0, unit="off", minutes=30)
        assert len(calls) == before
        await tick(hass, coordinator, freezer, 19.0, unit="off", minutes=31)
        assert _sent(calls, before) == 21.0
        assert await run(hass, coordinator, calls, freezer, [19.0] * 2) == [21.0, 21.5]

    async def test_a_fresh_air_pause_ends_it_when_the_unit_is_unavailable(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        hass.states.async_set(CLIMATE, "unavailable")
        before = len(calls)
        await coordinator.async_start_fresh_air_pause(dt_util.utcnow())
        assert len(calls) == before
        assert lvl(coordinator) == 0.0

    async def test_a_change_of_the_mode_selector_resets_it(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        coordinator.hvac_mode = unit_mode()
        sent = await run(hass, coordinator, calls, freezer, [19.0])
        assert lvl(coordinator) == 0.0
        assert sent == [21.0]

    async def test_a_restart_starts_the_staircase_again(
        self, hass, mock_config_entry, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT)
        assert lvl(coordinator) == 2.0
        restarted = ClimateAdaptCoordinator(hass, mock_config_entry)
        prepare_live(restarted, target=21.5, room=19.0)
        assert lvl(restarted) == 0.0
        sent = await run(hass, restarted, calls, freezer, [19.0] * 3)
        assert sent == [21.0, 21.0, 21.5]
        restarted.async_stop_periodic()

    async def test_switching_it_off_drops_the_next_tick_to_the_normal_setpoint(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        sent_before = len(calls)
        await coordinator.async_set_setpoint_boost(enabled=False)
        assert len(calls) == sent_before
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 4)
        assert sent == [21.0] * 4
        assert lvl(coordinator) == 0.0

    async def test_switching_it_back_on_mid_run_steps_at_once_if_the_room_still_lags(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await coordinator.async_set_setpoint_boost(enabled=False)
        assert set(await run(hass, coordinator, calls, freezer, [19.0] * 6)) == {21.0}
        assert lvl(coordinator) == 0.0
        await coordinator.async_set_setpoint_boost(enabled=True)
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 3)
        # The run is 90 min old and flat: the first tick steps, then the timer restarts.
        assert sent == [21.5, 21.5, 22.0]

    async def test_a_lowered_maximum_brings_the_next_tick_down_to_it(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT)
        assert lvl(coordinator) == 2.0
        await coordinator.async_set_setpoint_boost(limit=0.5)
        sent = await run(hass, coordinator, calls, freezer, [19.0])
        assert sent == [21.5]
        assert bst(coordinator) == 0.5

    async def test_a_dry_run_is_never_boosted_and_ends_the_run(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        coordinator.humidity = 80.0
        hass.states.async_set("sensor.office_humidity", "80.0")
        coordinator.dry_mode_enabled = True
        await run(hass, coordinator, calls, freezer, [21.5] * 4, unit="dry", mirror=False)
        assert coordinator.comfort["action"] == "dry"
        assert lvl(coordinator) == 0.0
        assert coordinator.comfort["setpoint_boost"] == 0.0
        assert coordinator.comfort["unit_setpoint"] == coordinator.comfort["setpoint"]

    async def test_a_fan_run_is_never_boosted_and_ends_the_run(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        await run(hass, coordinator, calls, freezer, [22.8] * 4, unit="fan_only", mirror=False)
        assert coordinator.comfort["action"] == "fan"
        assert lvl(coordinator) == 0.0
        assert coordinator.comfort["setpoint_boost"] == 0.0
        assert coordinator.comfort["unit_setpoint"] == coordinator.comfort["setpoint"]

    async def test_keep_climate_on_holding_a_direction_sends_the_plain_setpoint(
        self, hass, coordinator, calls, freezer
    ) -> None:
        coordinator.keep_climate_on = True
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        # The unit is left in fan only while the room is inside the band: the held
        # direction is sent as the plain setpoint, never boosted.
        room = 21.5 if d() == 1 else 22.0
        sent = await run(hass, coordinator, calls, freezer, [room], unit="fan_only", mirror=False)
        at = COOL_SP if d() == -1 else HEAT_SP
        assert f"holding {unit_mode()} at {at:.1f} C" in coordinator.comfort["reason"]
        assert sent == [21.0]
        assert bst(coordinator) == 0.0
        assert heq(coordinator.comfort["unit_setpoint"]) == 21.0
        assert lvl(coordinator) == 0.0

    async def test_keep_climate_on_does_not_change_a_plain_run(
        self, hass, coordinator, calls, freezer
    ) -> None:
        coordinator.keep_climate_on = True
        sent = await run(hass, coordinator, calls, freezer, FLAT)
        assert sent == STAIRCASE


async def visit(
    hass: HomeAssistant,
    c: ClimateAdaptCoordinator,
    freezer: Any,
    unit: str | None,
    path: str,
    *,
    room: float = 19.0,
    minutes: float = 15,
) -> None:
    """One tick with the unit in `unit` (None: the entity is gone), by one of the two paths."""
    freezer.tick(timedelta(minutes=minutes))
    hass.states.async_set(ROOM, str(heq(room)))
    c.temperature = c.perceived_temp = heq(room)
    c.perceived_temp_valid = True
    if unit is None:
        hass.states.async_remove(CLIMATE)
    elif unit in ("unavailable", "unknown"):
        hass.states.async_set(CLIMATE, unit)
    else:
        hass.states.async_set(CLIMATE, unit_mode() if unit == "heat" else unit, FULL_UNIT)
    if path == "update":
        await c._async_update_data()
    else:
        await c.make_decision(hass.states.get(CLIMATE))


@pytest.mark.usefixtures("both")
class TestAnUnreachableUnitEndsTheBoost:
    @pytest.mark.parametrize("path", ["decision", "update"])
    @pytest.mark.parametrize("gone", ["unavailable", "unknown", None])
    async def test_two_hours_out_of_reach_end_it_and_the_first_command_is_plain(
        self, hass, coordinator, calls, freezer, *, gone, path
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        for _ in range(8):
            await visit(hass, coordinator, freezer, gone, path)
            assert lvl(coordinator) == 0.0
        assert bst(coordinator) == 0.0
        assert coordinator.comfort["unit_setpoint"] == coordinator.comfort["setpoint"]
        # The first reading after a long gap may wait for a second one (input recovery).
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 2)
        assert next(s for s in sent if s is not None) == 21.0
        assert lvl(coordinator) == 0.0
        assert bst(coordinator) == 0.0
        assert heq(coordinator.comfort["unit_setpoint"]) == 21.0

    @pytest.mark.parametrize("path", ["decision", "update"])
    @pytest.mark.parametrize("gone", ["unavailable", None])
    async def test_the_next_step_comes_a_full_thirty_minutes_after_the_return(
        self, hass, coordinator, calls, freezer, *, gone, path
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        await visit(hass, coordinator, freezer, gone, path, minutes=5)
        # The room readings from before the gap are old; the first tick back may not
        # measure against them and step at once.
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 3, minutes=30)
        assert sent == [21.0, 21.5, 22.0]
        assert lvl(coordinator) == 1.0

    @pytest.mark.parametrize("gone", ["unavailable", "unknown"])
    async def test_a_run_that_starts_while_the_unit_is_out_of_reach_builds_no_level(
        self, hass, coordinator, calls, freezer, gone
    ) -> None:
        for _ in range(12):
            await visit(hass, coordinator, freezer, gone, "decision")
            assert lvl(coordinator) == 0.0
            assert bst(coordinator) == 0.0
        sent = await run(hass, coordinator, calls, freezer, [19.0] * 3)
        assert sent == [21.0, 21.0, 21.5]

    async def test_a_reachable_unit_through_the_update_path_keeps_the_boost(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert lvl(coordinator) == 1.0
        await visit(hass, coordinator, freezer, "heat", "update", minutes=1)
        assert lvl(coordinator) == 1.0
        assert await run(hass, coordinator, calls, freezer, [19.0]) == [22.5]

    @pytest.mark.parametrize("gone", ["unavailable", "unknown"])
    async def test_a_view_that_does_not_act_shows_no_boost_and_changes_nothing(
        self, hass, coordinator, calls, freezer, gone
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        committed = coordinator._boost
        assert committed.level != 0
        hass.states.async_set(CLIMATE, gone)
        view = coordinator._evaluate_comfort(
            dt_util.utcnow(), hass.states.get(CLIMATE), shadow=False, allow_stale=False
        )
        assert view is not None
        assert view.boost.level == 0.0
        assert view.unit_setpoint == view.decision.setpoint
        assert coordinator.comfort["setpoint_boost"] == 0.0
        assert coordinator._boost == committed


NIGHT = CoastInputs(night=True, forecast_min=9.0, forecast_hours=8, ceiling=25.0, margin=0.0)
DUSK = replace(NIGHT, night=False, dusk=True, dusk_note="sun 4.0 deg, outside 6.0 K cooler")


def in_coast(inputs: CoastInputs):
    """Put the room in a real coast window: the ladder is told, it is not faked."""
    return patch.object(
        ClimateAdaptCoordinator, "_coast_inputs", lambda *_args: inputs
    )


def window_room() -> float:
    """A room in the coast window with the run still on: over the band's low edge (heat)
    or over the coast ceiling, where coast lets cooling run (cool)."""
    return 19.6 if d() == 1 else 25.5


@pytest.mark.usefixtures("both")
class TestCoastWindow:
    @pytest.mark.parametrize("window", [NIGHT, DUSK], ids=["night", "dusk"])
    async def test_a_run_inside_a_coast_window_is_boosted(
        self, hass, coordinator, calls, freezer, window
    ) -> None:
        seen: list[bool] = []
        real = coordinator_module.decide

        def spy(inp: Any, state: Any) -> Any:
            decision = real(inp, state)
            if inp.commands_unit:
                seen.append(decision.coast is not None and decision.coast.window)
            return decision

        rooms = [window_room()] * 14
        with in_coast(window), patch.object(coordinator_module, "decide", spy):
            sent = await run(hass, coordinator, calls, freezer, rooms, mirror=False)
        assert seen
        assert all(seen)
        assert sent == STAIRCASE + [23.0] * 4
        assert lvl(coordinator) == 2.0

    async def test_a_coast_starting_mid_run_keeps_the_boost(
        self, hass, coordinator, calls, freezer
    ) -> None:
        room = window_room()
        await run(hass, coordinator, calls, freezer, [room] * 6, mirror=False)
        assert lvl(coordinator) == 1.0
        with in_coast(NIGHT):
            sent = await run(hass, coordinator, calls, freezer, [room] * 3, mirror=False)
        assert sent == [22.5, 22.5, 23.0]
        assert lvl(coordinator) == 2.0


class TestTheCoastStillDecidesWhetherARunStarts:
    async def test_a_coast_that_holds_cooling_back_leaves_nothing_to_boost(
        self, hass, coordinator, calls, freezer
    ) -> None:
        with in_coast(NIGHT):
            await run(hass, coordinator, calls, freezer, [24.0] * 8, unit="off", mirror=False)
        assert "Coasting" in coordinator.comfort["reason"]
        assert coordinator.comfort["action"] in ("fan", "off")
        assert coordinator._boost.level == 0.0
        assert not [c for c in calls if c.data.get("hvac_mode") == "cool"]


@pytest.mark.usefixtures("both")
class TestSentAgainstTheTarget:
    async def test_the_command_is_boosted_the_target_and_decision_are_not(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        assert heq(calls[-1].data["temperature"]) == 22.0
        view = coordinator.comfort
        assert heq(view["setpoint"]) == 21.0
        assert heq(view["unit_setpoint"]) == 22.0
        assert view["setpoint_boost"] == d() * 1.0
        assert heq(coordinator.get_published_target()) == 21.0
        assert coordinator._ladder_state.last_run == unit_mode()

    async def test_the_ledger_carries_the_sent_value(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:6])
        entry = coordinator._command_ledger[-1]
        assert heq(entry["temperature"]) == 22.0
        assert entry["mode"] == unit_mode()

    async def test_the_band_and_comfort_target_do_not_move(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, [19.0])
        plain = {k: coordinator.comfort[k] for k in ("comfort_temperature", "band_low", "band_high")
                 if k in coordinator.comfort}
        await run(hass, coordinator, calls, freezer, FLAT[:8])
        assert lvl(coordinator) > 0
        again = {k: coordinator.comfort[k] for k in plain}
        assert again == plain


class TestTheStatusText:
    PLAIN = (
        "Room 19.0 C is below the comfort band (band 19.5-23.0, comfort 21.5, cooling "
        "starts over 22.3): heating to 21.0 C."
    )

    async def test_with_no_boost_the_reason_is_as_it_was(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, [19.0])
        view = coordinator.comfort
        assert view["reason"] == self.PLAIN
        assert view["setpoint_boost"] == 0.0
        assert view["unit_setpoint"] == 21.0

    async def test_with_a_heat_boost_it_says_what_is_sent_and_why(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, FLAT[:5])
        view = coordinator.comfort
        assert view["reason"] == self.PLAIN.replace(
            "heating to 21.0 C.",
            "heating to 21.0 C, unit set 22.0 C (+1.0 boost: room 19.0 C after 60 min).",
        )
        assert view["setpoint_boost"] == 1.0
        assert view["unit_setpoint"] == 22.0

    async def test_with_a_cool_boost_the_sign_is_minus(
        self, hass, coordinator, calls, freezer
    ) -> None:
        await run(hass, coordinator, calls, freezer, [25.5] * 5, unit="cool", mirror=False)
        view = coordinator.comfort
        assert view["reason"].endswith(
            "cooling to 23.5 C, unit set 22.5 C (-1.0 boost: room 25.5 C after 60 min)."
        )
        assert view["setpoint"] == 23.5
        assert view["unit_setpoint"] == 22.5
        assert view["setpoint_boost"] == -1.0
        assert calls[-1].data["temperature"] == 22.5


@pytest.fixture
async def live(hass: HomeAssistant, mock_config_entry, calls, freezer):
    """The entry set up for real: the climate listener and the entities exist."""
    mock_config_entry.add_to_hass(hass)
    register_climate(hass, calls)
    hass.states.async_set(ROOM, "19.0")
    hass.states.async_set("sensor.office_humidity", "50.0")
    hass.states.async_set(CLIMATE, "heat", FULL_UNIT)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = hass.data[DOMAIN][mock_config_entry.entry_id]
    prepare_live(c, target=21.5, room=19.0)
    c.manual_override_until = None
    calls.clear()
    yield c
    c.async_stop_periodic()


async def in_the_run_mode(hass: HomeAssistant, live: Any, calls: list[ServiceCall]) -> None:
    """Put the unit in the mode of the run under test as the integration found it."""
    hass.states.async_set(CLIMATE, unit_mode(), FULL_UNIT)
    await hass.async_block_till_done()
    live.manual_override_until = None
    live.last_external_change = None
    calls.clear()


@pytest.mark.usefixtures("both")
class TestOwnCommandAndManualChange:
    async def test_the_boosted_command_is_not_a_manual_change(
        self, hass, live, calls, freezer
    ) -> None:
        await in_the_run_mode(hass, live, calls)
        await run(hass, live, calls, freezer, FLAT[:6])
        assert lvl(live) == 1.0
        sent = calls[-1]
        assert heq(sent.data["temperature"]) == 22.0
        # The unit echoes the boosted setpoint under the context the command used.
        echoed = {**FULL_UNIT, "temperature": sent.data["temperature"]}
        hass.states.async_set(CLIMATE, unit_mode(), echoed, context=sent.context)
        await hass.async_block_till_done()
        assert not live.manual_override_active()
        assert live.last_external_change is None
        assert lvl(live) == 1.0
        # The next tick sees the unit still showing that setpoint, as a real unit does,
        # so the climb goes on from 22.0 instead of a cooldown or a restart.
        sent_next = await run(hass, live, calls, freezer, [19.0], attrs=echoed)
        assert sent_next == [22.5]
        assert lvl(live) == 1.5
        assert not live.manual_override_active()

    async def test_the_same_value_from_the_user_is_a_manual_change_and_resets_it(
        self, hass, live, calls, freezer
    ) -> None:
        await in_the_run_mode(hass, live, calls)
        await run(hass, live, calls, freezer, FLAT[:6])
        assert lvl(live) == 1.0
        hass.states.async_set(
            CLIMATE, unit_mode(), {**FULL_UNIT, "temperature": heq(22.0)}
        )
        await hass.async_block_till_done()
        assert live.manual_override_active()
        assert lvl(live) == 0.0
        before = len(calls)
        await tick(hass, live, freezer, 19.0)
        assert len(calls) == before

    async def test_after_the_cooldown_the_staircase_starts_over(
        self, hass, live, calls, freezer
    ) -> None:
        await in_the_run_mode(hass, live, calls)
        await run(hass, live, calls, freezer, FLAT[:6])
        by_hand = {**FULL_UNIT, "temperature": heq(23.5)}
        hass.states.async_set(CLIMATE, unit_mode(), by_hand)
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=live.manual_cooldown_minutes + 1))
        sent = await run(hass, live, calls, freezer, [19.0] * 3, attrs=by_hand)
        assert sent[0] == 21.0
        assert 21.5 not in sent[:2]


PREFIX = DOMAIN.lower()
SWITCH = f"switch.{PREFIX}_setpoint_boost"
NUMBER = f"number.{PREFIX}_setpoint_boost_max"


class TestTheEntities:
    async def test_the_switch_defaults_on(self, hass, live) -> None:
        assert hass.states.get(SWITCH).state == "on"
        assert live.setpoint_boost_enabled is True

    @pytest.mark.usefixtures("live")
    async def test_the_number_defaults_to_two_with_its_range(self, hass) -> None:
        state = hass.states.get(NUMBER)
        assert float(state.state) == 2.0
        assert state.attributes["min"] == 0.0
        assert state.attributes["max"] == 3.0
        assert state.attributes["step"] == 0.5
        assert state.attributes["unit_of_measurement"] == "K"

    @pytest.mark.parametrize(
        ("was_on", "turns_on"), [(True, False), (False, True), (True, True)]
    )
    async def test_the_room_switch_ends_a_boost_only_when_it_changes(
        self, hass, live, mock_config_entry, was_on, turns_on
    ) -> None:
        boost = BoostState(level=1.0, run_start=dt_util.utcnow(), direction=1)
        live.enabled = was_on
        live._boost = boost
        room_switch = er.async_get(hass).async_get_entity_id(
            "switch", DOMAIN, f"{mock_config_entry.entry_id}_enabled"
        )
        await hass.services.async_call(
            "switch",
            "turn_on" if turns_on else "turn_off",
            {"entity_id": room_switch},
            blocking=True,
        )
        assert live.enabled is turns_on
        assert live._boost == (BoostState() if was_on != turns_on else boost)

    async def test_the_switch_and_number_drive_the_coordinator_and_send_nothing(
        self, hass, live, calls
    ) -> None:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
        )
        await hass.services.async_call(
            "number", "set_value", {"entity_id": NUMBER, "value": 1.5}, blocking=True
        )
        assert live.setpoint_boost_enabled is False
        assert live.setpoint_boost_max == 1.5
        assert hass.states.get(SWITCH).state == "off"
        assert float(hass.states.get(NUMBER).state) == 1.5
        assert calls == []

    async def test_both_survive_a_reload(self, hass, live, mock_config_entry) -> None:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
        )
        await hass.services.async_call(
            "number", "set_value", {"entity_id": NUMBER, "value": 3.0}, blocking=True
        )
        live.async_stop_periodic()
        await hass.config_entries.async_reload(mock_config_entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(SWITCH).state == "off"
        assert float(hass.states.get(NUMBER).state) == 3.0
        again = hass.data[DOMAIN][mock_config_entry.entry_id]
        assert (again.setpoint_boost_enabled, again.setpoint_boost_max) == (False, 3.0)
        again.async_stop_periodic()

    async def test_a_store_that_predates_them_gets_the_defaults(self, live) -> None:
        live._load_setpoint_boost({})
        assert (live.setpoint_boost_enabled, live.setpoint_boost_max) == (True, 2.0)

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [(0.5, 0.5), (7.0, 3.0), (-1.0, 0.0), (1.2, 1.0), ("x", 2.0), (True, 2.0), (None, 2.0)],
    )
    async def test_a_stray_stored_maximum_is_clamped_or_defaulted(
        self, live, stored, expected
    ) -> None:
        live._load_setpoint_boost({"setpoint_boost_max": stored})
        assert live.setpoint_boost_max == expected

    @pytest.mark.parametrize(
        ("stored", "expected"), [(False, False), (True, True), ("no", True), (None, True)]
    )
    async def test_a_stray_stored_switch_is_defaulted(self, live, stored, expected) -> None:
        live._load_setpoint_boost({"setpoint_boost_enabled": stored})
        assert live.setpoint_boost_enabled is expected

    async def test_diagnostics_report_them(self, live) -> None:
        await live.async_set_setpoint_boost(enabled=False, limit=1.0)
        modes = live.build_diagnostics()["modes"]
        assert (modes["setpoint_boost_enabled"], modes["setpoint_boost_max"]) == (False, 1.0)
        assert modes["setpoint_boost"] == 0.0

    def test_the_names_are_in_the_translations(self) -> None:
        path = Path("custom_components/climate_adapt/translations/en.json")
        entity = json.loads(path.read_text())["entity"]
        assert entity["switch"]["setpoint_boost"]["name"] == "Setpoint boost"
        assert entity["number"]["setpoint_boost_max"]["name"] == "Setpoint boost max"
