"""Tests for polling, confirmation and options."""
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, async_fire_time_changed)
from somweb import Door, DoorStatusType as S


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield


async def setup(hass, options=None):
    c = MagicMock(udi="abc")
    c.is_alive = AsyncMock(return_value=True)
    c.authenticate = AsyncMock(return_value=MagicMock(success=True))
    c.get_doors.return_value = [Door(1, "Poort")]
    c.get_door_status = AsyncMock(return_value=S.CLOSED)
    c.door_action = AsyncMock(return_value=True)
    e = MockConfigEntry(domain="somweb", version=1, minor_version=2, options=options or {},
        data={"id": "abc", "url": "http://x", "username": "u", "password": "p"})
    e.add_to_hass(hass)
    p = patch("custom_components.somweb.SomwebClient", return_value=c)
    p.start()
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e, c, p


async def tick(hass, s):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=s))
    await asyncio.sleep(0.7)
    await hass.async_block_till_done()


def st(hass):
    return hass.states.get("cover.poort").state


async def test_glitch_ignored_and_real_open(hass):
    e, c, p = await setup(hass)
    assert st(hass) == "closed"
    c.get_door_status.side_effect = [S.OPEN, S.CLOSED]
    await tick(hass, 2.6)
    assert st(hass) == "closed" and c.get_door_status.call_count == 3
    c.get_door_status.side_effect = None
    c.get_door_status.return_value = S.OPEN
    await tick(hass, 5.2)
    assert st(hass) == "open"
    c.get_door_status.return_value = S.CLOSED
    await tick(hass, 9)
    assert st(hass) == "closed"
    p.stop()


async def test_no_confirm(hass):
    e, c, p = await setup(hass, {"scan_interval": 2, "confirm_open": False})
    c.get_door_status.side_effect = [S.OPEN]
    await tick(hass, 2.6)
    assert st(hass) == "open"
    p.stop()


async def test_options_change_interval(hass):
    e, c, p = await setup(hass)
    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(
        r["flow_id"], {"scan_interval": 60, "confirm_open": True})
    assert r["type"] == "create_entry"
    await hass.async_block_till_done()
    n = c.get_door_status.call_count
    await tick(hass, 30)
    assert c.get_door_status.call_count == n
    await tick(hass, 62)
    assert c.get_door_status.call_count == n + 1
    p.stop()


@pytest.mark.parametrize(("svc", "moving", "begin", "end"), [
    ("open_cover", "opening", S.CLOSED, S.OPEN), ("close_cover", "closing", S.OPEN, S.CLOSED)])
async def test_moving(hass, svc, moving, begin, end):
    e, c, p = await setup(hass)
    c.get_door_status.return_value = begin
    await tick(hass, 2.6)
    ev = asyncio.Event()

    async def wait(*_):
        await ev.wait()
    c.wait_for_door_state = wait
    t = hass.async_create_task(hass.services.async_call("cover", svc, {"entity_id": "cover.poort"}, blocking=True))
    await asyncio.sleep(0.05)
    assert st(hass) == moving
    c.get_door_status.return_value = end
    ev.set()
    await t
    assert st(hass) == {S.OPEN: "open", S.CLOSED: "closed"}[end]
    p.stop()


async def test_glitch_after_unavailable_ignored(hass):
    e, c, p = await setup(hass)
    c.get_door_status.return_value = S.UNKNOWN
    await tick(hass, 2.6)
    assert st(hass) == "unavailable"
    c.get_door_status.side_effect = [S.OPEN, S.CLOSED]
    await tick(hass, 5.2)
    assert st(hass) == "closed"
    p.stop()
