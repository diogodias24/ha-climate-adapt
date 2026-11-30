# SPDX-License-Identifier: Apache-2.0
"""Heat load on a room: sun on its window.

Pure logic, no Home Assistant imports. A room under sun load skips the fan stage
and cools at the cooling trigger. The signal is one optional input of the room,
the Sun on window entity (a ``binary_sensor`` or ``input_boolean``): whatever sets
it decides outside the integration. Only ``on`` is sun load; ``off``, missing,
``unavailable`` or ``unknown`` means no sun load, so the signal can only bring
cooling forward, never hold it back.

A room without a Sun on window entity never has sun load.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

STATE_ON = "on"
UNREADABLE = ("unavailable", "unknown", "", "none")


class _StateLike(Protocol):
    state: str


@dataclass(frozen=True)
class HeatLoad:
    active: bool
    inputs: dict[str, Any] | None
    note: str | None


NO_HEAT_LOAD = HeatLoad(active=False, inputs=None, note=None)


def _text(state: _StateLike | None) -> str | None:
    if state is None:
        return None
    value = str(state.state).strip().lower()
    return None if value in UNREADABLE else value


def read_heat_load(entity_id: str | None, state: _StateLike | None) -> HeatLoad:
    """Return the room's heat load from the state of its Sun on window entity."""
    entity_id = (entity_id or "").strip()
    if not entity_id:
        return NO_HEAT_LOAD
    value = _text(state)
    active = value == STATE_ON
    published = {"sun_on_window": entity_id, "state": value}
    note = f"sun on the window ({entity_id})" if active else None
    return HeatLoad(active=active, inputs=published, note=note)
