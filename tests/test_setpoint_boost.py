# SPDX-License-Identifier: Apache-2.0
"""The setpoint boost step function: move the setpoint SENT when the room does not follow.

Pure logic, no Home Assistant. Every behaviour test runs twice, once for a heat run
(setpoint 21.0 C, room under it) and once for its mirror image, a cool run (setpoint
23.0 C, room over it): the cool numbers are the heat numbers reflected about the
setpoint, so the two directions must give the same staircase, with the sign flipped.
Ticks every 15 minutes.
"""

from __future__ import annotations

import itertools
import random
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.climate_adapt.setpoint_boost import (
    COOL,
    HEAT,
    MOVED_CAPPED,
    MOVED_DOWN,
    MOVED_RESET,
    MOVED_UP,
    NONE,
    BoostState,
    boosted_reason,
    level_cap,
    step_boost,
)

T0 = datetime(2031, 11, 12, 12, 0, tzinfo=UTC)
HEAT_SP = 21.0
COOL_SP = 23.0
_STATE = {"d": HEAT}


@pytest.fixture(autouse=True, params=[HEAT, COOL], ids=["heat", "cool"])
def direction(request: pytest.FixtureRequest) -> int:
    _STATE["d"] = request.param
    return request.param


def sp() -> float:
    return HEAT_SP if _STATE["d"] == HEAT else COOL_SP


def mir(value: float) -> float:
    """A heat-run number as the same number for the run under test."""
    return round(sp() + _STATE["d"] * (value - HEAT_SP), 6)


def lv(state: BoostState) -> float:
    """The level as a size: positive in the direction of the boost."""
    return state.level * _STATE["d"] + 0.0


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


class Tick:
    """One tick's result with the level read as a size."""

    def __init__(self, step) -> None:
        self.state = step.state
        self.moved = step.moved
        self.level = lv(step.state)


def tick(state: BoostState, minutes: float, room: float, **kw) -> Tick:
    args = {
        "direction": _STATE["d"],
        "may_step": True,
        "fresh": True,
        "setpoint": sp(),
        "limit": 2.0,
        "bound": None,
        "step": 0.5,
    }
    if kw.get("bound") is not None:
        kw["bound"] = mir(kw["bound"])
    if kw.get("heating") is False:
        kw.pop("heating")
        kw["direction"] = NONE
    args.update(kw)
    return Tick(step_boost(state, now=at(minutes), room=mir(room), **args))


def run(rooms: list[float], **kw) -> list[float]:
    """The level (as a size) after each 15-minute tick, the first tick at minute 0."""
    state, levels = BoostState(), []
    for index, room in enumerate(rooms):
        state = tick(state, 15 * index, room, **kw).state
        levels.append(lv(state))
    return levels


