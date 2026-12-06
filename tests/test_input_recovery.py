# SPDX-License-Identifier: Apache-2.0
"""The recovery state machine on its own: plain values, no Home Assistant.

One input, looked at over time. The question each test answers is whether the
value in front of the loop is the first one after an outage and still waiting
for a second report, and what the tracker says about it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.climate_adapt.input_recovery import (
    DEFAULT_RECOVERY_HOLD_MINUTES,
    REASON_FIRST_VALUE,
    REASON_IDENTICAL,
    RECOVERY_HOLD_MINUTES_MAX,
    RECOVERY_HOLD_MINUTES_MIN,
    RECOVERY_HOLD_MINUTES_STEP,
    InputRecovery,
)

T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
WINDOW = 90.0
HOLD = 60.0


def _at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _look(
    track: InputRecovery,
    value: str | None,
    minutes: float,
    *,
    reported: float | None = None,
    hold: float = HOLD,
    loading: bool = False,
) -> bool:
    """Look at the input at minute `minutes`; its last report was at `reported`."""
    return track.observe(
        value,
        _at(minutes if reported is None else reported),
        _at(minutes),
        window=WINDOW,
        max_hold=hold,
        loading=loading,
    )


class TestTheSetting:
    def test_the_default_and_the_range(self) -> None:
        assert DEFAULT_RECOVERY_HOLD_MINUTES == 60
        assert RECOVERY_HOLD_MINUTES_MIN == 0
        assert RECOVERY_HOLD_MINUTES_MAX == 240
        assert RECOVERY_HOLD_MINUTES_STEP == 5
        assert RECOVERY_HOLD_MINUTES_MIN <= DEFAULT_RECOVERY_HOLD_MINUTES
        assert DEFAULT_RECOVERY_HOLD_MINUTES <= RECOVERY_HOLD_MINUTES_MAX


class TestNormalOperationNeverHolds:
    def test_a_regular_reporter_is_never_held(self) -> None:
        track = InputRecovery()
        for minute in range(0, 600, 5):
            _look(track, "22.1", minute)
            assert track.pending is False
        assert track.outage is False

    def test_the_first_look_at_a_healthy_input_is_not_a_recovery(self) -> None:
        track = InputRecovery()
        assert _look(track, "22.1", 0) is False
        assert track.pending is False
        assert track.last_good == 22.1

    def test_a_healthy_sensor_silent_below_the_threshold_is_not_held(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "22.1", 89, reported=0)
        _look(track, "22.1", 89.5, reported=89.5)
        assert track.pending is False
        assert track.outage is False

    def test_one_minute_under_the_threshold_between_reports_is_not_an_outage(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "22.1", 90, reported=90)
        assert track.pending is False

    def test_the_stored_outage_flag_does_not_flip_on_every_healthy_value(self) -> None:
        track = InputRecovery()
        assert [_look(track, str(20 + n / 10), n * 5) for n in range(5)] == [False] * 5


class TestAnOutageIsSeen:
    @pytest.mark.parametrize("state", ["unavailable", "unknown", "", "n/a", None])
    def test_a_missing_or_unusable_state_is_an_outage(self, state: str | None) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        assert _look(track, state, 10) is True
        assert track.outage is True
        assert track.pending is False

    def test_an_age_past_the_window_is_an_outage(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "22.1", 100, reported=5)
        assert track.outage is True

    def test_a_gap_past_the_window_between_two_reports_is_an_outage(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "22.3", 300)
        assert track.pending is True
        assert track.reason == REASON_FIRST_VALUE

    def test_not_a_finite_number_is_an_outage(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "nan", 5)
        assert track.outage is True


class TestTheFirstValueIsHeld:
    def test_a_value_after_unavailable_is_pending_with_the_first_value_reason(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "19.4", 630)
        assert track.pending is True
        assert track.reason == REASON_FIRST_VALUE
        assert track.recovered_at == _at(630)
        assert track.last_good == 22.1

    def test_the_pre_outage_value_replayed_carries_the_replay_label(self) -> None:
        track = InputRecovery()
        _look(track, "21.87", 0)
        _look(track, "unavailable", 10)
        _look(track, "21.87", 640)
        assert track.pending is True
        assert track.reason == REASON_IDENTICAL

    def test_the_label_is_all_it_changes(self) -> None:
        replay, other = InputRecovery(), InputRecovery()
        for track, value in ((replay, "21.87"), (other, "19.0")):
            _look(track, "21.87", 0)
            _look(track, "unavailable", 10)
            _look(track, value, 640)
        assert (replay.pending, replay.recovered_at, replay.first_report) == (
            other.pending,
            other.recovered_at,
            other.first_report,
        )
        assert replay.reason != other.reason

    def test_a_pre_outage_value_that_was_never_seen_cannot_be_a_replay(self) -> None:
        track = InputRecovery()
        _look(track, "unavailable", 0)
        _look(track, "21.87", 30)
        assert track.pending is True
        assert track.reason == REASON_FIRST_VALUE

    def test_looking_again_at_the_same_state_changes_nothing(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "22.1", 40)
        before = (track.pending, track.recovered_at, track.reason, track.first_report)
        for _ in range(3):
            _look(track, "22.1", 40, reported=40)
        assert (track.pending, track.recovered_at, track.reason, track.first_report) == before

    def test_the_unconfirmed_value_never_becomes_the_pre_outage_value(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "19.0", 40)
        assert track.last_good == 22.1


class TestConfirmation:
    def test_a_second_report_with_an_equal_value_confirms(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "22.1", 40)
        assert track.pending is True
        _look(track, "22.1", 45, reported=45)
        assert track.pending is False
        assert track.outage is False
        assert track.last_good == 22.1

    def test_a_second_report_with_a_different_value_confirms(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "22.1", 40)
        _look(track, "19.2", 50, reported=50)
        assert track.pending is False
        assert track.last_good == 19.2

    def test_the_same_report_seen_again_is_not_a_second_report(self) -> None:
        track = InputRecovery()
        _look(track, "unavailable", 0)
        _look(track, "22.1", 40)
        _look(track, "22.1", 55, reported=40)
        assert track.pending is True

    def test_the_maximum_hold_ends_it_with_the_value_used_as_it_is(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        _look(track, "unavailable", 10)
        _look(track, "22.1", 40)
        _look(track, "22.1", 99, reported=40)
        assert track.pending is True
        _look(track, "22.1", 100, reported=40)
        assert track.pending is False
        assert track.outage is False
        assert track.last_good == 22.1

    def test_the_held_time_counts_from_the_first_value(self) -> None:
        track = InputRecovery()
        _look(track, "unavailable", 0)
        _look(track, "22.1", 40)
        assert track.held_minutes(_at(52)) == pytest.approx(12.0)
        assert track.held_minutes(_at(40)) == pytest.approx(0.0)

    def test_nothing_is_held_when_nothing_is_pending(self) -> None:
        assert InputRecovery().held_minutes(_at(5)) is None

    def test_a_hold_of_zero_is_off(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0, hold=0)
        _look(track, "unavailable", 10, hold=0)
        flipped = _look(track, "22.1", 40, hold=0)
        assert track.pending is False
        assert track.outage is False
        assert flipped is True

    def test_after_the_hold_a_new_outage_holds_again(self) -> None:
        track = InputRecovery()
        for start in (0, 300):
            _look(track, "unavailable", start)
            _look(track, "22.1", start + 10)
            assert track.pending is True
            _look(track, "22.1", start + 20, reported=start + 20)
            assert track.pending is False


class TestAFlappingSensorCannotHoldForever:
    def test_a_sensor_that_drops_out_again_does_not_get_a_new_budget(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        pending_at: list[bool] = []
        for cycle in range(4):
            minute = 10 + cycle * 20
            _look(track, "unavailable", minute)
            _look(track, "22.1", minute + 10)
            pending_at.append(track.pending)
        # Held at minutes 20, 40 and 60; the budget of 60 minutes from the first
        # value is spent at minute 80, so that value is used although the sensor
        # never gave a second report.
        assert pending_at == [True, True, True, False]

    def test_no_stretch_of_holds_outlasts_the_maximum_hold(self) -> None:
        track = InputRecovery()
        _look(track, "unavailable", 0)
        longest = 0
        started: float | None = None
        for minute in range(10, 1000, 10):
            if minute % 20 == 0:
                _look(track, "unavailable", minute)
                continue
            _look(track, "22.1", minute)
            if track.pending:
                started = minute if started is None else started
                longest = max(longest, minute - started)
            else:
                started = None
        assert longest <= HOLD


class TestARestart:
    def test_an_entity_that_has_not_loaded_yet_is_not_an_outage(self) -> None:
        track = InputRecovery()
        assert _look(track, "unavailable", 0, loading=True) is False
        assert track.outage is False
        _look(track, "22.1", 1, loading=True)
        assert track.pending is False

    def test_an_outage_seen_before_the_restart_still_counts_after_it(self) -> None:
        before = InputRecovery()
        _look(before, "21.87", 0)
        _look(before, "unavailable", 10)
        assert before.outage is True

        after = InputRecovery.from_store(before.to_store())
        _look(after, "unavailable", 100, loading=True)
        _look(after, "21.87", 101)
        assert after.pending is True
        assert after.reason == REASON_IDENTICAL

    def test_a_healthy_input_stores_no_outage(self) -> None:
        track = InputRecovery()
        _look(track, "22.1", 0)
        assert track.to_store() == {"last_good": 22.1, "outage": False}

    @pytest.mark.parametrize(
        "stored",
        [None, "x", 3, [], {}, {"outage": "yes"}, {"last_good": "hot", "outage": 1}],
    )
    def test_anything_unreadable_is_a_healthy_input(self, stored: object) -> None:
        track = InputRecovery.from_store(stored)
        assert track.outage is False
        assert track.pending is False

    def test_a_boolean_is_not_a_stored_value(self) -> None:
        assert InputRecovery.from_store({"last_good": True}).last_good is None
