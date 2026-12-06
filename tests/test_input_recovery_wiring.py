# SPDX-License-Identifier: Apache-2.0
"""The recovery hold through the coordinator, with real state events and a frozen clock.

A sensor that rejoins after an outage and republishes its cached last value passes
every age check. These tests walk that story end to end: the outage is seen from
state events alone, the first value is held, the loop sends nothing meanwhile, and a
second report or the maximum hold lets it go on. The room is hot (26.0 C against a
comfort ceiling of 24.5 C), so "no command" can only come from the hold.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.climate_adapt.binary_sensor import (
    ClimateAdaptInputStaleBinarySensor,
)
from custom_components.climate_adapt.const import (
    DOMAIN,
    HVAC_MODE_HEAT_COOL,
    INPUT_BLOCK_RECOVERING,
    ISSUE_STALE_INPUT,
    ISSUE_STALE_OUTSIDE,
)
from custom_components.climate_adapt.coordinator import ClimateAdaptCoordinator
from custom_components.climate_adapt.input_recovery import (
    DEFAULT_RECOVERY_HOLD_MINUTES,
    REASON_FIRST_VALUE,
    REASON_IDENTICAL,
)
from custom_components.climate_adapt.number import ClimateAdaptInputRecoveryHold

from .comfort_helpers import FULL_UNIT, prepare_live, register_climate

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

CLIMATE = "climate.office_ac"
TEMP = "sensor.office_temperature"
HUMIDITY = "sensor.office_humidity"
OUTSIDE_TEMP = "sensor.outside_temperature"
OUTSIDE_HUMIDITY = "sensor.outside_humidity"
SUN = "sun.sun"
HOT = "26.0"
MINUTE = timedelta(minutes=1)
OUTAGE = timedelta(hours=10, minutes=30)


class Rig:
    """One coordinator watching real states, with the climate service recorded."""

    def __init__(
        self, hass: HomeAssistant, coordinator: ClimateAdaptCoordinator, freezer: Any, entry: Any
    ) -> None:
        self.hass = hass
        self.c = coordinator
        self.freezer = freezer
        self.entry = entry
        self.calls: list[ServiceCall] = []
        register_climate(hass, self.calls)

    def put(self, entity_id: str, value: str) -> None:
        self.hass.states.async_set(entity_id, value)

    async def settle(self) -> None:
        await self.hass.async_block_till_done()

    async def set(self, entity_id: str, value: str) -> None:
        self.put(entity_id, value)
        await self.settle()

    async def wait(self, delta: timedelta) -> None:
        self.freezer.tick(delta)
        await self.settle()

    async def tick(self) -> None:
        """One periodic tick, with the interval gate open."""
        self.c.last_adaptation = None
        await self.c._async_update_data()
        await self.settle()

    @property
    def room(self) -> Any:
        return self.c._recovery[TEMP]

    def sent(self) -> list[str]:
        return [c.data.get("hvac_mode") or c.service for c in self.calls]


@pytest.fixture
def rig(hass: HomeAssistant, mock_config_entry_with_outside, freezer) -> Any:
    mock_config_entry_with_outside.add_to_hass(hass)
    coordinator = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
    prepare_live(
        coordinator,
        target=23.0,
        room=26.0,
        humidity=50.0,
        hvac_mode=HVAC_MODE_HEAT_COOL,
        keep_on=True,
    )
    coordinator.async_sensor_changed = AsyncMock()  # type: ignore[method-assign]
    hass.states.async_set(CLIMATE, "off", FULL_UNIT)
    hass.states.async_set(SUN, "below_horizon")
    rig = Rig(hass, coordinator, freezer, mock_config_entry_with_outside)
    for entity_id, value in (
        (TEMP, HOT),
        (HUMIDITY, "50.0"),
        (OUTSIDE_TEMP, "8.0"),
        (OUTSIDE_HUMIDITY, "80.0"),
    ):
        rig.put(entity_id, value)
    unsub = coordinator.async_track_input_recovery()
    yield rig
    unsub()


ALL_INPUTS = {TEMP: HOT, HUMIDITY: "50.0", OUTSIDE_TEMP: "8.0", OUTSIDE_HUMIDITY: "80.0"}


async def _outage_and_replay(rig: Rig, value: str = HOT, entity_id: str = TEMP) -> None:
    """The incident: unavailable, a long silence, then the same value again.

    The other three inputs keep reporting every 30 minutes through the silence, so
    only the named one has an outage.
    """
    await rig.set(entity_id, "unavailable")
    for step in range(int(OUTAGE / (MINUTE * 30))):
        await rig.wait(MINUTE * 30)
        for other, other_value in ALL_INPUTS.items():
            if other == entity_id:
                continue
            # A room that never changes for 4 h is frozen, a rule of its own.
            rig.put(other, "26.1" if other == TEMP and step % 2 else other_value)
        await rig.settle()
    if entity_id != TEMP:
        # The tick only looks at the room now, so the frozen rule needs a changed value.
        rig.put(TEMP, "26.2")
    await rig.set(entity_id, value)


class TestTheOutageIsSeenFromEventsAlone:
    @pytest.mark.asyncio
    async def test_no_tick_runs_inside_the_outage_and_the_first_value_is_still_held(
        self, rig: Rig
    ) -> None:
        await _outage_and_replay(rig)

        assert rig.room.pending is True
        assert rig.room.reason == REASON_IDENTICAL
        assert rig.room.outage is True
        assert rig.calls == []

    @pytest.mark.asyncio
    async def test_an_outage_shorter_than_a_tick_is_seen_too(self, rig: Rig) -> None:
        await rig.set(TEMP, "unavailable")
        await rig.set(TEMP, "25.9")

        assert rig.room.pending is True
        assert rig.room.reason == REASON_FIRST_VALUE

    @pytest.mark.asyncio
    async def test_a_long_silence_without_an_unavailable_state_is_seen_at_the_return(
        self, rig: Rig
    ) -> None:
        await rig.wait(timedelta(hours=3))
        await rig.set(TEMP, HOT)

        assert rig.room.pending is True
        assert rig.room.reason == REASON_IDENTICAL

    @pytest.mark.asyncio
    async def test_the_outage_flag_is_marked_for_the_next_save(self, rig: Rig) -> None:
        rig.c._lock_force_save = False
        await rig.set(TEMP, "unavailable")
        assert rig.c._lock_force_save is True


class TestTheFirstValueHoldsTheRoom:
    @pytest.mark.asyncio
    async def test_the_loop_sends_nothing_and_the_unit_is_left_alone(self, rig: Rig) -> None:
        await rig.tick()
        assert rig.sent() != []
        rig.calls.clear()

        await _outage_and_replay(rig)
        await rig.tick()
        await rig.wait(MINUTE * 20)
        await rig.tick()

        assert rig.calls == []
        assert "turn_off" not in rig.sent()

    @pytest.mark.asyncio
    async def test_the_ledger_and_the_comfort_view_say_why(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.wait(MINUTE * 12)
        await rig.tick()

        last = rig.c.command_history[-1]
        assert last["sent"] is False
        assert last["reason"].startswith(
            "skipped: waiting for confirmed reading after outage (12m)"
        )
        assert last["kind"] == "skip_recovering"
        assert rig.c.comfort["reason"].startswith(
            "Waiting for confirmed reading after outage (12m)"
        )
        assert REASON_IDENTICAL in rig.c.comfort["reason"]

    @pytest.mark.asyncio
    async def test_the_attributes_are_published(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.tick()
        sensor = ClimateAdaptInputStaleBinarySensor(rig.c, rig.entry)
        attributes = sensor.extra_state_attributes

        assert attributes["recovery_pending"] is True
        assert attributes["recovery_reason"] == REASON_IDENTICAL
        assert attributes["recovered_at"] == rig.room.recovered_at.isoformat()
        assert attributes["recovery_hold_minutes"] == DEFAULT_RECOVERY_HOLD_MINUTES

    @pytest.mark.asyncio
    async def test_the_attributes_are_empty_when_nothing_is_held(self, rig: Rig) -> None:
        await rig.tick()
        attributes = ClimateAdaptInputStaleBinarySensor(rig.c, rig.entry).extra_state_attributes

        assert attributes["recovery_pending"] is False
        assert attributes["recovered_at"] is None
        assert attributes["recovery_reason"] is None

    @pytest.mark.asyncio
    async def test_the_problem_sensor_stays_off_and_no_issue_is_raised(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        registry = ir.async_get(rig.hass)
        issue = ISSUE_STALE_INPUT.format(entry_id=rig.c.entry.entry_id)
        sensor = ClimateAdaptInputStaleBinarySensor(rig.c, rig.entry)

        for _ in range(4):
            await rig.tick()
            await rig.wait(MINUTE * (rig.c.adaptation_interval + 1))
            assert sensor.is_on is False
            assert rig.c.input_stale is False
            assert rig.c.input_block_reason is None
            assert rig.c.input_blocked_since is None
            assert registry.async_get_issue(DOMAIN, issue) is None
            if not rig.room.pending:
                break

    @pytest.mark.asyncio
    async def test_a_stale_input_repair_from_the_outage_is_cleared_when_the_sensor_is_back(
        self, rig: Rig
    ) -> None:
        await rig.set(TEMP, "unavailable")
        await rig.tick()
        await rig.wait(MINUTE * (rig.c.adaptation_interval + 5))
        await rig.tick()
        registry = ir.async_get(rig.hass)
        issue = ISSUE_STALE_INPUT.format(entry_id=rig.c.entry.entry_id)
        assert registry.async_get_issue(DOMAIN, issue) is not None

        await rig.set(TEMP, HOT)
        await rig.tick()

        assert rig.room.pending is True
        assert registry.async_get_issue(DOMAIN, issue) is None

    @pytest.mark.asyncio
    async def test_the_block_reason_of_the_evaluation_is_the_recovery(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        status = rig.c.evaluate_input_freshness()

        assert status["blocked"] is True
        assert status["reason"] == INPUT_BLOCK_RECOVERING
        assert status["recovery_pending"] is True
        assert status["recovery_reason"] == REASON_IDENTICAL

    @pytest.mark.asyncio
    async def test_no_offer_or_shadow_view_is_built_on_the_unconfirmed_value(
        self, rig: Rig
    ) -> None:
        rig.c.enabled = False
        await _outage_and_replay(rig)
        await rig.tick()

        assert rig.c.comfort["reason"].startswith("Waiting for confirmed reading")
        assert rig.calls == []


class TestConfirmation:
    @pytest.mark.asyncio
    async def test_a_second_report_with_the_same_value_releases_the_hold(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.tick()
        assert rig.calls == []

        await rig.wait(MINUTE * 5)
        await rig.set(TEMP, HOT)

        assert rig.room.pending is False
        assert rig.room.outage is False
        rig.c.async_sensor_changed.assert_awaited()
        await rig.tick()
        assert rig.sent() != []
        assert rig.c.input_recovery_pending is False

    @pytest.mark.asyncio
    async def test_a_second_report_with_a_new_value_releases_it_on_that_value(
        self, rig: Rig
    ) -> None:
        await _outage_and_replay(rig)
        await rig.wait(MINUTE * 5)
        await rig.set(TEMP, "19.0")
        await rig.tick()

        assert rig.room.pending is False
        assert rig.c.temperature == 19.0

    @pytest.mark.asyncio
    async def test_the_maximum_hold_releases_a_value_that_never_repeats(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.wait(MINUTE * 59)
        await rig.tick()
        assert rig.calls == []

        await rig.wait(MINUTE * 1)
        await rig.tick()

        assert rig.room.pending is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_the_hold_follows_the_setting(self, rig: Rig) -> None:
        await rig.c.async_set_recovery_hold(20)
        await _outage_and_replay(rig)
        await rig.wait(MINUTE * 19)
        assert rig.c.evaluate_input_freshness()["blocked"] is True
        await rig.wait(MINUTE * 1)
        assert rig.c.evaluate_input_freshness()["blocked"] is False

    @pytest.mark.asyncio
    async def test_a_hold_of_zero_uses_the_first_value_at_once(self, rig: Rig) -> None:
        await rig.c.async_set_recovery_hold(0)
        await _outage_and_replay(rig)
        await rig.tick()

        assert rig.room.pending is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_a_flapping_sensor_is_not_held_for_ever(self, rig: Rig) -> None:
        stretch = 0
        longest = 0
        for _ in range(12):
            await rig.set(TEMP, "unavailable")
            await rig.wait(MINUTE * 5)
            await rig.set(TEMP, HOT)
            if rig.room.pending:
                stretch += 10
                longest = max(longest, stretch)
            else:
                stretch = 0
            await rig.wait(MINUTE * 5)
        assert longest <= DEFAULT_RECOVERY_HOLD_MINUTES + 10


class TestTheOtherGuardsStillRule:
    @pytest.mark.asyncio
    async def test_an_old_report_keeps_its_stale_reason(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.wait(MINUTE * 100)
        status = rig.c.evaluate_input_freshness()

        assert status["reason"] == "stale"
        rig.c.apply_input_status(status)
        assert rig.c.input_stale is True

    @pytest.mark.asyncio
    async def test_the_frozen_clock_is_untouched_by_an_outage(self, rig: Rig) -> None:
        await rig.tick()
        before = rig.c.input_value_since
        await _outage_and_replay(rig)
        await rig.tick()

        assert rig.c.input_value_since == before

    @pytest.mark.asyncio
    async def test_a_replay_on_a_coordinator_that_watched_the_whole_time_is_frozen_too(
        self, rig: Rig
    ) -> None:
        await rig.tick()
        await rig.set(TEMP, "unavailable")
        await rig.tick()
        await rig.wait(OUTAGE)
        await rig.set(TEMP, HOT)
        status = rig.c.evaluate_input_freshness()

        assert status["reason"] == "frozen"
        assert status["recovery_pending"] is True
        assert status["recovery_reason"] == REASON_IDENTICAL

    @pytest.mark.asyncio
    async def test_after_a_reload_the_frozen_clock_has_nothing_and_the_hold_catches_it(
        self, rig: Rig, hass: HomeAssistant, mock_config_entry_with_outside: Any
    ) -> None:
        await rig.tick()
        await rig.set(TEMP, "unavailable")
        await rig.c.async_save()
        again = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await again.async_setup()
        again.async_track_input_recovery()
        await rig.wait(OUTAGE)
        await rig.set(TEMP, HOT)
        status = again.evaluate_input_freshness()

        assert status["unchanged_minutes"] == pytest.approx(0.0)
        assert status["blocked"] is True
        assert status["reason"] == INPUT_BLOCK_RECOVERING


class TestNormalOperationIsNotHeld:
    @pytest.mark.asyncio
    async def test_a_regular_reporter_is_never_held(self, rig: Rig) -> None:
        for _ in range(40):
            await rig.wait(MINUTE * 5)
            await rig.set(TEMP, HOT)
            await rig.tick()
            assert rig.room.pending is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_a_sensor_silent_but_inside_the_stale_window_is_not_held(self, rig: Rig) -> None:
        await rig.wait(MINUTE * 80)
        await rig.set(TEMP, HOT)
        await rig.tick()

        assert rig.room.pending is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_a_value_that_changes_every_report_is_never_held(self, rig: Rig) -> None:
        for n in range(20):
            await rig.wait(MINUTE * 10)
            await rig.set(TEMP, f"{25.0 + (n % 5) / 10}")
            assert rig.room.pending is False


class TestOutsideInputs:
    @pytest.mark.asyncio
    async def test_an_unconfirmed_outside_value_is_not_used_and_the_room_loop_runs(
        self, rig: Rig
    ) -> None:
        await rig.tick()
        assert rig.c.usable_outside_temp() == 8.0
        rig.calls.clear()

        await _outage_and_replay(rig, "8.0", OUTSIDE_TEMP)
        await rig.tick()

        assert rig.c.usable_outside_temp() is None
        assert rig.c.outside_recovery_pending is True
        assert rig.c.outside_input_stale is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_it_is_the_unavailable_fallback_and_nothing_else(self, rig: Rig) -> None:
        await rig.tick()
        await rig.set(OUTSIDE_TEMP, "unavailable")
        unavailable = rig.c.usable_outside_temp()
        await _outage_and_replay(rig, "8.0", OUTSIDE_TEMP)

        assert unavailable is None
        assert rig.c.usable_outside_temp() == unavailable

    @pytest.mark.asyncio
    async def test_a_second_outside_report_ends_the_wait(self, rig: Rig) -> None:
        await _outage_and_replay(rig, "8.0", OUTSIDE_TEMP)
        assert rig.c.usable_outside_temp() is None
        await rig.wait(MINUTE * 5)
        await rig.set(OUTSIDE_TEMP, "8.0")

        assert rig.c.usable_outside_temp() == 8.0

    @pytest.mark.asyncio
    async def test_the_outside_hold_ends_at_the_maximum_hold(self, rig: Rig) -> None:
        await _outage_and_replay(rig, "8.0", OUTSIDE_TEMP)
        await rig.wait(MINUTE * 60)

        assert rig.c.usable_outside_temp() == 8.0

    @pytest.mark.asyncio
    async def test_no_outside_repair_is_raised_for_the_wait(self, rig: Rig) -> None:
        await _outage_and_replay(rig, "8.0", OUTSIDE_TEMP)
        registry = ir.async_get(rig.hass)
        issue = ISSUE_STALE_OUTSIDE.format(entry_id=rig.c.entry.entry_id)
        for _ in range(3):
            await rig.tick()
            await rig.wait(MINUTE * (rig.c.adaptation_interval + 1))
            assert registry.async_get_issue(DOMAIN, issue) is None

    @pytest.mark.asyncio
    async def test_an_unconfirmed_outside_humidity_is_not_used(self, rig: Rig) -> None:
        await rig.tick()
        assert rig.c.usable_outside_humidity() == 80.0
        await _outage_and_replay(rig, "80.0", OUTSIDE_HUMIDITY)
        await rig.tick()

        assert rig.c.usable_outside_humidity() is None
        assert rig.c.outside_recovery_pending is True
        assert rig.c.outside_humidity_input_stale is False
        assert rig.sent() != []

    @pytest.mark.asyncio
    async def test_an_unconfirmed_room_humidity_is_not_judged_and_the_room_loop_runs(
        self, rig: Rig
    ) -> None:
        await _outage_and_replay(rig, "50.0", HUMIDITY)
        await rig.tick()

        assert rig.c.humidity is None
        assert rig.sent() != []


class TestTheUserIsNeverBlocked:
    @pytest.mark.asyncio
    async def test_send_now_still_sends_and_says_it_was_forced(self, rig: Rig) -> None:
        await _outage_and_replay(rig)
        await rig.tick()
        assert rig.calls == []

        await rig.c.async_send_now()

        assert rig.sent() != []
        assert rig.c.command_history[-1]["stale_input"] is True
        assert "unconfirmed reading after outage" in rig.c.command_history[-1]["reason"]

    @pytest.mark.asyncio
    async def test_switching_the_fresh_air_pause_on_still_turns_the_unit_off(
        self, rig: Rig
    ) -> None:
        rig.hass.states.async_set(CLIMATE, "cool", FULL_UNIT)
        await _outage_and_replay(rig)
        await rig.c.async_start_fresh_air_pause(dt_util.utcnow())

        assert "turn_off" in rig.sent()


class TestARestart:
    @pytest.mark.asyncio
    async def test_the_outage_survives_a_restart_and_the_replay_is_still_labelled(
        self, rig: Rig, hass: HomeAssistant, mock_config_entry_with_outside: Any
    ) -> None:
        await rig.tick()
        await rig.set(TEMP, "unavailable")
        await rig.c.async_save()

        again = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await again.async_setup()
        again.async_track_input_recovery()
        await rig.wait(OUTAGE)
        await rig.set(TEMP, HOT)

        assert again._recovery[TEMP].pending is True
        assert again._recovery[TEMP].reason == REASON_IDENTICAL

    @pytest.mark.asyncio
    async def test_an_input_that_was_healthy_before_the_restart_is_not_held_after_it(
        self, rig: Rig, hass: HomeAssistant, mock_config_entry_with_outside: Any
    ) -> None:
        await rig.tick()
        await rig.c.async_save()
        hass.states.async_set(TEMP, "unavailable")

        again = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await again.async_setup()
        again.async_track_input_recovery()
        await rig.wait(MINUTE * 2)
        await rig.set(TEMP, HOT)

        assert again._recovery[TEMP].pending is False
        assert again.evaluate_input_freshness()["blocked"] is False

    @pytest.mark.asyncio
    async def test_a_store_without_the_keys_loads_the_defaults(
        self, hass: HomeAssistant, mock_config_entry_with_outside: Any
    ) -> None:
        mock_config_entry_with_outside.add_to_hass(hass)
        coordinator = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await coordinator.async_setup()

        assert coordinator.recovery_hold_minutes == DEFAULT_RECOVERY_HOLD_MINUTES
        assert coordinator._recovery == {}

    @pytest.mark.asyncio
    async def test_the_hold_length_is_saved_and_restored(
        self, rig: Rig, hass: HomeAssistant, mock_config_entry_with_outside: Any
    ) -> None:
        await rig.c.async_set_recovery_hold(35)
        again = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await again.async_setup()

        assert again.recovery_hold_minutes == 35

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("stored", "expected"),
        [(-5, 0), (999, 240), ("long", 60), (None, 60), (float("nan"), 60), (47.6, 48)],
    )
    async def test_a_stray_stored_hold_is_clamped(
        self,
        hass: HomeAssistant,
        mock_config_entry_with_outside: Any,
        hass_storage: dict,
        stored: Any,
        expected: int,
    ) -> None:
        mock_config_entry_with_outside.add_to_hass(hass)
        probe = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        hass_storage[probe.store.key] = {
            "version": probe.store.version,
            "data": {"recovery_hold_minutes": stored},
        }
        coordinator = ClimateAdaptCoordinator(hass, mock_config_entry_with_outside)
        await coordinator.async_setup()

        assert coordinator.recovery_hold_minutes == expected


class TestTheSettingEntity:
    @pytest.mark.asyncio
    async def test_the_number_shows_and_sets_the_hold(self, rig: Rig) -> None:
        number = ClimateAdaptInputRecoveryHold(rig.c, rig.entry)
        assert number.native_value == DEFAULT_RECOVERY_HOLD_MINUTES
        assert (number.native_min_value, number.native_max_value, number.native_step) == (0, 240, 5)

        await number.async_set_native_value(90)
        assert rig.c.recovery_hold_minutes == 90
        await number.async_set_native_value(900)
        assert rig.c.recovery_hold_minutes == 240
        await number.async_set_native_value(-3)
        assert rig.c.recovery_hold_minutes == 0

    @pytest.mark.asyncio
    async def test_setting_it_sends_nothing(self, rig: Rig) -> None:
        number = ClimateAdaptInputRecoveryHold(rig.c, rig.entry)
        await number.async_set_native_value(30)

        assert rig.calls == []