class TestStepUp:
    def test_nothing_before_the_wait_then_a_step_at_30_minutes(self) -> None:
        assert run([19.0] * 3) == [0.0, 0.0, 0.5]

    def test_the_staircase_repeats_every_30_minutes_and_stops_at_the_limit(self) -> None:
        assert run([19.0] * 13) == [
            0.0, 0.0, 0.5, 0.5, 1.0, 1.0, 1.5, 1.5, 2.0, 2.0, 2.0, 2.0, 2.0,
        ]  # fmt: skip

    def test_a_tick_that_comes_late_steps_once_and_restarts_the_timer(self) -> None:
        state = tick(BoostState(), 0, 19.0).state
        state = tick(state, 50, 19.0).state
        assert lv(state) == 0.5
        assert tick(state, 70, 19.0).level == 0.5
        assert tick(state, 80, 19.0).level == 1.0

    def test_the_limit_is_the_number(self) -> None:
        assert max(run([19.0] * 13, limit=1.0)) == 1.0
        assert run([19.0] * 11, limit=3.0)[-1] == 2.5
        assert run([19.0] * 13, limit=3.0)[-1] == 3.0
        assert run([19.0] * 17, limit=3.0)[-1] == 3.0
        assert run([19.0] * 13, limit=0.0) == [0.0] * 13

    def test_it_stops_at_the_units_max_temp_and_the_level_is_what_is_sent(self) -> None:
        levels = run([19.0] * 13, limit=3.0, bound=22.5)
        assert max(levels) == 1.5
        sent = sp() + _STATE["d"] * max(levels)
        assert (sent - mir(22.5)) * _STATE["d"] <= 1e-9

    def test_a_max_temp_that_is_not_on_the_step_never_rounds_past_it(self) -> None:
        assert max(run([19.0] * 13, limit=3.0, bound=22.7)) == 1.5

    def test_a_max_temp_under_the_setpoint_means_no_boost(self) -> None:
        assert run([19.0] * 5, bound=20.0) == [0.0] * 5

    def test_a_unit_that_steps_by_a_whole_degree_gets_whole_degree_steps(self) -> None:
        assert run([19.0] * 5, step=1.0) == [0.0, 0.0, 1.0, 1.0, 2.0]

    def test_no_step_when_the_gap_is_one_degree_or_less(self) -> None:
        assert max(run([20.0] * 9)) == 0.0
        assert max(run([20.1] * 9)) == 0.0
        assert run([19.99] * 3)[-1] == 0.5

    def test_no_step_when_the_room_has_risen_by_the_minimum_or_more(self) -> None:
        assert run([19.0, 19.15, 19.3])[-1] == 0.0
        assert run([19.0, 19.15, 19.29])[-1] == 0.5

    def test_a_room_that_rose_early_and_then_stalled_is_boosted(self) -> None:
        # +0.8 in the first 30 minutes, then flat for 30 more: the last 30 minutes moved 0.
        assert run([19.0, 19.4, 19.8, 19.8, 19.8]) == [0.0, 0.0, 0.0, 0.0, 0.5]

    def test_the_window_slides_so_a_climb_that_keeps_going_is_never_boosted(self) -> None:
        assert max(run([17.0 + 0.2 * index for index in range(14)])) == 0.0

    def test_a_climb_too_slow_for_the_window_is_boosted_at_the_first_look(self) -> None:
        assert run([17.0 + 0.1 * index for index in range(4)]) == [0.0, 0.0, 0.5, 0.5]

    def test_a_stall_after_a_long_climb_steps_as_soon_as_the_last_window_is_slow(self) -> None:
        rooms = [17.0 + 0.2 * index for index in range(10)] + [18.8] * 3
        levels = run(rooms)
        assert levels[:10] == [0.0] * 10
        assert levels[10] == 0.5

    def test_a_noisy_reading_delays_a_step_by_one_tick_not_for_ever(self) -> None:
        # +0.3 on one reading only: that window reads as a rise, the next one does not.
        assert run([19.0, 19.0, 19.3, 19.0, 19.0]) == [0.0, 0.0, 0.0, 0.5, 0.5]

    def test_a_coarse_sensor_hides_a_steady_climb_and_the_boost_steps(self) -> None:
        # 0.8 K per hour is a healthy climb (0.4 K per window). A 0.1 K sensor shows it;
        # a 0.5 K sensor is flat for half an hour at a time, which reads as a stall.
        # A known limit of the sliding window, described in how-it-works: on a climb this
        # long (4.5 K) it reaches the cap.
        climb = [16.5 + 0.2 * index for index in range(20)]
        assert max(run([round(room, 1) for room in climb])) == 0.0
        assert max(run([int(room / 0.5 + 1e-9) * 0.5 for room in climb])) == 2.0

    def test_the_readings_kept_are_the_window_and_no_more(self) -> None:
        state = BoostState()
        for index in range(40):
            state = tick(state, 15 * index, 19.0 + 0.001 * index).state
            assert len(state.readings) <= 3
            assert state.anchor == state.readings[0]

    def test_a_falling_room_counts_as_not_responding(self) -> None:
        assert run([19.5, 19.3, 19.0])[-1] == 0.5

    def test_the_rise_is_measured_from_the_last_step_not_from_the_run_start(self) -> None:
        rooms = [19.0, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6]
        assert run(rooms) == [0.0, 0.0, 0.5, 0.5, 1.0, 1.0, 1.5]

    def test_a_tick_without_a_fresh_reading_does_not_step(self) -> None:
        state = tick(BoostState(), 0, 19.0).state
        state = tick(state, 15, 19.0).state
        assert tick(state, 30, 19.0, fresh=False).level == 0.0
        assert tick(state, 30, 19.0).level == 0.5

    def test_a_reading_that_is_not_fresh_is_not_the_start_of_the_window(self) -> None:
        state = tick(BoostState(), 0, 19.0, fresh=False).state
        assert state.anchor is None
        state = tick(state, 15, 19.0).state
        assert state.anchor == (at(15), mir(19.0))
        assert tick(state, 30, 19.0).level == 0.0
        assert tick(state, 45, 19.0).level == 0.5

    def test_a_forced_tick_does_not_step_but_keeps_the_level(self) -> None:
        state = BoostState(
            level=_STATE["d"] * 1.0,
            run_start=at(0),
            last_step=at(0),
            readings=((at(0), mir(19.0)),),
            direction=_STATE["d"],
        )
        step = tick(state, 60, 19.0, may_step=False)
        assert step.level == 1.0
        assert step.moved is None

    def test_a_unit_with_a_fine_step_ends_on_its_own_max_temp(self) -> None:
        state = BoostState()
        levels = []
        for minute in range(0, 241, 15):
            state = tick(state, minute, 19.0, bound=22.7, step=0.1).state
            levels.append(lv(state))
        assert max(levels) == 1.7

    def test_a_step_up_is_reported_as_one(self) -> None:
        state = tick(BoostState(), 0, 19.0).state
        state = tick(state, 15, 19.0).state
        step = tick(state, 30, 19.0)
        assert (step.level, step.moved) == (0.5, MOVED_UP)

    def test_the_first_tick_after_a_restart_starts_a_new_run_at_zero(self) -> None:
        assert tick(BoostState(), 0, 19.0).level == 0.0


