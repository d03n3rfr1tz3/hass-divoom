"""HA integration tests for services.py: the divoom.* domain services.

They use a Mock() as device and assert which show_*/send_* call reaches it,
and how the service layer resolves its target and reports failures.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from unittest.mock import Mock

import aiohttp
import pytest
import voluptuous as vol

from homeassistant.const import CONF_MAC, CONF_NAME
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.selector import selector
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml, parse_yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.divoom import notify as notify_module
from custom_components.divoom.config_flow import DEVICE_TYPES
from custom_components.divoom.const import CONF_DEVICE, CONF_DEVICE_TYPE, DOMAIN
from custom_components.divoom.devices.aurabox import Aurabox
from custom_components.divoom.devices.backpack import Backpack
from custom_components.divoom.devices.ditoo import Ditoo
from custom_components.divoom.devices.divoom import DivoomUnsupportedError
from custom_components.divoom.devices.flowtoo import FlowToo
from custom_components.divoom.devices.minitoo import MiniToo
from custom_components.divoom.devices.pixoo import Pixoo
from custom_components.divoom.devices.tiivoo2 import Tiivoo2
from custom_components.divoom.devices.timeboxmini import TimeboxMini
from custom_components.divoom.notify import VALID_MODES
from custom_components.divoom.services import (
    SERVICE_SCHEMAS,
    _resolve_target,
    async_refresh_service_descriptions,
    device_slug,
)

from .test_notify import make_mocked_service

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

COMPONENT_PATH = Path(__file__).parents[2] / "custom_components" / "divoom"


def register_device(hass, mac="11:22:33:44:55:66", loaded=True, device_type=None):
    """Put a mocked device behind a config entry, the way async_setup_entry
    plus the notify platform would."""
    data = {CONF_MAC: mac}
    if device_type is not None:
        data[CONF_DEVICE_TYPE] = device_type
    entry = MockConfigEntry(domain=DOMAIN, data=data, title="Divoom Test")
    entry.add_to_hass(hass)

    service = make_mocked_service()
    if loaded:
        hass.data.setdefault(DOMAIN, {}).setdefault("loaded", {})[mac] = service

    return entry, service


def register_named_device(hass, mac, title, name="Divoom Device"):
    """A manually added entry keeps its placeholder name when the user renames
    the title, so the name alone doesn't tell such entries apart."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_MAC: mac, CONF_NAME: name}, title=title)
    entry.add_to_hass(hass)

    service = make_mocked_service()
    hass.data.setdefault(DOMAIN, {}).setdefault("loaded", {})[mac] = service

    return entry, service


async def test_async_setup_registers_clock_service(hass):
    """Services are registered in async_setup, so without a config entry a
    call fails with a readable message instead of "unknown service"."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    assert hass.services.has_service(DOMAIN, "clock")


async def test_resolve_target_returns_loaded_device_for_slug(hass):
    entry, service = register_device(hass)

    assert _resolve_target(hass, {CONF_DEVICE: device_slug(entry)}) is service


@pytest.mark.parametrize("device", ["Divoom Test", "divoom test", "DIVOOM_TEST"])
async def test_resolve_target_accepts_the_name_in_any_spelling(hass, device):
    """The slug is what the UI writes, but a handwritten automation naming the
    device the way it is shown has to hit the same entry."""
    _, service = register_device(hass)

    assert _resolve_target(hass, {CONF_DEVICE: device}) is service


async def test_resolve_target_still_accepts_a_raw_entry_id(hass):
    """A raw entry ID still resolves, as automations built with the former
    config_entry picker carry one."""
    entry, service = register_device(hass)

    assert _resolve_target(hass, {CONF_DEVICE: entry.entry_id}) is service


async def test_resolve_target_unknown_device_raises(hass):
    register_device(hass)

    with pytest.raises(ServiceValidationError) as error:
        _resolve_target(hass, {CONF_DEVICE: "divoom_kitchen"})

    assert error.value.translation_key == "device_not_found"


async def test_resolve_target_ambiguous_device_raises(hass):
    """A slug that fits two entries raises instead of picking one."""
    register_named_device(hass, "11:22:33:44:55:60", "Divoom PixooMax")
    register_named_device(hass, "11:22:33:44:55:61", "Divoom Ditoo")

    with pytest.raises(ServiceValidationError) as error:
        _resolve_target(hass, {CONF_DEVICE: "divoom_device"})

    assert error.value.translation_key == "device_ambiguous"


async def test_resolve_target_entry_of_another_domain_raises(hass):
    """async_get_entry looks up across all domains, so an entry id belonging
    to some other integration must not resolve here."""
    foreign = MockConfigEntry(domain="not_divoom", data={CONF_MAC: "11:22:33:44:55:66"})
    foreign.add_to_hass(hass)
    register_device(hass)

    with pytest.raises(ServiceValidationError) as error:
        _resolve_target(hass, {CONF_DEVICE: foreign.entry_id})

    assert error.value.translation_key == "device_not_found"


async def test_resolve_target_entry_without_loaded_device_raises(hass):
    """The entry exists but its device never made it into hass.data - the
    notify platform failed to set up, or the entry was unloaded."""
    entry, _ = register_device(hass, loaded=False)

    with pytest.raises(ServiceValidationError) as error:
        _resolve_target(hass, {CONF_DEVICE: device_slug(entry)})

    assert error.value.translation_key == "device_not_loaded"


async def test_clock_service_requires_device(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "clock", {"clock": 1}, blocking=True)


async def _device_field(hass, mode="clock"):
    descriptions = await async_get_all_descriptions(hass)
    return descriptions[DOMAIN][mode]["fields"][CONF_DEVICE]


async def test_device_field_offers_the_configured_devices(hass):
    """services.yaml can only describe a static field, so the picker is built
    at runtime - and it has to offer the very value _resolve_target takes."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, _ = register_device(hass)

    await async_refresh_service_descriptions(hass)

    for mode in SERVICE_SCHEMAS:
        field = await _device_field(hass, mode)
        assert field["required"] is True, mode
        assert field["selector"]["select"]["options"] == [
            {"value": device_slug(entry), "label": entry.title}
        ], mode
        # a custom value picker would show the slug instead of the title once picked
        assert field["selector"]["select"]["custom_value"] is False, mode

        # a key the frontend doesn't know would just show nothing
        selector(field["selector"])


