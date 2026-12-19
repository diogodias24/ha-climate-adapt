# SPDX-License-Identifier: Apache-2.0
"""A turn-on offer is held for 10 minutes after its reason goes away.

A room hovering at its heat start flips the ladder's answer between heat and
nothing every tick. Dropping the open offer on each flip made the next flip send
a new one, so one room could ask on the phone many times in half an hour. The
offer now survives a reason that has been gone for less than
OFFER_ON_HOLD_MINUTES in a row, and goes at once for the changes that are not a
flicker: the owner leaving, the room switched on, the unit turned on by hand, a
different mode wanted.

Scenario geometry is the one of test_offers.py: COLD wants heat, HOT wants cool,
IN_BAND wants nothing.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import Context, HomeAssistant

from custom_components.climate_adapt.const import OFFER_ON_HOLD_MINUTES

from .test_offers import COLD, HOT, IN_BAND, PERSON, Rig, _hot_pending, _rig
from .test_stale_input import _temp_state, _with_temp_state

HOLD = timedelta(minutes=OFFER_ON_HOLD_MINUTES)
STEP = timedelta(minutes=1)
INTERVAL = timedelta(minutes=15)


async def _cold_pending(hass: HomeAssistant, entry) -> Rig:
    rig = await _rig(hass, entry, room=COLD)
    await rig.tick()
    assert rig.offers.pending is not None
    assert rig.offers.pending["mode"] == "heat"
    return rig


async def _after(rig: Rig, freezer, delta: timedelta, temp: str) -> None:
    freezer.tick(delta)
    rig.room(temp)
    await rig.tick()


async def _unreadable_tick(rig: Rig, hass: HomeAssistant, freezer, delta: timedelta) -> None:
    """Tick on a sensor that is old enough for the assessment to be unusable.

    An `unavailable` state would not do: the coordinator returns before it
    reaches the offers, so the tick would never exercise the hold.
    """
    freezer.tick(delta)
    state = _temp_state(IN_BAND, updated_min_ago=300, reported_min_ago=300)
    with _with_temp_state(hass, state):
        await rig.tick()


def test_the_hold_is_ten_minutes() -> None:
    assert OFFER_ON_HOLD_MINUTES == 10


class TestFlappingRoom:
    @pytest.mark.asyncio
    async def test_fifteen_flips_around_the_heat_start_send_one_offer_and_clear_none(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        freezer.move_to(datetime(2031, 11, 18, 8, 32, tzinfo=UTC))
        rig = await _rig(hass, mock_config_entry, room=COLD)

        # Flip 1 is heat at 08:32, flip 15 is heat at 09:04, 2 min 20 s apart.
        for flip in range(1, 16):
            if flip > 1:
                freezer.tick(timedelta(minutes=2, seconds=20))
            rig.room(COLD if flip % 2 else IN_BAND)
            await rig.tick()

        assert len(rig.offered) == 1
        assert rig.cleared == []
        assert rig.offers.pending is not None

        hass.states.async_set(PERSON, "not_home")
        await rig.tick()

        assert len(rig.offered) == 1
        assert len(rig.cleared) == 1
        assert rig.offers.pending is None


class TestHoldWindow:
    @pytest.mark.asyncio
    async def test_the_offer_is_cleared_at_ten_minutes_and_not_before(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        await _after(rig, freezer, timedelta(0), IN_BAND)
        await _after(rig, freezer, HOLD - timedelta(seconds=1), IN_BAND)

        assert rig.offers.pending is not None
        assert rig.cleared == []

        await _after(rig, freezer, timedelta(seconds=1), IN_BAND)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1
        assert len(rig.offered) == 1

    @pytest.mark.asyncio
    async def test_the_clock_starts_on_the_first_tick_the_reason_is_gone(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        await _after(rig, freezer, timedelta(minutes=30), COLD)
        await _after(rig, freezer, STEP, IN_BAND)
        await _after(rig, freezer, HOLD - STEP, IN_BAND)

        assert rig.offers.pending is not None

    @pytest.mark.asyncio
    async def test_a_reason_back_at_nine_minutes_resets_the_clock_every_time(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        for _ in range(3):
            await _after(rig, freezer, timedelta(0), IN_BAND)
            await _after(rig, freezer, timedelta(minutes=9), IN_BAND)
            assert rig.offers.pending is not None
            await _after(rig, freezer, STEP, COLD)
            assert rig.offers.pending is not None

        # Three 9 minute gaps add up to 27 minutes and nothing was dropped.
        assert rig.cleared == []
        assert len(rig.offered) == 1

        await _after(rig, freezer, timedelta(0), IN_BAND)
        await _after(rig, freezer, HOLD, IN_BAND)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1

    @pytest.mark.asyncio
    async def test_no_second_offer_is_sent_while_one_is_held(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        for temp in (IN_BAND, COLD, IN_BAND, COLD, COLD, IN_BAND, COLD):
            await _after(rig, freezer, STEP, temp)

        assert len(rig.offered) == 1
        assert rig.cleared == []

    @pytest.mark.asyncio
    async def test_a_new_offer_does_not_inherit_the_old_clock(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)
        await _after(rig, freezer, timedelta(minutes=9), IN_BAND)
        assert rig.offers.pending["gone_since"] is not None

        hass.states.async_set(PERSON, "not_home")
        await _after(rig, freezer, STEP, COLD)
        assert rig.offers.pending is None
        hass.states.async_set(PERSON, "home")
        await _after(rig, freezer, STEP, COLD)

        assert len(rig.offered) == 2
        assert rig.offers.pending["gone_since"] is None
        await _after(rig, freezer, STEP, IN_BAND)
        await _after(rig, freezer, timedelta(minutes=5), IN_BAND)
        assert rig.offers.pending is not None

    @pytest.mark.asyncio
    async def test_an_unreadable_tick_does_not_reset_the_clock(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)
        gone_since = rig.offers.pending["gone_since"]
        assert gone_since is not None

        await _unreadable_tick(rig, hass, freezer, timedelta(minutes=5))

        assert rig.offers.pending is not None
        assert rig.offers.pending["gone_since"] == gone_since

    @pytest.mark.asyncio
    async def test_an_unreadable_tick_does_not_start_the_clock(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        await _unreadable_tick(rig, hass, freezer, timedelta(minutes=5))

        assert rig.offers.pending is not None
        assert rig.offers.pending["gone_since"] is None

    @pytest.mark.asyncio
    async def test_unreadable_ticks_alone_never_drop_the_offer(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)

        for _ in range(4):
            await _unreadable_tick(rig, hass, freezer, timedelta(minutes=5))

        assert rig.offers.pending is not None
        assert rig.cleared == []

    @pytest.mark.asyncio
    async def test_the_clock_keeps_running_through_an_outage(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)
        await _unreadable_tick(rig, hass, freezer, timedelta(minutes=5))
        await _unreadable_tick(rig, hass, freezer, timedelta(minutes=6))
        assert rig.offers.pending is not None

        await _after(rig, freezer, STEP, IN_BAND)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1


class TestNoHold:
    @pytest.mark.asyncio
    async def test_the_owner_leaving_drops_the_offer_on_that_tick(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        hass.states.async_set(PERSON, "not_home")
        await _after(rig, freezer, STEP, COLD)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1

    @pytest.mark.asyncio
    async def test_switching_the_room_on_drops_the_offer_on_that_tick(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        rig.coordinator.enabled = True
        await _after(rig, freezer, STEP, COLD)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1

    @pytest.mark.asyncio
    async def test_the_unit_turned_on_by_hand_drops_the_offer_on_that_tick(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        rig.ac("heat", context=Context())
        await _after(rig, freezer, STEP, COLD)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1

    @pytest.mark.asyncio
    async def test_a_unit_no_longer_off_is_dropped_by_the_tick_itself(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        with patch.object(rig.offers, "on_foreign_change"):
            rig.ac("heat", context=Context())
            await _after(rig, freezer, STEP, COLD)

        assert rig.offers.pending is None
        assert len(rig.cleared) == 1

    @pytest.mark.asyncio
    async def test_a_different_wanted_mode_drops_the_offer_and_sends_the_new_one(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        # The real ladder confirms a heat to cool change over intervals longer than the
        # hold, so the answer is forced here: the reason went away a minute ago, and
        # the ladder now wants cool.
        await _after(rig, freezer, STEP, IN_BAND)
        assert rig.cleared == []
        real_assess = rig.offers.assess

        def wants_cool(climate_state, evaluation):
            return real_assess(climate_state, evaluation)._replace(wanted="cool")

        with patch.object(rig.offers, "assess", side_effect=wants_cool):
            await _after(rig, freezer, STEP, HOT)

        assert len(rig.cleared) == 1
        assert len(rig.offered) == 2
        assert rig.offers.pending["mode"] == "cool"
        assert rig.offers.pending["gone_since"] is None

    @pytest.mark.asyncio
    async def test_a_real_heat_to_cool_change_is_held_then_replaced(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)

        await _after(rig, freezer, STEP, HOT)
        assert rig.offers.pending["mode"] == "heat"
        await _after(rig, freezer, INTERVAL, HOT)
        assert rig.offers.pending is None
        await _after(rig, freezer, INTERVAL, HOT)

        assert rig.offers.pending["mode"] == "cool"
        assert len(rig.offered) == 2

    @pytest.mark.asyncio
    async def test_a_manual_change_clears_the_offer_and_its_clock(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)

        rig.offers.on_foreign_change()

        assert rig.offers.pending is None


class TestHoldWithSnooze:
    @pytest.mark.asyncio
    async def test_no_on_a_held_offer_snoozes_it_as_before(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _cold_pending(hass, mock_config_entry)
        await _after(rig, freezer, timedelta(0), IN_BAND)
        await _after(rig, freezer, timedelta(minutes=5), IN_BAND)
        assert rig.offers.pending is not None

        await rig.no()
        assert rig.offers.pending is None
        await _after(rig, freezer, STEP, COLD)
        await _after(rig, freezer, timedelta(hours=1), COLD)

        assert len(rig.offered) == 1
        assert rig.climate_calls == []


class TestTurnOffOfferUnchanged:
    @pytest.mark.asyncio
    async def test_a_turn_off_offer_is_still_dropped_when_the_room_needs_the_unit_again(
        self, hass: HomeAssistant, mock_config_entry
    ) -> None:
        rig = await _hot_pending(hass, mock_config_entry)
        await rig.yes()
        assert rig.offers.started_mode == "cool"

        rig.room(IN_BAND)
        await rig.tick()
        assert rig.offers.pending is not None
        assert rig.offers.pending["kind"] == "off"

        rig.room(HOT)
        await rig.tick()

        assert rig.offers.pending is None

    @pytest.mark.asyncio
    async def test_a_turn_off_offer_stays_open_while_the_room_is_in_band(
        self, hass: HomeAssistant, mock_config_entry, freezer
    ) -> None:
        rig = await _hot_pending(hass, mock_config_entry)
        await rig.yes()

        for _ in range(4):
            await _after(rig, freezer, STEP, IN_BAND)

        assert rig.offers.pending is not None
        assert rig.offers.pending["kind"] == "off"
        assert len(rig.offered) == 2
        assert rig.cleared == []
