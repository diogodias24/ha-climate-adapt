# SPDX-License-Identifier: Apache-2.0
"""At its default the heat start point changes no decision.

``tests/fixtures/heat_start_default_golden.json`` holds a hash of every decision over a
grid of room temperature, comfort temperature, outside temperature, coast window,
occupancy, heat dead-zone, Keep Climate On, unit step and ladder state, taken with the
ladder as it was before the heat start point existed. The ladder of today, with the heat
start point at its default, must give the same hashes.

The only text the default is allowed to add is where heating starts, at the end of a
coasting reason with the unit off. It is cut out before hashing, and checked on its own
in ``test_heat_start_point.py``. The dusk wording of a coasting reason was renamed to
"evening cooling coast"; it is read back as "dusk" so the hashes stay the ones taken before.

To rebuild the file (only for a change that is meant to move a default decision), run
``_golden()`` against the old ladder and write the result.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest

from custom_components.climate_adapt.comfort import HUMIDITY_NORMAL, comfort_band
from custom_components.climate_adapt.decision import (
    ACTION_COOL,
    ACTION_FAN,
    ACTION_HEAT,
    Decision,
    DecisionInputs,
    DecisionState,
    decide,
    heat_band,
)
from custom_components.climate_adapt.night_coast import CoastInputs

GOLDEN = Path(__file__).parent / "fixtures" / "heat_start_default_golden.json"
NOW = datetime(2031, 12, 3, 22, 0, tzinfo=UTC)
NOTE = re.compile(r"; heating starts under -?\d+\.\d C")

ROOMS = [round(16.0 + 0.1 * i, 2) for i in range(81)]
COMFORT = (21.0, 21.3)
OUTSIDE = (None, 10.0, 18.0)
IDLE = (False, True)
DEAD_ZONE = (0.0, 0.4)
KEEP_ON = (False, True)
STEP = (0.5, 1.0)

COASTS: dict[str, CoastInputs | None] = {
    "no_coast": None,
    "night_cold": CoastInputs(
        night=True, forecast_min=5.0, forecast_hours=8, ceiling=25.0, margin=0.0
    ),
    "night_warm": CoastInputs(
        night=True, forecast_min=24.0, forecast_hours=8, ceiling=25.0, margin=0.0
    ),
    "dusk_cold": CoastInputs(
        night=False,
        dusk=True,
        dusk_note="sun 5.0 deg",
        forecast_min=5.0,
        forecast_hours=8,
        ceiling=25.0,
        margin=0.5,
    ),
}

STATES: dict[str, DecisionState] = {
    "off": DecisionState(),
    "off_after_cool": DecisionState(
        last_run=ACTION_COOL, last_direction_change=NOW - timedelta(minutes=30)
    ),
    "heat": DecisionState(
        running=ACTION_HEAT,
        last_run=ACTION_HEAT,
        last_direction_change=NOW - timedelta(hours=10),
    ),
    "cool": DecisionState(
        running=ACTION_COOL,
        last_run=ACTION_COOL,
        last_direction_change=NOW - timedelta(hours=10),
    ),
    "fan": DecisionState(
        running=ACTION_FAN,
        fan_since=NOW - timedelta(minutes=10),
        fan_start_temp=24.0,
        last_run=ACTION_HEAT,
        last_direction_change=NOW - timedelta(hours=10),
    ),
}


def _fingerprint(decision: Decision) -> str:
    return repr(
        (
            decision.action,
            decision.setpoint,
            decision.fan_mode,
            NOTE.sub("", decision.reason).replace("evening cooling coast", "dusk"),
            decision.advice,
            decision.refusal,
            decision.send,
            decision.row,
            decision.dwell_remaining_min,
            decision.state,
            decision.coast,
        )
    )


def _band_fields(band: object) -> tuple:
    return tuple(
        getattr(band, name)
        for name in ("tc", "low", "high", "heat_start", "cool_start", "heat_dead_zone")
    )


def _group(coast_key: str, state_key: str) -> tuple[str, int]:
    coast, state = COASTS[coast_key], STATES[state_key]
    digest = hashlib.sha256()
    count = 0
    for room, tc, outside, idle, zone, keep_on, step in product(
        ROOMS, COMFORT, OUTSIDE, IDLE, DEAD_ZONE, KEEP_ON, STEP
    ):
        band = comfort_band(tc, idle, zone)
        inputs = DecisionInputs(
            now=NOW,
            room_temp=room,
            band=band,
            humidity=HUMIDITY_NORMAL,
            outside_temp=outside,
            unit_running=state.running is not None,
            keep_on=keep_on,
            step=step,
            coast=coast,
        )
        digest.update(repr(_band_fields(band)).encode())
        digest.update(repr(_band_fields(heat_band(band, coast))).encode())
        digest.update(_fingerprint(decide(inputs, state)).encode())
        count += 1
    return digest.hexdigest(), count


def _golden() -> dict:
    groups = {}
    total = 0
    for coast_key, state_key in product(COASTS, STATES):
        groups[f"{coast_key}/{state_key}"], count = _group(coast_key, state_key)
        total += count
    return {"decisions": total, "groups": groups}


EXPECTED = json.loads(GOLDEN.read_text())


@pytest.mark.parametrize("group", sorted(EXPECTED["groups"]))
def test_every_default_decision_is_what_it_was(group: str) -> None:
    coast_key, state_key = group.split("/")
    digest, _ = _group(coast_key, state_key)
    assert digest == EXPECTED["groups"][group], f"default decisions changed in {group}"


def test_the_grid_is_the_one_the_hashes_were_taken_on() -> None:
    assert sorted(EXPECTED["groups"]) == sorted(
        f"{c}/{s}" for c, s in product(COASTS, STATES)
    )
    count = len(COASTS) * len(STATES)
    count *= len(ROOMS) * len(COMFORT) * len(OUTSIDE) * len(IDLE)
    count *= len(DEAD_ZONE) * len(KEEP_ON) * len(STEP)
    assert count == EXPECTED["decisions"]
