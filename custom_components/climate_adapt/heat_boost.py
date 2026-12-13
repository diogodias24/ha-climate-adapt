# SPDX-License-Identifier: Apache-2.0
"""Heat boost: raise the setpoint SENT to a heating unit that the room does not follow.

Pure logic, no Home Assistant imports, in the style of ``direction_lock``. A split
unit that reads warmer at its own sensor than the room sensor does modulates down
while the room is still short of the target. The ladder's decision is right and
stays as it is; what changes is the number put in the one-way IR command. The
coordinator keeps one ``BoostState`` per room, asks ``step_boost`` once per
decision tick, and sends ``heat setpoint + level``.

Only the room sensor is read (no outside air, no humidity): in the plain heat
branch, after ``BOOST_WAIT_MINUTES`` of heating with the room more than
``BOOST_GAP_C`` under the heat setpoint and risen less than ``BOOST_MIN_RISE_C``
over the window, the level goes up one step, and the timer restarts. It stops at the
user's limit and at the unit's own ``max_temp``. From ``BOOST_BACKOFF_C`` under the
heat setpoint the level steps back down, one step per tick, never below zero.

The rise is the latest fresh reading minus the earliest fresh reading since the run
started or the last step, whichever is later, and the window must be at least
``BOOST_WAIT_MINUTES`` long. The state is not persisted: a restart is a new run.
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

MOVED_UP = "up"
MOVED_DOWN = "down"
MOVED_CAPPED = "capped"
MOVED_RESET = "reset"


@dataclass(frozen=True)
class BoostState:
    """One room's boost: the level now and what the next step is measured from.

    ``key`` names the run: a change of it (the integration's mode, the selector)
    ends the run. ``anchor`` is the earliest fresh reading since ``last_step`` (or
    ``run_start``): the rise is measured against it.
    """

    level: float = 0.0
    run_start: datetime | None = None
    last_step: datetime | None = None
    anchor: tuple[datetime, float] | None = None
    key: str | None = None


@dataclass(frozen=True)
class BoostStep:
    """What one tick did: the next state, and a word for a change of level."""

    state: BoostState
    moved: str | None = None

    @property
    def level(self) -> float:
        """The boost to send this tick."""
        return self.state.level


def level_cap(
    limit: float, heat_setpoint: float, max_temp: float | None, step: float
) -> float:
    """Return the highest level allowed now, on the unit's step grid.

    The user's limit, and the unit's ``max_temp`` when it reports one: the stored
    level is what is really sent, so a boost the unit would clamp is never counted.
    """
    cap = float(limit)
    if max_temp is not None:
        cap = min(cap, max_temp - heat_setpoint)
    cap = max(0.0, cap)
    grid = step if step > 0 else BOOST_STEP_C
    return round(math.floor(cap / grid + _EPS) * grid, 6)


def step_boost(
    state: BoostState,
    *,
    now: datetime,
    heating: bool,
    may_step: bool,
    fresh: bool,
    room: float,
    heat_setpoint: float,
    limit: float,
    max_temp: float | None,
    step: float,
    key: str | None = None,
) -> BoostStep:
    """Return the state after one decision tick.

    ``heating``: this tick sends the plain heat branch (not a held direction, not a
    coast window) from a room that is under the integration's control. Anything
    else ends the run. ``may_step`` is False for a forced or arrival tick: it
    re-sends the level and may bring it under a lowered limit, but does not move
    it. ``fresh``: the room reading passed the freshness and hold guards; a
    reading that did not pass counts for nothing. ``limit`` is 0 with the switch
    off. ``step`` is the unit's temperature step: a level never has a part the unit
    cannot express.
    """
    if not heating:
        return BoostStep(BoostState(), MOVED_RESET if state.level > 0 else None)
    if state.run_start is None or state.key != key:
        moved = MOVED_RESET if state.level > 0 else None
        state = BoostState(run_start=now, key=key)
    else:
        moved = None

    anchor = state.anchor
    if anchor is None and fresh:
        anchor = (now, room)
    state = replace(state, anchor=anchor)

    level, moved_to = _next_level(
        state,
        now=now,
        may_step=may_step and fresh,
        room=room,
        heat_setpoint=heat_setpoint,
        cap=level_cap(limit, heat_setpoint, max_temp, step),
        unit=max(BOOST_STEP_C, step),
    )
    if moved_to is None:
        return BoostStep(state, moved)
    return BoostStep(_moved(state, level, now, room, fresh), moved_to)


def _next_level(
    state: BoostState,
    *,
    now: datetime,
    may_step: bool,
    room: float,
    heat_setpoint: float,
    cap: float,
    unit: float,
) -> tuple[float, str | None]:
    """Return the level after this tick and how it moved (None: it did not)."""
    level, anchor = state.level, state.anchor
    if level > cap + _EPS:
        return cap, MOVED_CAPPED
    if not may_step:
        return level, None
    if room >= heat_setpoint - BOOST_BACKOFF_C - _EPS:
        lower = round(max(0.0, level - unit), 6)
        return (lower, MOVED_DOWN) if level > _EPS else (level, None)
    if anchor is None or level >= cap - _EPS:
        return level, None
    waited = (now - anchor[0]).total_seconds() / 60.0
    short = heat_setpoint - room > BOOST_GAP_C + _EPS
    flat = room - anchor[1] < BOOST_MIN_RISE_C - _EPS
    if waited >= BOOST_WAIT_MINUTES - _EPS and short and flat:
        return round(min(level + unit, cap), 6), MOVED_UP
    return level, None


def _moved(
    state: BoostState, level: float, now: datetime, room: float, fresh: bool
) -> BoostState:
    """The state after the level changed at ``now``: the timer and the anchor restart."""
    return replace(
        state,
        level=level,
        last_step=now,
        anchor=(now, room) if fresh else None,
    )


def boosted_reason(
    reason: str,
    *,
    heat_setpoint: float,
    unit_setpoint: float,
    level: float,
    room: float,
    minutes: float,
) -> str:
    """Say in the ladder's own sentence that the unit is set above the heat setpoint."""
    detail = (
        f"unit set {unit_setpoint:.1f} C (+{level:.1f} boost: room {room:.1f} C "
        f"after {minutes:.0f} min)"
    )
    target = f"{heat_setpoint:.1f} C"
    plain = f"heating to {target}."
    if plain in reason:
        return reason.replace(plain, f"heating to {target}, {detail}.", 1)
    latched = f"to {target} (latched)."
    if latched in reason:
        return reason.replace(latched, f"to {target} (latched), {detail}.", 1)
    return f"{reason} Heating with {detail}."