@pytest.mark.parametrize(
    ("titles", "expected"),
    [
        (["Divoom PixooMax", "Divoom Ditoo"], ["divoom_pixoomax", "divoom_ditoo"]),
        (["Divoom Device", "Divoom Device"], None),
    ],
    ids=["title-slug", "entry-id"],
)
async def test_device_field_values_reach_their_own_device(hass, titles, expected):
    """Entries sharing a name get distinct values, each reaching its own
    device."""
    assert await async_setup_component(hass, DOMAIN, {})
    devices = [
        register_named_device(hass, "11:22:33:44:55:6{}".format(i), title)
        for i, title in enumerate(titles)
    ]

    await async_refresh_service_descriptions(hass)

    options = (await _device_field(hass))["selector"]["select"]["options"]
    values = [option["value"] for option in options]
    assert values == (expected or [entry.entry_id for entry, _ in devices])
    for value, (entry, service) in zip(values, devices):
        assert _resolve_target(hass, {CONF_DEVICE: value}) is service


async def test_device_field_keeps_a_unique_name_as_value(hass):
    """Existing automations store the name slug, so an entry that is the only
    one with its name keeps it."""
    assert await async_setup_component(hass, DOMAIN, {})
    register_named_device(hass, "11:22:33:44:55:60", "Divoom PixooMax")
    register_named_device(hass, "11:22:33:44:55:61", "Divoom Ditoo", name="Divoom Ditoo")

    await async_refresh_service_descriptions(hass)

    options = (await _device_field(hass))["selector"]["select"]["options"]
    assert [option["value"] for option in options] == ["divoom_device", "divoom_ditoo"]


async def test_device_field_falls_back_to_the_static_selector(hass):
    """Without a config entry there is nothing to pick, so the text field from
    services.yaml has to survive the refresh."""
    assert await async_setup_component(hass, DOMAIN, {})

    await async_refresh_service_descriptions(hass)

    assert await _device_field(hass) == SERVICES_YAML["clock"]["fields"][CONF_DEVICE]


async def test_clock_service_rejects_negative_style(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), "clock": -1}, blocking=True
        )

    service._device.show_clock.assert_not_called()


async def test_clock_service_calls_show_clock_off_the_event_loop(hass):
    """call_mode does blocking socket I/O, so the service handler has to hand
    it to an executor thread rather than run it on the event loop."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    loop_thread = threading.get_ident()
    calling_threads = []
    service._device.show_clock.side_effect = lambda **kwargs: calling_threads.append(
        threading.get_ident()
    )

    await hass.services.async_call(
        DOMAIN,
        "clock",
        {CONF_DEVICE: device_slug(entry), "clock": 1, "calendar": True, "color": [250, 0, 0]},
        blocking=True,
    )

    service._device.show_clock.assert_called_once_with(
        clock=1, clock_id=None, twentyfour=None, weather=None, temp=None,
        calendar=True, color=[250, 0, 0], hot=None,
    )
    assert calling_threads != [loop_thread]


async def test_clock_service_omits_unset_fields(hass):
    """services.yaml carries no `default:` values, so an untouched field
    arrives as None and the service path sends no more than the notify path."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), "clock": 1}, blocking=True
    )

    service._device.show_clock.assert_called_once_with(
        clock=1, clock_id=None, twentyfour=None, weather=None, temp=None,
        calendar=None, color=None, hot=None,
    )


async def test_clock_service_reconnects_first(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), "clock": 1}, blocking=True
    )

    service._device.reconnect.assert_called_once_with(skipPing=False)


async def test_disconnect_after_releases_only_the_requested_action(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)
    target = {CONF_DEVICE: device_slug(entry)}
    await hass.services.async_call(DOMAIN, "on", target, blocking=True)
    service._device.disconnect.assert_not_called()

    await hass.services.async_call(DOMAIN, "clock", {**target, "clock": 1, "disconnect_after": True}, blocking=True)
    service._device.show_clock.assert_called_once()
    service._device.disconnect.assert_called_once_with()


async def test_clock_service_raises_when_call_mode_fails(hass):
    """A False from call_mode has to surface in the UI. The notify path can
    only log it, but a service call has somewhere to throw."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)
    service.call_mode = Mock(return_value=False)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), "clock": 1}, blocking=True
        )

    assert error.value.translation_key == "mode_failed"


async def test_notify_and_service_clock_paths_produce_identical_show_clock_call(hass):
    """Both entry points share call_mode, so the same parameters reach the
    device identically."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, via_service = register_device(hass)
    via_notify = make_mocked_service()

    params = {
        "clock": 1,
        "clock_id": 848,
        "twentyfour": True,
        "weather": False,
        "temp": False,
        "calendar": True,
        "color": [250, 0, 0],
        "hot": False,
    }

    await hass.services.async_call(
        DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), **params}, blocking=True
    )
    via_notify.send_message(data={"mode": "clock", **params})

    assert via_service._device.mock_calls == via_notify._device.mock_calls