class TestBackOff:
    def _at_two(self) -> BoostState:
        state = BoostState()
        for minute in range(0, 121, 15):
            state = tick(state, minute, 19.0).state
        assert lv(state) == 2.0
        return state

    def test_one_step_per_tick_from_the_setpoint_minus_0_3(self) -> None:
        state = self._at_two()
        levels = []
        moves = []
        for index, room in enumerate([20.7, 20.8, 20.85, 20.9, 20.95]):
            step = tick(state, 135 + 15 * index, room)
            state = step.state
            levels.append(lv(state))
            moves.append(step.moved)
        assert levels == [1.5, 1.0, 0.5, 0.0, 0.0]
        assert moves == [MOVED_DOWN, MOVED_DOWN, MOVED_DOWN, MOVED_DOWN, None]

    def test_between_one_degree_and_0_3_under_the_boost_holds(self) -> None:
        state = self._at_two()
        for index, room in enumerate([20.0, 20.3, 20.69, 20.1]):
            step = tick(state, 135 + 15 * index, room)
            assert step.level == 2.0
            assert step.moved is None
            state = step.state

    def test_each_step_down_restarts_the_up_timer(self) -> None:
        state = self._at_two()
        state = tick(state, 135, 20.75).state
        assert lv(state) == 1.5
        assert tick(state, 150, 19.0).level == 1.5
        assert tick(state, 164, 19.0).level == 1.5
        assert tick(state, 165, 19.0).level == 2.0

    def test_a_down_step_needs_a_fresh_reading(self) -> None:
        state = self._at_two()
        assert tick(state, 135, 20.9, fresh=False).level == 2.0
        assert tick(state, 135, 20.9, may_step=False).level == 2.0

    def test_never_below_zero_or_below_the_normal_setpoint(self) -> None:
        step = tick(BoostState(), 0, 20.9)
        assert step.level == 0.0
        assert step.moved is None


