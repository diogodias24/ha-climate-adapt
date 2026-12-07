# SPDX-License-Identifier: Apache-2.0
"""The first value an input reports after an outage is unconfirmed.

A wireless sensor that drops out and rejoins can republish the last state it
cached before it left, with a fresh `last_reported`. Every age check passes that
value: it is new, and it is not stuck. This module holds the decision back
until the sensor has proved it is measuring again.

One `InputRecovery` follows one input entity. It sees every state the entity
takes, from state events and from the periodic tick, and answers one question:
is the value in front of the loop the first one after an outage and not yet
confirmed? Pure logic, no Home Assistant objects, so the whole state machine is
tested with plain values.

Outage: the entity is unavailable, unknown, missing or not a number, or it was
silent for longer than its stale window (seen as an age past the window, or as a
gap past the window between two reports).

Confirmation, whichever comes first: a later report from the sensor (its
`last_reported` moves past the first value's, the value may be equal), or the
maximum hold running out, after which the value is used as it is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime  # noqa: TC003 - read at runtime by the dataclass fields
from typing import Any

DEFAULT_RECOVERY_HOLD_MINUTES = 60
# 0 switches the hold off: the first value is used at once, as before this
# feature existed. The top is the frozen-input limit; a hold longer than that
# would outlast the other guard on the same sensor.
RECOVERY_HOLD_MINUTES_MIN = 0
RECOVERY_HOLD_MINUTES_MAX = 240
RECOVERY_HOLD_MINUTES_STEP = 5

REASON_FIRST_VALUE = "first value after outage"
REASON_IDENTICAL = "identical to pre-outage value"


def _number(value: Any) -> float | None:
    """Return the state as a finite number, or None for anything else."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _minutes(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 60


@dataclass
class InputRecovery:
    """The recovery state of one input entity."""

    # The last value that was healthy or confirmed: what the sensor held before
    # an outage. Never overwritten by an unconfirmed first value.
    last_good: float | None = None
    # True from the start of an outage until the first value after it is
    # confirmed or its hold ends. Stored, so a restart in the middle of an
    # outage still knows the input was out.
    outage: bool = False
    pending: bool = False
    recovered_at: datetime | None = None
    first_report: datetime | None = None
    reason: str | None = None
    last_seen_report: datetime | None = None
    # When the first unconfirmed value of this run of holds came in. A sensor that
    # drops out again before it is confirmed starts a new hold, but not a new
    # budget: the maximum hold is counted from here, so flapping cannot keep the
    # input held for longer than one maximum hold in total.
    episode_start: datetime | None = None

    def to_store(self) -> dict[str, Any]:
        return {"last_good": self.last_good, "outage": self.outage}

    @classmethod
    def from_store(cls, stored: Any) -> InputRecovery:
        """Rebuild from what `to_store` wrote; anything unreadable is a healthy input."""
        if not isinstance(stored, dict):
            return cls()
        last_good = stored.get("last_good")
        return cls(
            last_good=_number(last_good) if not isinstance(last_good, bool) else None,
            outage=stored.get("outage") is True,
        )

    def held_minutes(self, now: datetime) -> float | None:
        """How long the first value has been waiting for confirmation."""
        if not self.pending or self.recovered_at is None:
            return None
        return max(0.0, _minutes(now, self.recovered_at))

    def observe(
        self,
        value: Any,
        reported: datetime | None,
        now: datetime,
        *,
        window: float,
        max_hold: float,
        loading: bool = False,
    ) -> bool:
        """Take one look at the entity. Return True when the stored outage flag flipped.

        `value` is the state string, or None when the entity does not exist.
        `reported` is the state's `last_reported`. `window` is the input's stale
        window in minutes. `loading` is True in the settle time after a restart,
        when an entity that has not loaded yet looks unavailable; that is not an
        outage, unless one was already recorded before the restart.

        Idempotent: looking twice at the same state changes nothing.
        """
        before = self.outage
        number = _number(value)
        if number is None:
            if not (loading and not self.outage):
                self._enter_outage()
            return before != self.outage

        if reported is not None and _minutes(now, reported) > window:
            self._enter_outage()
            return before != self.outage

        if (
            reported is not None
            and self.last_seen_report is not None
            and _minutes(reported, self.last_seen_report) > window
        ):
            self._enter_outage()
        if reported is not None:
            self.last_seen_report = reported

        if self.outage and not self.pending:
            self._begin_hold(number, reported or now, now, max_hold)
        elif self.pending:
            self._maybe_confirm(number, reported, now, max_hold)
        else:
            self.last_good = number
        return before != self.outage

    def _enter_outage(self) -> None:
        self.outage = True
        self.pending = False
        self.recovered_at = None
        self.first_report = None
        self.reason = None

    def _begin_hold(self, number: float, at: datetime, now: datetime, max_hold: float) -> None:
        if max_hold <= 0:
            self._resolve(number)
            return
        self.pending = True
        if self.episode_start is None:
            self.episode_start = at
        self.recovered_at = at
        self.first_report = at
        self.reason = REASON_IDENTICAL if number == self.last_good else REASON_FIRST_VALUE
        self._maybe_confirm(number, None, now, max_hold)

    def _maybe_confirm(
        self, number: float, reported: datetime | None, now: datetime, max_hold: float
    ) -> None:
        held = (
            max(0.0, _minutes(now, self.episode_start)) if self.episode_start is not None else None
        )
        advanced = (
            reported is not None and self.first_report is not None and reported > self.first_report
        )
        if advanced or max_hold <= 0 or (held is not None and held >= max_hold):
            self._resolve(number)

    def _resolve(self, number: float) -> None:
        self.outage = False
        self.pending = False
        self.recovered_at = None
        self.first_report = None
        self.reason = None
        self.episode_start = None
        self.last_good = number