# (mode, service params, notify data, device method, expected args, expected kwargs)
# text/visualization deliberately use the packed `color` form on the notify
# side, so the parity test also covers the legacy way of passing both colors.
DISPATCH_CASES = [
    (
        "light",
        {"brightness": 75, "color": [250, 0, 0]},
        {"brightness": 75, "color": [250, 0, 0]},
        "show_light", (), {"color": [250, 0, 0], "brightness": 75, "power": True, "effect": None},
    ),
    (
        "light",
        {"brightness": 75, "color": [250, 0, 0], "effect": 3},
        {"brightness": 75, "color": [250, 0, 0], "effect": 3},
        "show_light", (), {"color": [250, 0, 0], "brightness": 75, "power": True, "effect": 3},
    ),
    ("on", {}, {}, "send_on", (), {}),
    ("off", {}, {}, "send_off", (), {}),
    (
        "brightness",
        {"brightness": 100}, {"brightness": 100},
        "send_brightness", (), {"value": 100},
    ),
    (
        "image",
        {"file": "ha16.gif", "time": 80}, {"file": "ha16.gif", "time": 80},
        "show_image", (os.path.join("pixelart", "ha16.gif"),), {"time": 80},
    ),
    (
        "text",
        {"text": "Hi Divoom", "font": "divoom.ttf", "size": 16, "time": 100, "speed": 20,
         "foreground_color": [250, 0, 0], "background_color": [0, 0, 0]},
        {"text": "Hi Divoom", "font": "divoom.ttf", "size": 16, "time": 100, "speed": 20,
         "color": [[250, 0, 0], [0, 0, 0]]},
        "show_text", ("Hi Divoom", os.path.join("fonts", "divoom.ttf")),
        {"size": 16, "time": 100, "color1": [250, 0, 0], "color2": [0, 0, 0], "speed": 20, "file": None},
    ),
    (
        "text",
        {"text": "Hi Divoom", "background_color": [0, 0, 0]},
        {"text": "Hi Divoom", "color": [None, [0, 0, 0]]},
        "show_text", ("Hi Divoom", None),
        {"size": None, "time": None, "color1": None, "color2": [0, 0, 0], "speed": None, "file": None},
    ),
    (
        "text",
        {"text": "Hi Divoom", "file": "ha16.gif", "time": 80}, {"text": "Hi Divoom", "file": "ha16.gif", "time": 80},
        "show_text", ("Hi Divoom", None),
        {"size": None, "time": 80, "color1": None, "color2": None, "speed": None,
         "file": os.path.join("pixelart", "ha16.gif")},
    ),
    (
        "text",
        {"text": "45.0", "static": True, "bold": True}, {"text": "45.0", "static": True, "bold": True},
        "show_text", ("45.0", None),
        {"size": None, "time": None, "color1": None, "color2": None, "speed": None, "file": None,
         "static": True, "bold": True},
    ),
    ("design", {"number": 2}, {"number": 2}, "show_design", (), {"number": 2}),
    (
        "store",
        {"file": ["ha16.gif", "ha16.gif"], "number": 1}, {"file": ["ha16.gif", "ha16.gif"], "number": 1},
        "store_slot", ([os.path.join("pixelart", "ha16.gif")] * 2,), {"number": 1, "time": None},
    ),
    ("effects", {"number": 2}, {"number": 2}, "show_effects", (), {"number": 2}),
    (
        "visualization",
        {"number": 2, "foreground_color": [250, 0, 0], "background_color": [0, 0, 0]},
        {"number": 2, "color": [[250, 0, 0], [0, 0, 0]]},
        "show_visualization", (), {"number": 2, "color1": [250, 0, 0], "color2": [0, 0, 0]},
    ),
    (
        "signal",
        {"number": 2}, {"number": 2},
        "show_signal", (), {"number": 2, "color1": None, "color2": None},
    ),
    (
        "alarm",
        {"number": 0, "value": "07:30:00", "weekday": ["mon", "tue"], "alarmmode": 0,
         "triggermode": 0, "frequency": 100.3, "volume": 75},
        {"number": 0, "value": "07:30:00", "weekday": ["mon", "tue"], "alarmmode": 0,
         "triggermode": 0, "frequency": 100.3, "volume": 75},
        "show_alarm", (),
        {"number": 0, "time": "07:30:00", "weekdays": ["mon", "tue"], "alarmMode": 0,
         "triggerMode": 0, "frequency": 100.3, "volume": 75},
    ),
    (
        "countdown",
        {"value": True, "countdown": "00:01:30"}, {"value": True, "countdown": "00:01:30"},
        "show_countdown", (), {"value": True, "countdown": "00:01:30"},
    ),
    ("timer", {"value": True}, {"value": True}, "show_timer", (), {"value": True}),
    ("timer", {"value": "reset"}, {"value": "reset"}, "show_timer", (), {"value": "reset"}),
    ("timer", {"value": 2}, {"value": 2}, "show_timer", (), {"value": 2}),
    (
        "memorial",
        {"number": 0, "value": "2000-12-31 00:00:00", "text": "Happy New Year!"},
        {"number": 0, "value": "2000-12-31 00:00:00", "text": "Happy New Year!"},
        "show_memorial", (),
        {"number": 0, "value": "2000-12-31 00:00:00", "text": "Happy New Year!", "animate": True},
    ),
    (
        "scoreboard",
        {"player1": 2, "player2": 1}, {"player1": 2, "player2": 1},
        "show_scoreboard", (), {"blue": 2, "red": 1},
    ),
    ("noise", {"value": True}, {"value": True}, "show_noise", (), {"value": True}),
    (
        "sleep",
        {"value": True, "time": 30, "sleepmode": 4, "volume": 10,
         "color": [255, 255, 0], "brightness": 50, "frequency": 100.3},
        {"value": True, "time": 30, "sleepmode": 4, "volume": 10,
         "color": [255, 255, 0], "brightness": 50, "frequency": 100.3},
        "show_sleep", (True, 30, 4, 10, [255, 255, 0], 50, 100.3, [None] * 8), {},
    ),
    (
        "sleep",
        {"value": True, "time": 30, "volume1": 40, "volume8": 20},
        {"value": True, "time": 30, "volume1": 40, "volume8": 20},
        "show_sleep", (True, 30, None, None, None, None, None, [40, None, None, None, None, None, None, 20]), {},
    ),
    (
        "datetime",
        {"value": "2024-12-31 18:30:00"}, {"value": "2024-12-31 18:30:00"},
        "send_datetime", (), {"value": "2024-12-31 18:30:00"},
    ),
    (
        "equalizer",
        {"number": 2, "audiomode": True, "backgroundmode": False, "streammode": False},
        {"number": 2, "audiomode": True, "backgroundmode": False, "streammode": False},
        "show_equalizer", (),
        {"number": 2, "audioMode": True, "backgroundMode": False, "streamMode": False},
    ),
    ("volume", {"volume": 75}, {"volume": 75}, "send_volume", (), {"value": 75}),
    ("playstate", {"value": True}, {"value": True}, "send_playstate", (), {"value": True}),
    ("playstate", {"value": "next"}, {"value": "next"}, "send_playstate", (), {"value": "next"}),
    (
        "radio",
        {"value": True, "frequency": 100.3}, {"value": True, "frequency": 100.3},
        "show_radio", (), {"value": True, "frequency": 100.3},
    ),
    (
        "radio",
        {"value": "sdcard"}, {"value": "sdcard"},
        "show_radio", (), {"value": "sdcard", "frequency": None},
    ),
    ("lyrics", {}, {}, "show_lyrics", (), {"effect": None, "background": None}),
    (
        "lyrics",
        {"effect": 3, "background": 17}, {"effect": 3, "background": 17},
        "show_lyrics", (), {"effect": 3, "background": 17},
    ),
    ("keyboard", {"value": "next"}, {"value": "next"}, "send_keyboard", (), {"value": "next"}),
    ("game", {"value": 2}, {"value": 2}, "show_game", (), {"value": 2}),
    (
        "gamecontrol",
        {"value": "go"}, {"value": "go"},
        "send_gamecontrol", (), {"value": "go"},
    ),
    (
        "weather",
        {"value": 25, "unit": "°C", "weather": "rainy"},
        {"value": 25, "unit": "°C", "weather": "rainy"},
        "send_weather", (), {"value": 25.0, "weather": 6, "unit": "°C"},
    ),
    (
        "temperature",
        {"value": "°F", "color": [250, 0, 0]}, {"value": "°F", "color": [250, 0, 0]},
        "show_temperature", (), {"value": "°F", "color": [250, 0, 0]},
    ),
    (
        "raw",
        {"raw": [0x74, 0x64]}, {"raw": [0x74, 0x64]},
        "send_raw", ([0x74, 0x64],), {},
    ),
    ("connect", {}, {}, "reconnect", (), {"skipPing": False}),
    ("disconnect", {}, {}, "disconnect", (), {}),
]