class TestResets:
    def _boosted(self) -> BoostState:
        state = BoostState()
        for minute in (0, 15, 30, 45, 60):
            state = tick(state, minute, 19.0).state
        assert lv(state) == 1.0
        return state

    def test_the_run_ending_resets_everything(self) -> None:
        step = tick(self._boosted(), 75, 19.0, heating=False)
        assert step.state == BoostState()
        assert step.moved == MOVED_RESET

    def test_a_reset_with_no_boost_is_not_reported(self) -> None:
        assert tick(BoostState(), 0, 19.0, heating=False).moved is None

    def test_a_new_run_after_an_end_starts_its_clock_again(self) -> None:
        state = tick(self._boosted(), 75, 19.0, heating=False).state
        state = tick(state, 90, 19.0).state
        assert tick(state, 105, 19.0).level == 0.0
        assert tick(state, 120, 19.0).level == 0.5

    def test_a_change_of_run_key_is_a_new_run(self) -> None:
        state = self._boosted()
        step = tick(state, 75, 19.0, key="auto/heat_cool")
        assert step.level == 0.0
        assert step.moved == MOVED_RESET
        assert step.state.run_start == at(75)

    def test_a_lowered_limit_on_a_tick_without_a_fresh_reading_starts_no_window(self) -> None:
        step = tick(self._boosted(), 75, 19.0, limit=0.5, fresh=False)
        assert step.level == 0.5
        assert step.state.anchor is None

    def test_a_lowered_limit_drops_the_level_on_the_next_tick(self) -> None:
        step = tick(self._boosted(), 75, 19.0, limit=0.5)
        assert step.level == 0.5
        assert step.moved == MOVED_CAPPED
        assert step.state.last_step == at(75)

    def test_a_switch_off_is_a_limit_of_zero(self) -> None:
        assert tick(self._boosted(), 75, 19.0, limit=0.0).level == 0.0

    def test_a_forced_tick_still_obeys_a_lowered_limit(self) -> None:
        assert tick(self._boosted(), 75, 19.0, limit=0.0, may_step=False).level == 0.0

    def test_a_dropped_max_temp_drops_the_level_too(self) -> None:
        assert tick(self._boosted(), 75, 19.0, bound=21.5).level == 0.5

    def test_after_a_drop_the_staircase_climbs_again_from_the_new_level(self) -> None:
        state = tick(self._boosted(), 75, 19.0, limit=0.5).state
        assert tick(state, 105, 19.0).level == 1.0


class TestUnits:
    def test_the_cap_is_on_the_units_grid(self) -> None:
        assert level_cap(2.0, 21.0, None, 0.5) == 2.0
        assert level_cap(2.0, 21.0, 22.2, 0.5) == 1.0
        assert level_cap(2.0, 21.0, 22.9, 0.5) == 1.5
        assert level_cap(2.0, 21.0, 22.2, 0.1) == 1.2
        assert level_cap(3.0, 21.0, 22.0, 1.0) == 1.0
        assert level_cap(-1.0, 21.0, None, 0.5) == 0.0

    def test_the_cap_with_no_usable_step_falls_back_to_half_a_degree(self) -> None:
        assert level_cap(1.7, 21.0, None, 0.0) == 1.5


