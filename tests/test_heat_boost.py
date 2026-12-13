# SPDX-License-Identifier: Apache-2.0
"""The heat boost step function: raise the setpoint SENT when the room does not follow.

Pure logic, no Home Assistant. Example numbers: heat setpoint 21.0 C, room well
under it, ticks every 15 minutes.
"""

from __future__ import annotations

import itertools
import random
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.climate_adapt.heat_boost import (
    MOVED_CAPPED,
    MOVED_DOWN,
    MOVED_RESET,
    MOVED_UP,
    BoostState,
    boosted_reason,
    level_cap,
    step_boost,
)

T0 = datetime(2031, 11, 12, 12, 0, tzinfo=UTC)
HS = 21.0


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def tick(state: BoostState, minutes: float, room: float, **kw):
    args = {
        "heating": True,
        "may_step": True,
        "fresh": True,
        "heat_setpoint": HS,
        "limit": 2.0,
        "max_temp": None,
        "step": 0.5,
    }
    args.update(kw)
    return step_boost(state, now=at(minutes), room=room, **args)


def run(rooms: list[float], **kw) -> list[float]:
    """The level after each 15-minute tick, the first tick at minute 0."""
    state, levels = BoostState(), []
    for index, room in enumerate(rooms):
        state = tick(state, 15 * index, room, **kw).state
        levels.append(state.level)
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
        assert state.level == 0.5
        assert tick(state, 70, 19.0).state.level == 0.5
        assert tick(state, 80, 19.0).state.level == 1.0

    def test_the_limit_is_the_number(self) -> None:
        assert max(run([19.0] * 13, limit=1.0)) == 1.0
        assert run([19.0] * 11, limit=3.0)[-1] == 2.5
        assert run([19.0] * 13, limit=3.0)[-1] == 3.0
        assert run([19.0] * 17, limit=3.0)[-1] == 3.0
        assert run([19.0] * 13, limit=0.0) == [0.0] * 13

    def test_it_stops_at_the_units_max_temp_and_the_level_is_what_is_sent(self) -> None:
        levels = run([19.0] * 13, limit=3.0, max_temp=22.5)
        assert max(levels) == 1.5
        assert HS + max(levels) <= 22.5

    def test_a_max_temp_that_is_not_on_the_step_never_rounds_past_it(self) -> None:
        assert max(run([19.0] * 13, limit=3.0, max_temp=22.7)) == 1.5

    def test_a_max_temp_under_the_setpoint_means_no_boost(self) -> None:
        assert run([19.0] * 5, max_temp=20.0) == [0.0] * 5

    def test_a_unit_that_steps_by_a_whole_degree_gets_whole_degree_steps(self) -> None:
        assert run([19.0] * 5, step=1.0) == [0.0, 0.0, 1.0, 1.0, 2.0]

    def test_no_step_when_the_gap_is_one_degree_or_less(self) -> None:
        assert max(run([20.0] * 9)) == 0.0
        assert max(run([20.1] * 9)) == 0.0
        assert run([19.99] * 3)[-1] == 0.5

    def test_no_step_when_the_room_has_risen_by_the_minimum_or_more(self) -> None:
        assert run([19.0, 19.15, 19.3])[-1] == 0.0
        assert run([19.0, 19.15, 19.29])[-1] == 0.5

    def test_a_falling_room_counts_as_not_responding(self) -> None:
        assert run([19.5, 19.3, 19.0])[-1] == 0.5

    def test_the_rise_is_measured_from_the_last_step_not_from_the_run_start(self) -> None:
        rooms = [19.0, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6]
        assert run(rooms) == [0.0, 0.0, 0.5, 0.5, 1.0, 1.0, 1.5]

    def test_a_tick_without_a_fresh_reading_does_not_step(self) -> None:
        state = tick(BoostState(), 0, 19.0).state
        state = tick(state, 15, 19.0).state
        assert tick(state, 30, 19.0, fresh=False).state.level == 0.0
        assert tick(state, 30, 19.0).state.level == 0.5

    def test_a_reading_that_is_not_fresh_is_not_the_start_of_the_window(self) -> None:
        state = tick(BoostState(), 0, 19.0, fresh=False).state
        assert state.anchor is None
        state = tick(state, 15, 19.0).state
        assert state.anchor == (at(15), 19.0)
        assert tick(state, 30, 19.0).state.level == 0.0
        assert tick(state, 45, 19.0).state.level == 0.5

    def test_a_forced_tick_does_not_step_but_keeps_the_level(self) -> None:
        state = BoostState(level=1.0, run_start=at(0), last_step=at(0), anchor=(at(0), 19.0))
        step = tick(state, 60, 19.0, may_step=False)
        assert step.level == 1.0
        assert step.moved is None

    def test_a_unit_with_a_fine_step_ends_on_its_own_max_temp(self) -> None:
        state = BoostState()
        levels = []
        for minute in range(0, 241, 15):
            state = tick(state, minute, 19.0, max_temp=22.7, step=0.1).state
            levels.append(state.level)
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
        assert state.level == 2.0
        return state

    def test_one_step_per_tick_from_the_setpoint_minus_0_3(self) -> None:
        state = self._at_two()
        levels = []
        moves = []
        for index, room in enumerate([20.7, 20.8, 20.85, 20.9, 20.95]):
            step = tick(state, 135 + 15 * index, room)
            state = step.state
            levels.append(state.level)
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
        assert state.level == 1.5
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
        assert state.level == 1.0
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
        assert tick(self._boosted(), 75, 19.0, max_temp=21.5).level == 0.5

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
            heat_setpoint=21.0,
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
            reason, heat_setpoint=21.0, unit_setpoint=21.5, level=0.5, room=19.8, minutes=30
        )
        assert text.endswith(
            "to 21.0 C (latched), unit set 21.5 C (+0.5 boost: room 19.8 C after 30 min)."
        )

    def test_any_other_sentence_gets_the_detail_appended(self) -> None:
        text = boosted_reason(
            "something else.",
            heat_setpoint=21.0,
            unit_setpoint=21.5,
            level=0.5,
            room=19.8,
            minutes=30,
        )
        assert text.startswith("something else. Heating with unit set 21.5 C")


class TestNoise:
    """Sensor jitter must neither flap the level nor stall the staircase."""

    def _runs(self, kind: str, runs: int = 2000) -> list[list[float]]:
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