DISPATCH_IDS = [
    "{}-{}".format(case[0], index) for index, case in enumerate(DISPATCH_CASES)
]


@pytest.mark.parametrize(
    "mode,params,notify_data,method,args,kwargs", DISPATCH_CASES, ids=DISPATCH_IDS
)
async def test_service_dispatches_to_device(hass, mode, params, notify_data, method, args, kwargs):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, mode, {CONF_DEVICE: device_slug(entry), **params}, blocking=True
    )

    getattr(service._device, method).assert_called_once_with(*args, **kwargs)


@pytest.mark.parametrize(
    "mode,params,notify_data,method,args,kwargs", DISPATCH_CASES, ids=DISPATCH_IDS
)
async def test_notify_and_service_paths_match(hass, mode, params, notify_data, method, args, kwargs):
    """Both entry points go through call_mode, so the device must not be able
    to tell them apart."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, via_service = register_device(hass)
    via_notify = make_mocked_service()

    await hass.services.async_call(
        DOMAIN, mode, {CONF_DEVICE: device_slug(entry), **params}, blocking=True
    )
    via_notify.send_message(data={"mode": mode, **notify_data})

    assert via_service._device.mock_calls == via_notify._device.mock_calls


@pytest.mark.parametrize(
    "mode,params",
    [
        ("clock", {}),
        ("light", {}),
        ("brightness", {}),
        ("image", {}),
        ("text", {}),
        ("design", {}),
        ("effects", {}),
        ("visualization", {}),
        ("signal", {}),
        ("countdown", {}),
        ("timer", {}),
        ("noise", {}),
        ("sleep", {}),
        ("equalizer", {}),
        ("volume", {}),
        ("playstate", {}),
        ("radio", {}),
        ("keyboard", {}),
        ("gamecontrol", {}),
        ("weather", {}),
        ("temperature", {}),
        ("raw", {}),
        ("store", {"number": 0}),
    ],
)
async def test_service_requires_mandatory_field(hass, mode, params):
    """The schema rejects a call without these, instead of a silent no-op or
    a device default picking for the caller."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, mode, {CONF_DEVICE: device_slug(entry), **params}, blocking=True
        )

    assert service._device.mock_calls == []


async def test_clock_service_accepts_clock_id_without_clock(hass):
    """Picking a clock by its id is a complete instruction on its own, so the
    caller must not be forced to name a style those devices ignore anyway."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "clock", {CONF_DEVICE: device_slug(entry), "clock_id": 848}, blocking=True
    )

    service._device.show_clock.assert_called_once_with(
        clock=None, clock_id=848, twentyfour=None, weather=None, temp=None,
        calendar=None, color=None, hot=None,
    )


CATALOG_URL = "https://app.divoom-gz.com/Channel/{}"


async def _clock_fields(hass):
    descriptions = await async_get_all_descriptions(hass)
    return descriptions[DOMAIN]["clock"]["fields"]


@pytest.mark.parametrize(
    ("device_types", "sections"),
    [
        (["minitoo"], {"catalog"}),
        (["tiivoo2"], {"catalog"}),
        (["flowtoo"], {"catalog"}),
        (["ditoo"], {"classic"}),
        (["minitoo", "ditoo"], {"classic", "catalog"}),
        ([], {"classic", "catalog"}),
    ],
)
async def test_clock_sections_follow_the_configured_device_types(hass, aioclient_mock, device_types, sections):
    """HA can't hide a field depending on the picked device, so the clock
    action offers only what the configured devices understand."""
    aioclient_mock.post(CATALOG_URL.format("GetDialType"), json={"DialTypeList": []})
    assert await async_setup_component(hass, DOMAIN, {})
    for index, device_type in enumerate(device_types):
        register_device(hass, mac="11:22:33:44:55:6{}".format(index), device_type=device_type)

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    fields = await _clock_fields(hass)
    assert {key for key, value in fields.items() if "fields" in value} == sections
    assert CONF_DEVICE in fields


@pytest.mark.parametrize(
    ("device_types", "present"),
    [
        (["minitoo"], True),
        (["tiivoo2"], True),
        (["flowtoo"], False),
        (["ditoo"], False),
        (["minitoo", "ditoo"], True),
        ([], True),
    ],
)
@pytest.mark.parametrize(("mode", "section"), [("sleep", "whitenoise"), ("lyrics", "style")])
async def test_whitenoise_and_lyrics_sections_follow_the_configured_device_types(hass, aioclient_mock, device_types, present, mode, section):
    """The white noise volumes and the lyrics style only reach the MiniToo and
    the Tiivoo 2, so the UI offers them only with one of those set up."""
    aioclient_mock.post(CATALOG_URL.format("GetDialType"), json={"DialTypeList": []})
    assert await async_setup_component(hass, DOMAIN, {})
    for index, device_type in enumerate(device_types):
        register_device(hass, mac="11:22:33:44:55:6{}".format(index), device_type=device_type)

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    fields = (await async_get_all_descriptions(hass))[DOMAIN][mode]["fields"]
    assert (section in fields) == present
    assert CONF_DEVICE in fields


async def test_clock_id_field_offers_the_cloud_catalog(hass, aioclient_mock):
    """The ids are only known to the Divoom cloud, so the picker is filled from
    its public catalog - and repeated names stay apart by their id."""
    dials = {
        "Normal": [
            {"ClockId": 1, "Name": "Twin"},
            {"ClockId": 2, "Name": "Twin "},
            {"ClockId": 3, "Name": "Bun\\'s clock"},
        ],
        "Nature&Weather": [{"ClockId": 4, "Name": "Rain"}],
        "Nature&Weather（Weather syncs via app）": [{"ClockId": 5, "Name": "Rain"}, {"ClockId": 6, "Name": "Sun"}],
    }
    requested = []

    async def dial_list(method, url, data):
        requested.append(data["DialType"])
        return AiohttpClientMockResponse(method, url, json={"DialList": dials.get(data["DialType"], [])})

    aioclient_mock.post(CATALOG_URL.format("GetDialType"), json={"DialTypeList": ["Normal", "Social", *list(dials)[1:]]})
    aioclient_mock.post(CATALOG_URL.format("GetDialList"), side_effect=dial_list)
    assert await async_setup_component(hass, DOMAIN, {})
    register_device(hass, device_type="minitoo")

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert "Social" not in requested
    field = (await _clock_fields(hass))["catalog"]["fields"]["clock_id"]
    assert field["selector"]["select"]["custom_value"] is True
    assert field["selector"]["select"]["options"] == [
        {"value": "1", "label": "Normal · Twin (1)"},
        {"value": "2", "label": "Normal · Twin (2)"},
        {"value": "3", "label": "Normal · Bun's clock"},
        {"value": "4", "label": "Nature&Weather · Rain (4)"},
        {"value": "5", "label": "Nature&Weather · Rain (5)"},
        {"value": "6", "label": "Nature&Weather · Sun"},
    ]
    selector(field["selector"])


async def test_clock_id_field_stays_a_number_without_the_cloud(hass, aioclient_mock):
    """The catalog is only a convenience - without it the id is typed in, and
    the next refresh tries again."""
    aioclient_mock.post(CATALOG_URL.format("GetDialType"), exc=aiohttp.ClientError())
    assert await async_setup_component(hass, DOMAIN, {})
    register_device(hass, device_type="minitoo")

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    field = (await _clock_fields(hass))["catalog"]["fields"]["clock_id"]
    assert field == SERVICES_YAML["clock"]["fields"]["catalog"]["fields"]["clock_id"]
    assert aioclient_mock.call_count == 1

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert aioclient_mock.call_count == 2


@pytest.mark.parametrize("mode", ["on", "off"])
async def test_on_off_services_take_no_parameters(hass, mode):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, _ = register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, mode, {CONF_DEVICE: device_slug(entry), "brightness": 50}, blocking=True
        )


async def test_image_outside_media_directory_raises(hass):
    """_resolve_path rejects the traversal, call_mode returns False - on the
    service path that has to become a visible error, not just a log line."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN,
            "image",
            {CONF_DEVICE: device_slug(entry), "file": "../../secrets.yaml"},
            blocking=True,
        )

    assert error.value.translation_key == "mode_failed"
    service._device.show_image.assert_not_called()