class TestTheSentence:
    def test_a_plain_heat_reason_names_the_unit_setpoint_and_the_boost(self) -> None:
        reason = (
            "Room 18.9 C is below the comfort band (band 19.5-23.0, comfort 21.5, "
            "cooling starts over 22.3): heating to 21.0 C."
        )
        assert boosted_reason(
            reason,
            setpoint=21.0,
            unit_setpoint=22.0,
            level=1.0,
            room=18.9,
            minutes=60,
        ).endswith(
            "heating to 21.0 C, unit set 22.0 C (+1.0 boost: room 18.9 C after 60 min)."
        )

    def test_a_latched_reason_keeps_its_latch_word(self) -> None:
        reason = (
            "Room 19.8 C is inside the comfort band (x); continuing to heat to 21.0 C (latched)."
        )
        text = boosted_reason(
            reason, setpoint=21.0, unit_setpoint=21.5, level=0.5, room=19.8, minutes=30
        )
        assert text.endswith(
            "to 21.0 C (latched), unit set 21.5 C (+0.5 boost: room 19.8 C after 30 min)."
        )

    def test_any_other_sentence_gets_the_detail_appended(self) -> None:
        text = boosted_reason(
            "something else.",
            setpoint=21.0,
            unit_setpoint=21.5,
            level=0.5,
            room=19.8,
            minutes=30,
        )
        assert text.startswith("something else. Heating with unit set 21.5 C")


