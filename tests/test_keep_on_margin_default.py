# SPDX-License-Identifier: Apache-2.0
"""At its default the Keep On heat margin changes no decision.

``tests/fixtures/keep_on_margin_default_golden.json`` holds a hash of every decision over a
grid of room temperature, comfort temperature, outside temperature, humidity, coast
window, occupancy, Keep Climate On, shadow or live room and ladder state (the unit
heating, cooling, in dry or fan after either, or off after either), taken with the ladder
as it was before the margin existed. The ladder of today with the margin left out, and
with the margin passed as 0.0, must give the same hashes.

To rebuild the file (only for a change that is meant to move a default decision), run
``_golden()`` against the old ladder and write the result.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest

from custom_components.climate_adapt.comfort import HUMIDITY_HUMID, HUMIDITY_NORMAL, comfort_band
from custom_components.climate_adapt.decision import (
    ACTION_COOL,
    ACTION_DRY,
    ACTION_FAN,
    ACTION_HEAT,
    Decision,
    DecisionInputs,
    DecisionState,
    decide,
    opposes_room,
)
from custom_components.climate_adapt.night_coast import CoastInputs

GOLDEN = Path(__file__).parent / "fixtures" / "keep_on_margin_default_golden.json"
NOW = datetime(2031, 12, 3, 22, 0, tzinfo=UTC)

ROOMS = [round(16.0 + 0.1 * i, 2) for i in range(121)]
COMFORT = (21.0, 22.2)
OUTSIDE = (None, 10.0, 20.0)
HUMIDITY = (HUMIDITY_NORMAL, HUMIDITY_HUMID)
IDLE = (False, True)
KEEP_ON = (False, True)
COMMANDS_UNIT = (False, True)

COASTS: dict[str, CoastInputs | None] = {
    "no_coast": None,
    "night_cold": CoastInputs(
        night=True, forecast_min=5.0, forecast_hours=8, ceiling=25.0, margin=0.0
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

LONG_AGO = NOW - timedelta(hours=10)
STATES: dict[str, DecisionState] = {
    "off": DecisionState(),
    "off_after_heat": DecisionState(last_run=ACTION_HEAT, last_direction_change=LONG_AGO),
    "off_after_cool": DecisionState(
        last_run=ACTION_COOL, last_direction_change=NOW - timedelta(minutes=30)
    ),
    "heat": DecisionState(
        running=ACTION_HEAT, last_run=ACTION_HEAT, last_direction_change=LONG_AGO
    ),
    "cool": DecisionState(
        running=ACTION_COOL, last_run=ACTION_COOL, last_direction_change=LONG_AGO
    ),
    "dry_after_heat": DecisionState(
        running=ACTION_DRY, last_run=ACTION_HEAT, last_direction_change=LONG_AGO
    ),
    "dry_after_cool": DecisionState(
        running=ACTION_DRY, last_run=ACTION_COOL, last_direction_change=LONG_AGO
    ),
    "fan_after_heat": DecisionState(
        running=ACTION_FAN,
        fan_since=NOW - timedelta(minutes=10),
        fan_start_temp=24.0,
        last_run=ACTION_HEAT,
        last_direction_change=LONG_AGO,
    ),
    "fan_after_cool": DecisionState(
        running=ACTION_FAN,
        fan_since=NOW - timedelta(minutes=10),
        fan_start_temp=24.0,
        last_run=ACTION_COOL,
        last_direction_change=LONG_AGO,
    ),
}


def _fingerprint(decision: Decision) -> str:
    return repr(
        (
            decision.action,
            decision.setpoint,
            decision.fan_mode,
            decision.reason,
            decision.advice,
            decision.refusal,
            decision.send,
            decision.row,
            decision.dwell_remaining_min,
            decision.state,
            decision.coast,
        )
    )


def _group(coast_key: str, state_key: str, *, explicit: bool = False) -> tuple[str, int]:
    coast, state = COASTS[coast_key], STATES[state_key]
    extra = {"keep_on_heat_margin": 0.0} if explicit else {}
    digest = hashlib.sha256()
    count = 0
    for room, tc, outside, humidity, idle, keep_on, live in product(
        ROOMS, COMFORT, OUTSIDE, HUMIDITY, IDLE, KEEP_ON, COMMANDS_UNIT
    ):
        inputs = DecisionInputs(
            now=NOW,
            room_temp=room,
            band=comfort_band(tc, idle),
            humidity=humidity,
            outside_temp=outside,
            unit_running=state.running is not None,
            keep_on=keep_on,
            commands_unit=live,
            coast=coast,
            **extra,
        )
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


EXPECTED = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {"decisions": 0, "groups": {}}


@pytest.mark.parametrize("group", sorted(EXPECTED["groups"]))
def test_every_default_decision_is_what_it_was(group: str) -> None:
    coast_key, state_key = group.split("/")
    digest, _ = _group(coast_key, state_key)
    assert digest == EXPECTED["groups"][group], f"default decisions changed in {group}"


@pytest.mark.parametrize("group", sorted(EXPECTED["groups"]))
def test_a_margin_of_exactly_zero_is_the_same_as_none(group: str) -> None:
    coast_key, state_key = group.split("/")
    digest, _ = _group(coast_key, state_key, explicit=True)
    assert digest == EXPECTED["groups"][group], f"a 0.0 margin changed decisions in {group}"


def test_the_grid_is_the_one_the_hashes_were_taken_on() -> None:
    assert sorted(EXPECTED["groups"]) == sorted(f"{c}/{s}" for c, s in product(COASTS, STATES))
    count = len(COASTS) * len(STATES)
    count *= len(ROOMS) * len(COMFORT) * len(OUTSIDE) * len(HUMIDITY)
    count *= len(IDLE) * len(KEEP_ON) * len(COMMANDS_UNIT)
    assert count == EXPECTED["decisions"]


@pytest.mark.parametrize("action", [None, ACTION_HEAT, ACTION_COOL, ACTION_DRY, ACTION_FAN])
def test_opposes_room_is_unchanged_at_a_zero_margin(action: str | None) -> None:
    for tc in COMFORT:
        for room in ROOMS:
            old = (action == ACTION_HEAT and room > tc) or (action == ACTION_COOL and room < tc)
            assert opposes_room(action, room, tc) is old
            assert opposes_room(action, room, tc, 0.0) is old