@pytest.mark.parametrize(
    ("mode", "params", "method"),
    [
        ("image", {"file": "missing.gif"}, "show_image"),
        ("text", {"text": "Hi Divoom", "file": "missing.gif"}, "show_text"),
    ],
)
async def test_missing_file_fails_without_dropping_the_connection(hass, mode, params, method):
    """A typo in a file name is no connection loss."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(DOMAIN, mode, {CONF_DEVICE: device_slug(entry), **params}, blocking=True)

    assert error.value.translation_key == "mode_failed"
    getattr(service._device, method).assert_not_called()
    service._device.disconnect.assert_not_called()


async def test_store_with_a_missing_file_stores_nothing(hass):
    """A typo in one name must not store half the list or drop the connection."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN, "store", {CONF_DEVICE: device_slug(entry), "file": ["ha16.gif", "missing.gif"], "number": 0}, blocking=True
        )

    assert error.value.translation_key == "mode_failed"
    service._device.store_slot.assert_not_called()
    service._device.disconnect.assert_not_called()


async def test_brightness_zero_is_sent(hass):
    """0 is a legitimate brightness and reaches the device."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "brightness", {CONF_DEVICE: device_slug(entry), "brightness": 0}, blocking=True
    )

    service._device.send_brightness.assert_called_once_with(value=0)


@pytest.mark.parametrize("key", ["brightness", "number", "value"])
def test_brightness_accepts_any_of_its_three_keys(key):
    """The notify path accepts all three keys, also with a value of 0."""
    service = make_mocked_service()

    service.call_mode("brightness", {key: 0})

    service._device.send_brightness.assert_called_once_with(value=0)


@pytest.mark.parametrize(
    "mode,method", [("text", "show_text"), ("visualization", "show_visualization")]
)
def test_notify_accepts_separate_color_params(mode, method):
    """The service layer has one field per color, so call_mode has to take
    them separately too - notify users get the same choice."""
    service = make_mocked_service()

    service.call_mode(mode, {
        "text": "Hi Divoom", "number": 2,
        "foreground_color": [250, 0, 0], "background_color": [0, 0, 0],
    })

    kwargs = getattr(service._device, method).call_args.kwargs
    assert kwargs["color1"] == [250, 0, 0]
    assert kwargs["color2"] == [0, 0, 0]


def test_separate_color_params_win_over_packed_color():
    service = make_mocked_service()

    service.call_mode("visualization", {
        "number": 2, "color": [[1, 1, 1], [2, 2, 2]], "background_color": [0, 0, 0],
    })

    service._device.show_visualization.assert_called_once_with(
        number=2, color1=[1, 1, 1], color2=[0, 0, 0]
    )


@pytest.mark.parametrize("time_value", ["07:30", "07:30:00"])
def test_alarm_accepts_both_time_formats(time_value):
    """The time: selector emits hh:mm:ss, existing automations use hh:mm.
    Both have to reach the device as the same two bytes."""
    device = Pixoo(mac="11:22:33:44:55:66")
    device.send_command = Mock()

    device.show_alarm(number=0, time=time_value)

    args = device.send_command.call_args.args[1]
    assert args[2:4] == [7, 30]


@pytest.mark.parametrize(
    "countdown_value,expected",
    [
        ("01:30", [1, 30]),  # mm:ss, as documented in the README
        ("00:01:30", [1, 30]),  # hh:mm:ss, as the time: selector emits it
        ("01:30:00", [30, 0]),  # the hours are dropped
        ("5:00", [5, 0]),
        ("90:00", [90, 0]),
    ],
)
def test_countdown_reads_minutes_and_seconds_from_the_end(countdown_value, expected):
    """The countdown takes mm:ss, so a three-part value is read from the
    back."""
    device = Pixoo(mac="11:22:33:44:55:66")
    device.send_command = Mock()

    device.show_countdown(value=1, countdown=countdown_value)

    args = device.send_command.call_args.args[1]
    assert args[2:4] == expected


@pytest.mark.parametrize("cls", [Pixoo, Aurabox, TimeboxMini])
@pytest.mark.parametrize(
    "written,expected",
    [
        ("07:30", [7, 30]),
        ("'7:30'", [7, 30]),
        ("7:30", [7, 30]),
        ("10:00", [10, 0]),
        ("18:00", [18, 0]),
        ("23:59", [23, 59]),
        ("1:00:00", [1, 0]),
        ("18:05:30", [18, 5]),
        ("'18:05:30'", [18, 5]),
    ],
)
def test_alarm_time_survives_yaml(cls, written, expected):
    """YAML reads an unquoted time without a leading zero as a base 60 number."""
    device = cls(mac="11:22:33:44:55:66")
    device.send_command = Mock()
    value = parse_yaml("value: " + written)["value"]
    data = SERVICE_SCHEMAS["alarm"]({"device": "x", "value": value})

    device.show_alarm(number=0, time=data["value"])
    device.show_alarm(number=0, time=value)  # the notify path has no schema

    offset = 2 if cls is Pixoo else 0
    for sent in device.send_command.call_args_list:
        assert list(sent.args[1][offset:offset + 2]) == expected


@pytest.mark.parametrize(
    "written,expected",
    [
        ("00:30", [0, 30]),
        ("5:00", [5, 0]),
        ("20:00", [20, 0]),
        ("90:00", [90, 0]),
        ("2:01:30", [1, 30]),
    ],
)
def test_countdown_survives_yaml(written, expected):
    device = Pixoo(mac="11:22:33:44:55:66")
    device.send_command = Mock()
    value = parse_yaml("value: " + written)["value"]
    data = SERVICE_SCHEMAS["countdown"]({"device": "x", "value": True, "countdown": value})

    device.show_countdown(value=True, countdown=data["countdown"])

    assert list(device.send_command.call_args.args[1][2:4]) == expected


@pytest.mark.parametrize("cls", [Pixoo, TimeboxMini])
@pytest.mark.parametrize(
    "value,expected",
    [
        ("pause", 0), ("start", 1), ("reset", 2),
        (0, 0), (1, 1), (2, 2), ("0", 0), ("1", 1), ("2", 2),
        (False, 0), (True, 1), ("false", 0), ("true", 1), ("on", 1),
    ],
)
def test_timer_values(cls, value, expected):
    device = cls(mac="11:22:33:44:55:66")
    device.send_command = Mock()
    data = SERVICE_SCHEMAS["timer"]({"device": "x", "value": value})

    device.show_timer(value=data["value"])

    assert device.send_command.call_args.args[1][1] == expected


@pytest.mark.parametrize(
    "alias,number", [("previous", -1), ("toggle", 0), ("next", 1)]
)
def test_keyboard_aliases_match_numbers(alias, number):
    """The select: field sends spoken names, the notify path and older
    automations send -1/0/1 - both have to produce the same command."""
    by_alias = Ditoo(mac="11:22:33:44:55:66")
    by_alias.send_command = Mock()
    by_number = Ditoo(mac="11:22:33:44:55:66")
    by_number.send_command = Mock()

    by_alias.send_keyboard(value=alias)
    by_number.send_keyboard(value=number)

    assert by_alias.send_command.call_args == by_number.send_command.call_args


async def test_disconnect_service_skips_the_reconnect(hass):
    """call_mode reconnects before every other mode - reconnecting first
    would make disconnect open the socket it is about to close."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "disconnect", {CONF_DEVICE: device_slug(entry)}, blocking=True
    )

    service._device.reconnect.assert_not_called()


