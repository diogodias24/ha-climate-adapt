# SPDX-License-Identifier: Apache-2.0
"""Setpoint boost: move the setpoint SENT to a unit that the room does not follow.

Pure logic, no Home Assistant imports, in the style of ``direction_lock``. A split
unit that reads closer to its own target at its own sensor than the room sensor does
modulates down while the room is still short of the target. The ladder's decision is
right and stays as it is; what changes is the number put in the one-way IR command.
The coordinator keeps one ``BoostState`` per room, asks ``step_boost`` once per
decision tick, and sends ``setpoint + level``. The level is signed: positive on a
heat run (the unit is asked for more heat), negative on a cool run (more cooling).

Only the room sensor is read (no outside air, no humidity): in the plain heat or
cool branch, after ``BOOST_WAIT_MINUTES`` of the run with the room more than
``BOOST_GAP_C`` short of the setpoint and moved less than ``BOOST_MIN_RISE_C``
towards it over the window, the level goes one step further from zero, and the timer
restarts. It stops at the user's limit and at the unit's own ``max_temp`` (heat) or
``min_temp`` (cool). Within ``BOOST_BACKOFF_C`` of the setpoint the level steps back
towards zero, one step per tick, never past it.

The movement is the latest fresh reading minus the reference reading: the newest one
that is at least ``BOOST_WAIT_MINUTES`` old, among the readings since the run started
or the last step, whichever is later. The window slides, so a room that rose early and
then stalled is measured on the stall, not on the early rise. Until a reading is that
old there is no reference and no step. The state is not persisted: a restart is a new
run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .decision import (
    BOOST_BACKOFF_C,
    BOOST_GAP_C,
    BOOST_MIN_RISE_C,
    BOOST_STEP_C,
    BOOST_WAIT_MINUTES,
)

if TYPE_CHECKING:
    from datetime import datetime

_EPS = 1e-9

HEAT = 1
COOL = -1
NONE = 0

MOVED_UP = "up"
MOVED_DOWN = "down"
MOVED_CAPPED = "capped"
MOVED_RESET = "reset"


@dataclass(frozen=True)
class BoostState:
    """One room's boost: the level now and what the next step is measured from.

    ``level`` is signed: it is added to the setpoint to get the number sent.
    ``key`` names the run: a change of it (the integration's mode, the selector)
    ends the run, and so does a change of ``direction``. ``readings`` are the fresh
    readings since ``last_step`` (or ``run_start``), oldest first, cut to the newest
    one that is a full window old and what came after it; that first one is the
    ``anchor`` the movement is measured against.
    """

    level: float = 0.0
    run_start: datetime | None = None
    last_step: datetime | None = None
    readings: tuple[tuple[datetime, float], ...] = ()
    key: str | None = None
    direction: int = NONE

    @property
    def anchor(self) -> tuple[datetime, float] | None:
        """The reading the room's movement is measured from, None before the first."""
        return self.readings[0] if self.readings else None


@dataclass(frozen=True)
class BoostStep:
    """What one tick did: the next state, and a word for a change of level."""

    state: BoostState
    moved: str | None = None

    @property
    def level(self) -> float:
        """The boost to send this tick (signed)."""
        return self.state.level


def level_cap(
    limit: float,
    setpoint: float,
    bound: float | None,
    step: float,
    direction: int = HEAT,
) -> float:
    """Return the largest boost allowed now, as a size, on the unit's step grid.

    The user's limit, and the unit's own ``max_temp`` (heat) or ``min_temp`` (cool)
    when it reports one: the stored level is what is really sent, so a boost the
    unit would clamp is never counted.
    """
    cap = float(limit)
    if bound is not None:
        cap = min(cap, (bound - setpoint) * direction)
    cap = max(0.0, cap)
    grid = step if step > 0 else BOOST_STEP_C
    return round(math.floor(cap / grid + _EPS) * grid, 6)


def step_boost(
    state: BoostState,
    *,
    now: datetime,
    direction: int,
    may_step: bool,
    fresh: bool,
    room: float,
    setpoint: float,
    limit: float,
    bound: float | None,
    step: float,
    key: str | None = None,
) -> BoostStep:
    """Return the state after one decision tick.

    ``direction``: HEAT or COOL when this tick sends the plain heat or cool branch
    (not a held direction, not fan or dry) from a room that is under the
    integration's control; NONE otherwise, which ends the run. ``may_step`` is False
    for a forced or arrival tick: it re-sends the level and may bring it under a
    lowered limit, but does not move it. ``fresh``: the room reading passed the
    freshness and hold guards; a reading that did not pass counts for nothing.
    ``limit`` is 0 with the switch off. ``bound`` is the unit's ``max_temp`` (heat)
    or ``min_temp`` (cool), or None. ``step`` is the unit's temperature step: a level
    never has a part the unit cannot express.
    """
    if direction == NONE:
        return BoostStep(BoostState(), MOVED_RESET if state.level != 0 else None)
    if state.run_start is None or state.key != key or state.direction != direction:
        moved = MOVED_RESET if state.level != 0 else None
        state = BoostState(run_start=now, key=key, direction=direction)
    else:
        moved = None

    if fresh:
        state = replace(state, readings=_window((*state.readings, (now, room)), now))

    size, moved_to = _next_size(
        state,
        now=now,
        may_step=may_step and fresh,
        room=room,
        setpoint=setpoint,
        cap=level_cap(limit, setpoint, bound, step, direction),
        unit=max(BOOST_STEP_C, step),
    )
    if moved_to is None:
        return BoostStep(state, moved)
    return BoostStep(_moved(state, size * direction, now, room, fresh), moved_to)


def _window(
    readings: tuple[tuple[datetime, float], ...], now: datetime
) -> tuple[tuple[datetime, float], ...]:
    """Cut the readings to the newest one that is a full wait old, and what is after it."""
    for index in range(len(readings) - 1, -1, -1):
        age = (now - readings[index][0]).total_seconds() / 60.0
        if age >= BOOST_WAIT_MINUTES - _EPS:
            return readings[index:]
    return readings


def _next_size(
    state: BoostState,
    *,
    now: datetime,
    may_step: bool,
    room: float,
    setpoint: float,
    cap: float,
    unit: float,
) -> tuple[float, str | None]:
    """Return the boost size (>= 0) after this tick and how it moved (None: it did not).

    Everything is measured towards the target: ``short`` is how far the room still
    is from the setpoint on the side it must move to, ``progress`` how far it has
    moved towards it since the anchor.
    """
    direction = state.direction
    size = abs(state.level)
    anchor = state.anchor
    if size > cap + _EPS:
        return cap, MOVED_CAPPED
    if not may_step:
        return size, None
    short = (setpoint - room) * direction
    if short <= BOOST_BACKOFF_C + _EPS:
        lower = round(max(0.0, size - unit), 6)
        return (lower, MOVED_DOWN) if size > _EPS else (size, None)
    if anchor is None or size >= cap - _EPS:
        return size, None
    waited = (now - anchor[0]).total_seconds() / 60.0
    progress = (room - anchor[1]) * direction
    if (
        waited >= BOOST_WAIT_MINUTES - _EPS
        and short > BOOST_GAP_C + _EPS
        and progress < BOOST_MIN_RISE_C - _EPS
    ):
        return round(min(size + unit, cap), 6), MOVED_UP
    return size, None


def _moved(
    state: BoostState, level: float, now: datetime, room: float, fresh: bool
) -> BoostState:
    """The state after the level changed at ``now``: the timer and the anchor restart."""
    return replace(
        state,
        level=level,
        last_step=now,
        readings=((now, room),) if fresh else (),
    )


def boosted_reason(
    reason: str,
    *,
    setpoint: float,
    unit_setpoint: float,
    level: float,
    room: float,
    minutes: float,
) -> str:
    """Say in the ladder's own sentence that the unit is set off the setpoint.

    ``level`` is signed: "+1.0 boost" on a heat run, "-1.0 boost" on a cool run.
    """
    detail = (
        f"unit set {unit_setpoint:.1f} C ({level:+.1f} boost: room {room:.1f} C "
        f"after {minutes:.0f} min)"
    )
    target = f"{setpoint:.1f} C"
    for ending in (f"to {target}.", f"to {target} (latched)."):
        if ending in reason:
            return reason.replace(ending, ending[:-1] + f", {detail}.", 1)
    verb = "Heating" if level > 0 else "Cooling"
    return f"{reason} {verb} with {detail}."