class TestDirection:
    """What differs between the two directions: the sign, the bounds, the numbers."""

    def test_a_heat_run_steps_up_and_a_cool_run_steps_down(self) -> None:
        heat = BoostState()
        cool = BoostState()
        for minute in (0, 15, 30):
            heat = step_boost(
                heat, now=at(minute), direction=HEAT, may_step=True, fresh=True,
                room=19.0, setpoint=21.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
            cool = step_boost(
                cool, now=at(minute), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
        assert heat.level == 0.5
        assert cool.level == -0.5

    def test_the_cool_staircase_goes_down_to_minus_the_limit_and_holds(self) -> None:
        state, sent = BoostState(), []
        for index in range(13):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
            sent.append(23.0 + state.level)
        assert sent == [
            23.0, 23.0, 22.5, 22.5, 22.0, 22.0, 21.5, 21.5, 21.0, 21.0, 21.0, 21.0, 21.0,
        ]  # fmt: skip

    def test_the_cool_staircase_stops_at_the_units_min_temp(self) -> None:
        state, sent = BoostState(), []
        for index in range(13):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=3.0, bound=21.7, step=0.5,
            ).state  # fmt: skip
            sent.append(23.0 + state.level)
        assert min(sent) == 22.0
        assert min(sent) >= 21.7

    def test_the_cool_staircase_stops_at_minus_the_limit_before_min_temp(self) -> None:
        state = BoostState()
        for index in range(13):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=1.0, bound=16.0, step=0.5,
            ).state  # fmt: skip
        assert state.level == -1.0

    def test_a_min_temp_over_the_setpoint_means_no_cool_boost(self) -> None:
        state = BoostState()
        for index in range(5):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=2.0, bound=24.0, step=0.5,
            ).state  # fmt: skip
        assert state.level == 0.0

    def test_cool_backs_off_one_step_per_tick_and_never_past_the_setpoint(self) -> None:
        state = BoostState()
        for index in range(9):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=25.0, setpoint=23.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
        assert state.level == -2.0
        levels = []
        for index, room in enumerate([23.3, 23.2, 23.1, 23.0, 22.8, 22.0]):
            state = step_boost(
                state, now=at(135 + 15 * index), direction=COOL, may_step=True, fresh=True,
                room=room, setpoint=23.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
            levels.append(state.level)
        assert levels == [-1.5, -1.0, -0.5, 0.0, 0.0, 0.0]

    def test_a_room_that_is_cooler_than_the_cool_setpoint_never_gets_a_cool_boost(self) -> None:
        state = BoostState()
        for index in range(13):
            state = step_boost(
                state, now=at(15 * index), direction=COOL, may_step=True, fresh=True,
                room=21.0, setpoint=23.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
        assert state.level == 0.0

    def test_a_change_of_direction_is_a_new_run(self) -> None:
        state = BoostState()
        for index in range(5):
            state = step_boost(
                state, now=at(15 * index), direction=HEAT, may_step=True, fresh=True,
                room=19.0, setpoint=21.0, limit=2.0, bound=None, step=0.5,
            ).state  # fmt: skip
        assert state.level == 1.0
        step = step_boost(
            state, now=at(75), direction=COOL, may_step=True, fresh=True,
            room=25.0, setpoint=23.0, limit=2.0, bound=None, step=0.5,
        )  # fmt: skip
        assert step.level == 0.0
        assert step.moved == MOVED_RESET
        assert step.state.direction == COOL

    def test_the_cap_for_cool_is_measured_down_to_min_temp(self) -> None:
        assert level_cap(2.0, 23.0, 21.7, 0.5, COOL) == 1.0
        assert level_cap(2.0, 23.0, None, 0.5, COOL) == 2.0
        assert level_cap(2.0, 23.0, 23.5, 0.5, COOL) == 0.0

    def test_a_cool_sentence_carries_the_minus_sign(self) -> None:
        reason = (
            "Room 25.2 C is above the comfort band (band 19.5-23.0, comfort 21.5, "
            "cooling starts over 22.3): cooling to 23.0 C."
        )
        assert boosted_reason(
            reason, setpoint=23.0, unit_setpoint=22.0, level=-1.0, room=25.2, minutes=60
        ).endswith(
            "cooling to 23.0 C, unit set 22.0 C (-1.0 boost: room 25.2 C after 60 min)."
        )

    def test_the_other_cool_sentences_end_the_same_way(self) -> None:
        for reason in (
            "Room 24.0 C is above the band (x): cooling now, not fan first, to 23.0 C.",
            "Room 22.5 C is inside the comfort band (x); continuing to cool to 23.0 C (latched).",
        ):
            text = boosted_reason(
                reason, setpoint=23.0, unit_setpoint=22.5, level=-0.5, room=24.0, minutes=30
            )
            assert "unit set 22.5 C (-0.5 boost: room 24.0 C after 30 min)" in text
            assert text.count("unit set") == 1

    def test_a_cool_run_on_the_fallback_sentence_says_cooling(self) -> None:
        text = boosted_reason(
            "something else.",
            setpoint=23.0,
            unit_setpoint=22.5,
            level=-0.5,
            room=24.0,
            minutes=30,
        )
        assert text.startswith("something else. Cooling with unit set 22.5 C (-0.5 boost")


class TestNoise:
    """Sensor jitter must neither flap the level nor stall the staircase."""

    def _runs(self, kind: str, runs: int = 1000) -> list[list[float]]:
        rng = random.Random(7)  # noqa: S311
        out = []
        for _ in range(runs):
            if kind == "uniform":
                rooms = [19.0 + rng.uniform(-0.25, 0.25) for _ in range(13)]
            else:
                rooms = [19.0 + rng.gauss(0, 0.15) for _ in range(13)]
            out.append(run(rooms))
        return out

    @pytest.mark.parametrize("kind", ["uniform", "gaussian"])
    def test_the_level_never_goes_down_and_never_skips_a_step(self, kind: str) -> None:
        for levels in self._runs(kind):
            assert all(b >= a for a, b in itertools.pairwise(levels))
            assert all(b - a <= 0.5 for a, b in itertools.pairwise(levels))

    @pytest.mark.parametrize("kind", ["uniform", "gaussian"])
    def test_a_flat_room_still_reaches_the_limit_inside_three_hours(self, kind: str) -> None:
        runs = self._runs(kind)
        assert sum(levels[-1] == 2.0 for levels in runs) / len(runs) >= 0.97

    def test_most_runs_are_not_delayed_at_all(self) -> None:
        runs = self._runs("uniform")
        on_time = sum(levels[8] == 2.0 for levels in runs) / len(runs)
        assert 0.6 <= on_time <= 0.8