def _weather_calls(**kwargs):
    device = Pixoo(mac="11:22:33:44:55:66")
    device.send_command = Mock()

    device.send_weather(**kwargs)

    return device.send_command.call_args_list


def _temperature_byte(calls):
    return calls[0].args[1][0]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"value": "25°C"},
        {"value": "25 °c"},
        {"value": 25, "unit": "°C"},
        {"value": "77°F"},
        {"value": 77, "unit": "°F"},
        {"value": "77°F", "unit": "°C", "extra": 77},
    ],
)
def test_weather_value_accepts_number_and_unit(kwargs):
    """The UI splits temperature into a number and an optional unit, older
    automations pack both into one string. Every spelling ends up as the same
    celsius byte, and an explicit unit wins over the string, hence 77 last."""
    expected = kwargs.pop("extra", 25)

    assert _temperature_byte(_weather_calls(**kwargs)) == expected


def test_weather_without_unit_leaves_the_device_setting_alone():
    """A bare number says nothing about celsius or fahrenheit, so "set temp
    type" must not be guessed - the device keeps whatever it is set to."""
    calls = _weather_calls(value=25)

    assert [call.args[0] for call in calls] == ["set temp"]


@pytest.mark.parametrize("device_cls", [Aurabox, TimeboxMini])
@pytest.mark.parametrize("unit,number", [("°C", 0), ("°F", 1)])
def test_temperature_unit_aliases_match_numbers(device_cls, unit, number):
    """The select: field sends °C/°F, the notify path and older automations
    send 0/1 - both show_temperature implementations have to agree."""
    by_alias = device_cls(mac="11:22:33:44:55:66")
    by_alias.send_command = Mock()
    by_number = device_cls(mac="11:22:33:44:55:66")
    by_number.send_command = Mock()

    by_alias.show_temperature(value=unit)
    by_number.show_temperature(value=number)

    assert by_alias.send_command.call_args_list == by_number.send_command.call_args_list


async def test_unsupported_mode_raises_a_translated_error(hass):
    """A mode the device cannot do must reach the UI as an error - over the
    service path a silent warning would look like success."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)
    service._device.show_radio.side_effect = DivoomUnsupportedError("Pixoo", "showing the radio")

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN, "radio", {CONF_DEVICE: device_slug(entry), "value": True}, blocking=True
        )

    assert error.value.translation_key == "mode_unsupported"
    assert error.value.translation_placeholders == {"device": "Pixoo", "mode": "radio"}


async def test_connection_loss_raises_a_translated_error(hass):
    """A raw OSError is not a HomeAssistantError, so continue_on_error cannot
    swallow it and the whole script aborts on a flaky link."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)
    service._device.show_light.side_effect = TimeoutError("Pixoo: socket not writable")

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN, "light", {CONF_DEVICE: device_slug(entry), "brightness": 50}, blocking=True
        )

    assert error.value.translation_key == "mode_failed"
    assert error.value.translation_placeholders == {"mode": "light"}


@pytest.mark.parametrize(("device_cls", "number"), [(MiniToo, 2), (Tiivoo2, 1), (FlowToo, 2)])
async def test_store_on_a_page_the_device_lacks_is_refused_as_invalid(hass, device_cls, number):
    """The schema allows 0-2 for every device, the device itself refuses a page it lacks."""
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)
    service._device.store_slot.side_effect = device_cls(mac="11:22:33:44:55:66").store_slot

    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(
            DOMAIN, "store", {CONF_DEVICE: device_slug(entry), "file": ["ha16.gif"], "number": number}, blocking=True
        )

    assert error.value.translation_key == "mode_invalid"
    assert "custom page" in error.value.translation_placeholders["error"]


def test_notify_path_continues_on_unsupported_modes():
    """notify.<device> skips unsupported modes and reports success, for
    backwards compatibility."""
    service = make_mocked_service()
    service._device.show_radio.side_effect = DivoomUnsupportedError("Pixoo", "showing the radio")

    assert service.send_message("radio", data={"value": True}) is True


def test_call_mode_drops_the_connection_on_a_send_error():
    """A send error may leave the device out of step mid-animation, so the
    connection is dropped and the next call connects afresh."""
    service = make_mocked_service()
    service._device.show_light.side_effect = TimeoutError("Pixoo: socket not writable")

    with pytest.raises(TimeoutError):
        service.call_mode("light", {})

    assert service._device.disconnect.called

    # the legacy opt-out covers unsupported modes only, not a broken link
    service._device.disconnect.reset_mock()
    with pytest.raises(TimeoutError):
        service.call_mode("light", {}, continue_on_error=True)

    assert service._device.disconnect.called


def test_call_mode_raises_without_continue_on_error():
    """The default has to be the strict one, whoever calls it - only the
    legacy notify path opts out."""
    service = make_mocked_service()
    service._device.show_radio.side_effect = DivoomUnsupportedError("Pixoo", "showing the radio")

    with pytest.raises(DivoomUnsupportedError):
        service.call_mode("radio", {"value": True})

    assert service.call_mode("radio", {"value": True}, continue_on_error=True) is True


def test_unsupported_warns_before_it_raises(caplog):
    """An unsupported mode is logged before it raises, so log based
    troubleshooting works."""
    device = Pixoo(mac="11:22:33:44:55:66")

    with pytest.raises(DivoomUnsupportedError):
        device.show_radio(True)

    assert "Pixoo: this device does not support showing the radio." in caplog.text


def test_signal_is_backpack_only():
    """Both modes send the same view number, but only the backpack has the
    traffic signal and only the others have a microphone."""
    backpack = Backpack(mac="11:22:33:44:55:66")
    backpack.send_command = Mock()
    pixoo = Pixoo(mac="11:22:33:44:55:66")
    pixoo.send_command = Mock()

    backpack.show_signal(1, color1=[1, 2, 3], color2=[4, 5, 6])
    pixoo.show_visualization(1, color1=[1, 2, 3], color2=[4, 5, 6])

    assert backpack.send_command.call_args == pixoo.send_command.call_args

    with pytest.raises(DivoomUnsupportedError):
        backpack.show_visualization(1)
    with pytest.raises(DivoomUnsupportedError):
        pixoo.show_signal(1)


@pytest.mark.parametrize("device_cls", [Aurabox, TimeboxMini])
def test_temperature_is_aurabox_and_timeboxmini_only(device_cls):
    """Only these two have a temperature channel. Other devices refuse the
    mode instead of switching the clock."""
    device = device_cls(mac="11:22:33:44:55:66")
    device.send_command = Mock()

    device.show_temperature(value="°C")

    assert device.send_command.call_args_list[0].args[0] == "set view"

    with pytest.raises(DivoomUnsupportedError):
        Pixoo(mac="11:22:33:44:55:66").show_temperature(value="°C")


def test_every_valid_mode_has_a_service():
    """A mode reachable through notify but not registered as a service would
    stay invisible in the UI without anything failing."""
    assert set(SERVICE_SCHEMAS) == set(VALID_MODES)


def test_device_examples_match_the_service_schemas():
    """The example files are the first thing users copy from, so every block
    in them has to be a call the action schema actually accepts."""
    documented = set()
    for path in sorted((COMPONENT_PATH / "devices").glob("*.txt")):
        for block in path.read_text(encoding="utf-8").split("\n\n"):
            if "action:" not in block:
                continue

            example = parse_yaml(block)
            mode = example["action"].removeprefix("{}.".format(DOMAIN))
            assert mode in SERVICE_SCHEMAS, (path.name, example["action"])

            SERVICE_SCHEMAS[mode](example["data"])
            documented.add(path.name)

    assert documented == {"{}.txt".format(option["value"]) for option in DEVICE_TYPES}


def _number_selector(field_definition):
    return field_definition.get("selector", {}).get("number")


def _range_of(validator):
    """Dig the vol.Range out of a vol.All(Coerce(...), Range(...)) chain."""
    for inner in getattr(validator, "validators", ()):
        if isinstance(inner, vol.Range):
            return inner
    return None


def _fields(definition):
    """The fields of a service description, with sections unpacked."""
    fields = {}
    for key, value in definition["fields"].items():
        if "fields" in value:
            fields.update(value["fields"])
        else:
            fields[key] = value
    return fields


SERVICES_YAML = load_yaml(str(COMPONENT_PATH / "services.yaml"))

# a payload per mode that satisfies every vol.Required, so a schema rejection
# in the bounds tests below can only come from the field under test
VALID_PARAMS = {}
for _case in DISPATCH_CASES:
    VALID_PARAMS.setdefault(_case[0], _case[1])

NUMBER_FIELDS = [
    (mode, field)
    for mode, definition in SERVICES_YAML.items()
    for field, field_definition in _fields(definition).items()
    if _number_selector(field_definition) is not None
]
NUMBER_IDS = ["{}.{}".format(mode, field) for mode, field in NUMBER_FIELDS]


@pytest.mark.parametrize("mode,field", NUMBER_FIELDS, ids=NUMBER_IDS)
def test_services_yaml_number_bounds_match_the_schema(mode, field):
    """A bound the UI enforces but the schema doesn't (or the other way
    round) lets the frontend offer values the call then rejects."""
    selector = _number_selector(_fields(SERVICES_YAML[mode])[field])
    bounds = _range_of(SERVICE_SCHEMAS[mode].schema[field])

    # weather.value is bounded on the celsius-converted value, so neither side
    # can name a limit - either both carry one and agree, or neither does
    if bounds is None:
        assert selector.get("min") is None, (mode, field)
        assert selector.get("max") is None, (mode, field)
        return

    assert selector.get("min") == bounds.min, (mode, field)
    assert selector.get("max") == bounds.max, (mode, field)


BOUNDED_NUMBER_FIELDS = [
    (mode, field) for mode, field in NUMBER_FIELDS
    if _number_selector(_fields(SERVICES_YAML[mode])[field]).get("max") is not None
]
BOUNDED_NUMBER_IDS = [
    "{}.{}".format(mode, field) for mode, field in BOUNDED_NUMBER_FIELDS
]


@pytest.mark.parametrize("mode,field", BOUNDED_NUMBER_FIELDS, ids=BOUNDED_NUMBER_IDS)
def test_number_fields_stop_at_the_protocol_limit(mode, field):
    """The schema rejects values too wide for the protocol, which to_bytes
    would otherwise raise on in the executor thread. The limit itself stays
    reachable."""
    limit = _number_selector(_fields(SERVICES_YAML[mode])[field])["max"]
    schema = SERVICE_SCHEMAS[mode]
    payload = {CONF_DEVICE: "divoom_test", **VALID_PARAMS.get(mode, {})}

    schema({**payload, field: limit})

    with pytest.raises(vol.Invalid):
        schema({**payload, field: limit + 1})


def test_selector_options_are_translated():
    """HA looks up select: options under a top-level "selector" block. A
    missing entry there shows the raw values in the UI without any error."""
    strings = json.loads((COMPONENT_PATH / "strings.json").read_text(encoding="utf-8"))

    found = 0
    for mode, definition in SERVICES_YAML.items():
        for field, field_definition in _fields(definition).items():
            selector = field_definition.get("selector", {}).get("select")
            if selector is None:
                continue

            key = selector.get("translation_key")
            if key is None:
                assert all(isinstance(option, str) for option in selector["options"])
                continue

            assert key in strings["selector"], (mode, field)
            assert set(strings["selector"][key]["options"]) == set(selector["options"])
            found += 1

    assert found


# hassfest's rule for every key in strings.json and translations/*.json
TRANSLATION_KEY = re.compile(r"^[a-z0-9]([a-z0-9_-]*[a-z0-9])?$")


def _keys(node):
    for key, value in node.items():
        yield key
        if isinstance(value, dict):
            yield from _keys(value)


def test_translation_keys_are_valid():
    """Select options become JSON keys under "selector", where hassfest only
    accepts [a-z0-9-_], so e.g. "°C" is invalid."""
    for path in [COMPONENT_PATH / "strings.json", *(COMPONENT_PATH / "translations").glob("*.json")]:
        document = json.loads(path.read_text(encoding="utf-8"))
        invalid = [key for key in _keys(document) if not TRANSLATION_KEY.match(key)]
        assert invalid == [], (path.name, invalid)


def test_every_service_field_is_a_known_notify_param():
    """Service fields go straight into call_mode's data dict, where an unknown
    name would be silently ignored."""
    notify_params = {
        value for name, value in vars(notify_module).items()
        if name.startswith("PARAM_") and isinstance(value, str)
    }

    for mode, schema in SERVICE_SCHEMAS.items():
        fields = {str(marker) for marker in schema.schema} - {CONF_DEVICE}
        assert fields <= notify_params, (mode, fields - notify_params)


def test_services_yaml_strings_and_translations_stay_in_sync():
    """services.yaml, the voluptuous schemas and the string files are
    maintained by hand and must match."""
    services_yaml = load_yaml(str(COMPONENT_PATH / "services.yaml"))
    strings = json.loads((COMPONENT_PATH / "strings.json").read_text(encoding="utf-8"))

    assert set(services_yaml) == set(SERVICE_SCHEMAS)

    for mode, definition in services_yaml.items():
        assert mode in VALID_MODES, mode

        yaml_fields = _fields(definition)
        schema_fields = {str(marker): marker for marker in SERVICE_SCHEMAS[mode].schema}
        assert set(yaml_fields) == set(schema_fields), mode

        for field, marker in schema_fields.items():
            required_in_yaml = yaml_fields[field].get("required", False)
            assert required_in_yaml == isinstance(marker, vol.Required), (mode, field)

        described = strings["services"][mode]
        assert described["name"] and described["description"]
        assert set(described["fields"]) == set(yaml_fields), mode
        for field, texts in described["fields"].items():
            assert texts["name"] and texts["description"], (mode, field)

        yaml_sections = {key for key, value in definition["fields"].items() if "fields" in value}
        assert set(described.get("sections", {})) == yaml_sections, mode
        for section, texts in described.get("sections", {}).items():
            assert texts["name"] and texts["description"], (mode, section)

    # every translation_key raised by services.py must be translatable
    assert set(strings["exceptions"]) == {
        "device_ambiguous",
        "device_not_found",
        "device_not_loaded",
        "mode_failed",
        "mode_invalid",
        "mode_unsupported",
    }

    reference = _flatten(strings)
    for path in sorted((COMPONENT_PATH / "translations").glob("*.json")):
        translation = json.loads(path.read_text(encoding="utf-8"))
        assert _flatten(translation) == reference, path.name


def _flatten(node, prefix=""):
    keys = set()
    for key, value in node.items():
        name = "{}.{}".format(prefix, key) if prefix else key
        if isinstance(value, dict):
            keys |= _flatten(value, name)
        else:
            keys.add(name)
    return keys


def test_text_stops_at_255_characters():
    """The marquee counts its characters in a byte."""
    schema = SERVICE_SCHEMAS["text"]
    schema({CONF_DEVICE: "divoom_test", "text": "x" * 255})

    with pytest.raises(vol.Invalid):
        schema({CONF_DEVICE: "divoom_test", "text": "x" * 256})


@pytest.mark.parametrize("classic", [{"font": "divoom.ttf"}, {"size": 16}, {"static": True}])
async def test_text_service_rejects_the_background_file_with_a_classic_field(hass, classic):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, "text", {CONF_DEVICE: device_slug(entry), "text": "Hi", "file": "ha16.gif", **classic}, blocking=True
        )
    service._device.show_text.assert_not_called()


async def test_text_service_rejects_bold_without_static(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, "text", {CONF_DEVICE: device_slug(entry), "text": "Hi", "bold": True}, blocking=True
        )
    service._device.show_text.assert_not_called()


async def test_text_service_takes_the_background_file_with_the_shared_fields(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    entry, service = register_device(hass)

    await hass.services.async_call(
        DOMAIN, "text",
        {CONF_DEVICE: device_slug(entry), "text": "Hi", "file": "ha16.gif", "foreground_color": [250, 0, 0], "background_color": [0, 0, 80], "time": 100, "speed": 20},
        blocking=True,
    )
    service._device.show_text.assert_called_once()


@pytest.mark.parametrize(
    ("device_types", "present"),
    [(["ditoo"], True), (["pixoomax"], True), (["aurabox"], False), (["minitoo"], False), (["minitoo", "pixoo"], True), ([], True)],
)
async def test_marquee_section_follows_the_configured_device_types(hass, aioclient_mock, device_types, present):
    """Only the devices with marquee scroll the text over a background file."""
    aioclient_mock.post(CATALOG_URL.format("GetDialType"), json={"DialTypeList": []})
    assert await async_setup_component(hass, DOMAIN, {})
    for index, device_type in enumerate(device_types):
        register_device(hass, mac="11:22:33:44:55:6{}".format(index), device_type=device_type)

    await async_refresh_service_descriptions(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    fields = (await async_get_all_descriptions(hass))[DOMAIN]["text"]["fields"]
    assert ("marquee" in fields) == present
    assert "classic" in fields
