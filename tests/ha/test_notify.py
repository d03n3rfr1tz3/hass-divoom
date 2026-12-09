"""HA integration tests for notify.py: service setup via async_get_service and
send_message's mode dispatch. The dispatch tests use a Mock() as device and assert
which show_*/send_* call reaches it.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from unittest.mock import Mock, call

import pytest

from homeassistant.components.notify import ATTR_DATA

from custom_components.divoom.const import CONF_ADAPTER, CONF_DEVICE_TYPE, CONF_MEDIA_DIR, CONF_SEND_DELAY, DOMAIN
from custom_components.divoom.notify import (
    PARAM_COLOR,
    PARAM_FILE,
    PARAM_FONT,
    PARAM_MODE,
    PARAM_NUMBER,
    PARAM_RAW,
    PARAM_TEXT,
    PARAM_TIME,
    PARAM_VALUE,
    PARAM_WEATHER,
    DivoomNotificationService,
    async_get_service,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_PORT


def make_mocked_service(media_directory="pixelart", font_directory="fonts"):
    """A DivoomNotificationService with a Mock() in place of a real device,
    bypassing __init__, which would create a socket-backed one."""
    service = DivoomNotificationService.__new__(DivoomNotificationService)
    service._device = Mock()
    service._media_directory = media_directory
    service._font_directory = font_directory
    service._lock = threading.RLock()
    return service


@pytest.mark.parametrize(
    ("device_type", "class_name"),
    [("pixoo", "Pixoo"), ("minitoo", "MiniToo"), ("tiivoo2", "Tiivoo2"), ("flowtoo", "FlowToo")],
)
async def test_async_get_service_registers_and_picks_device_class(
    hass, _patched_device_connect, device_type, class_name
):
    """Service setup wires up the right device class for device_type,
    registers the service under its MAC in hass.data and connects in the
    background. connect() itself is patched out by the conftest fixture."""
    service = await async_get_service(
        hass,
        {
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: device_type,
            CONF_MEDIA_DIR: "pixelart",
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert type(service._device).__name__ == class_name
    assert hass.data[DOMAIN]["loaded"]["11:22:33:44:55:66"] is service
    _patched_device_connect.assert_called_once_with()


@pytest.mark.parametrize(
    ("adapter_config", "expected_adapter"),
    [({CONF_ADAPTER: "AA:BB:CC:DD:EE:FF"}, "AA:BB:CC:DD:EE:FF"), ({}, None)],
)
async def test_async_get_service_passes_the_adapter_to_the_device(
    hass, _patched_device_connect, adapter_config, expected_adapter
):
    """The configured adapter reaches the device. Entries without the key get
    no adapter."""
    service = await async_get_service(
        hass,
        {
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoo",
            CONF_MEDIA_DIR: "pixelart",
            **adapter_config,
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert service._device.adapter == expected_adapter


async def test_async_get_service_replaces_a_previous_instance(hass, _patched_device_connect):
    """A reload disconnects the previous instance, as the device accepts only
    a single connection."""
    config = {
        CONF_MAC: "11:22:33:44:55:66",
        CONF_PORT: 1,
        CONF_DEVICE_TYPE: "pixoo",
        CONF_MEDIA_DIR: "pixelart",
    }
    first = await async_get_service(hass, dict(config))
    await hass.async_block_till_done(wait_background_tasks=True)
    first.disconnect = Mock()

    second = await async_get_service(hass, dict(config))
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.data[DOMAIN]["loaded"]["11:22:33:44:55:66"] is second
    first.disconnect.assert_called_once_with()


async def test_async_get_service_invalid_device_type_logs_device_type(hass, caplog):
    """The error names the unknown device_type."""
    caplog.set_level(logging.ERROR)
    service = await async_get_service(
        hass,
        {
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "not-a-real-device-type",
            CONF_MEDIA_DIR: "pixelart",
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert service._device is None
    assert "not-a-real-device-type" in caplog.text


def test_del_and_exit_are_noop_when_device_is_none():
    """__del__/__exit__ cope with _device being None, as __init__ leaves it
    for an unknown device_type."""
    service = DivoomNotificationService.__new__(DivoomNotificationService)
    service._device = None

    service.__del__()
    service.__exit__(None, None, None)


def test_send_message_text_mode_splits_color_and_calls_show_text():
    service = make_mocked_service()

    result = service.send_message(
        data={
            PARAM_MODE: "text",
            PARAM_TEXT: "hello",
            PARAM_COLOR: [[255, 0, 0], [0, 255, 0]],
        }
    )

    assert result is True
    service._device.show_text.assert_called_once_with(
        "hello", None, size=None, time=None, color1=[255, 0, 0], color2=[0, 255, 0], speed=None, file=None
    )


def test_send_message_visualization_mode_splits_color_and_calls_show_visualization():
    service = make_mocked_service()

    result = service.send_message(
        data={
            PARAM_MODE: "visualization",
            PARAM_NUMBER: 3,
            PARAM_COLOR: [[1, 2, 3]],
        }
    )

    assert result is True
    service._device.show_visualization.assert_called_once_with(
        number=3, color1=[1, 2, 3], color2=None
    )


@pytest.mark.parametrize(
    ("weather_value", "expected_weathernum"),
    [
        ("rainy", 6),
        ("unknown-condition", None),
        (2.6, 3),
        (7, 7),
    ],
)
def test_send_message_weather_mode_converts_weather_value(
    weather_value, expected_weathernum
):
    service = make_mocked_service()

    result = service.send_message(
        data={PARAM_MODE: "weather", PARAM_VALUE: "22°C", PARAM_WEATHER: weather_value}
    )

    assert result is True
    service._device.send_weather.assert_called_once_with(
        value="22°C", weather=expected_weathernum, unit=None
    )


def test_send_message_image_mode_joins_media_directory_and_calls_show_image():
    service = make_mocked_service()

    result = service.send_message(
        data={PARAM_MODE: "image", PARAM_FILE: "smiley32.gif", PARAM_TIME: 5}
    )

    assert result is True
    service._device.show_image.assert_called_once_with(
        os.path.join("pixelart", "smiley32.gif"), time=5
    )


def test_send_message_image_mode_without_file_logs_and_returns_false():
    service = make_mocked_service(media_directory="/media/pixelart")

    result = service.send_message(data={PARAM_MODE: "image"})

    assert result is False
    service._device.show_image.assert_not_called()


def test_send_message_image_mode_rejects_path_traversal():
    """A filename cannot walk out of the media directory."""
    service = make_mocked_service(media_directory="/media/pixelart")

    result = service.send_message(
        data={PARAM_MODE: "image", PARAM_FILE: "../../../etc/passwd"}
    )

    assert result is False
    service._device.show_image.assert_not_called()


def test_send_message_text_mode_without_font_still_calls_show_text():
    """font is optional, so a missing PARAM_FONT is no traversal rejection."""
    service = make_mocked_service()

    result = service.send_message(data={PARAM_MODE: "text", PARAM_TEXT: "hello"})

    assert result is True
    service._device.show_text.assert_called_once_with(
        "hello", None, size=None, time=None, color1=None, color2=None, speed=None, file=None
    )


def test_send_message_text_mode_rejects_font_path_traversal():
    service = make_mocked_service(font_directory="/opt/divoom/fonts")

    result = service.send_message(
        data={PARAM_MODE: "text", PARAM_TEXT: "hello", PARAM_FONT: "../../../etc/passwd"}
    )

    assert result is False
    service._device.show_text.assert_not_called()


def test_send_message_raw_mode_without_raw_logs_and_returns_false():
    service = make_mocked_service()

    result = service.send_message(data={PARAM_MODE: "raw"})

    assert result is False
    service._device.send_command.assert_not_called()


def test_send_message_connect_mode_does_not_reconnect_first():
    service = make_mocked_service()

    result = service.send_message(data={PARAM_MODE: "connect"})

    assert result is True
    service._device.connect.assert_called_once_with()
    service._device.reconnect.assert_not_called()


def test_send_message_disconnect_mode_does_not_reconnect_first():
    service = make_mocked_service()

    result = service.send_message(data={PARAM_MODE: "disconnect"})

    assert result is True
    service._device.disconnect.assert_called_once_with()
    service._device.reconnect.assert_not_called()


def test_send_message_other_modes_reconnect_first():
    service = make_mocked_service()

    service.send_message(data={PARAM_MODE: "on"})

    service._device.reconnect.assert_called_once_with(skipPing=False)
    service._device.send_on.assert_called_once_with()


def test_call_mode_stops_when_reconnect_gives_up():
    """Once reconnect() gives up, the mode is not sent and the call fails."""
    service = make_mocked_service()
    service._device.reconnect.return_value = False

    result = service.call_mode("clock", {})

    assert result is False
    service._device.show_clock.assert_not_called()


def test_send_message_invalid_mode_logs_and_returns_false():
    service = make_mocked_service()

    result = service.send_message(data={PARAM_MODE: "not-a-real-mode"})

    assert result is False
    # unknown modes still stop the background and reconnect first, but reach no show_*/send_* call
    assert service._device.mock_calls == [call.stop_background(), call.reconnect(skipPing=False)]


def test_disconnect_after_releases_under_lock_even_when_reconnect_fails():
    service = make_mocked_service()
    service._device.reconnect.return_value = False
    lock_at_disconnect = []
    service._device.disconnect.side_effect = lambda: lock_at_disconnect.append(service._lock.locked())
    assert service.call_mode("on", {"disconnect_after": True}) is False
    assert lock_at_disconnect == [True]


def test_disconnect_after_rejects_a_streamed_text_background(tmp_path):
    from tests.support import solid_gif

    service = make_mocked_service(media_directory=tmp_path)
    solid_gif(tmp_path / "animated.gif", 2)
    with pytest.raises(ValueError, match="animated text background"):
        service.call_mode("text", {"text": "Hi", "file": "animated.gif", "disconnect_after": True})
    service._device.show_text.assert_not_called()


def test_brightness_with_disconnect_after_preserves_an_active_stream():
    service = make_mocked_service()
    service._device.background = threading.Event()
    data = {"brightness": 50, "disconnect_after": True}
    with pytest.raises(ValueError, match="animated text background"):
        service.call_mode("brightness", data)
    service._device.disconnect.assert_not_called()
    service._device.background = None
    assert service.call_mode("brightness", data) is True
    service._device.disconnect.assert_called_once_with()


def test_send_message_empty_message_and_no_data_returns_false():
    service = make_mocked_service()

    result = service.send_message()

    assert result is False
    assert service._device.mock_calls == []


def test_send_message_serializes_concurrent_calls_to_same_device():
    """HA runs each service call in its own executor thread, so self._lock
    serializes calls to the same device."""
    service = make_mocked_service()
    active = 0
    max_active = 0
    state_lock = threading.Lock()
    first_call_entered = threading.Event()
    release_first_call = threading.Event()

    def reconnect(skipPing=False):
        nonlocal active, max_active
        with state_lock:
            active += 1
            max_active = max(max_active, active)
        first_call_entered.set()
        release_first_call.wait(timeout=2)
        with state_lock:
            active -= 1
        return True

    service._device.reconnect.side_effect = reconnect

    thread1 = threading.Thread(
        target=lambda: service.send_message(data={PARAM_MODE: "on"})
    )
    second_call_done = threading.Event()
    thread2 = threading.Thread(
        target=lambda: (
            service.send_message(data={PARAM_MODE: "on"}),
            second_call_done.set(),
        )
    )

    thread1.start()
    try:
        assert first_call_entered.wait(timeout=2)
        thread2.start()

        time.sleep(0.1)
        assert not second_call_done.is_set()
    finally:
        release_first_call.set()
        thread1.join(timeout=2)
        if thread2.is_alive():
            thread2.join(timeout=2)

    assert max_active == 1
    assert service._device.send_on.call_count == 2


def test_send_message_different_devices_do_not_block_each_other():
    """The lock is per instance, so calls to different devices run in parallel."""
    service_a = make_mocked_service()
    service_b = make_mocked_service()

    a_entered = threading.Event()
    release_a = threading.Event()

    def reconnect_a(skipPing=False):
        a_entered.set()
        release_a.wait(timeout=2)
        return True

    service_a._device.reconnect.side_effect = reconnect_a

    thread_a = threading.Thread(
        target=lambda: service_a.send_message(data={PARAM_MODE: "on"})
    )
    thread_a.start()
    try:
        assert a_entered.wait(timeout=2)

        # service_b completes while service_a still blocks in its reconnect()
        result_b = service_b.send_message(data={PARAM_MODE: "on"})
        assert result_b is True
        service_b._device.send_on.assert_called_once_with()
    finally:
        release_a.set()
        thread_a.join(timeout=2)


@pytest.mark.parametrize(
    ("device_type", "send_delay", "expected"),
    [("pixoo", None, 0), ("minitoo", None, 0.015), ("pixoomax", 80, 0.08), ("minitoo", 0, 0)],
)
def test_send_delay_overrides_the_device_default(device_type, send_delay, expected):
    """A configured send delay in ms replaces the device default, without one
    the class value stays."""
    service = DivoomNotificationService(
        None, "10.0.0.5", "11:22:33:44:55:66", 1, device_type, "pixelart", "fonts", False, send_delay
    )

    assert service._device.senddelay == pytest.approx(expected)


async def test_async_get_service_passes_the_send_delay(hass, _patched_device_connect):
    service = await async_get_service(
        hass,
        {
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoomax",
            CONF_MEDIA_DIR: "pixelart",
            CONF_SEND_DELAY: 80,
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert service._device.senddelay == pytest.approx(0.08)


def test_connect_and_disconnect_survive_an_unknown_device_type(caplog):
    """An unknown device_type is logged, and connect()/disconnect() then do
    nothing instead of raising."""
    with caplog.at_level(logging.ERROR):
        service = DivoomNotificationService(
            None, None, "11:22:33:44:55:66", 1, "nonexistent", "pixelart", "fonts", False
        )

    assert service._device is None
    assert "does not exist" in caplog.text

    service.connect()
    service.disconnect()


def test_send_message_text_mode_rejects_a_background_file_outside_the_media_directory():
    service = make_mocked_service(media_directory="/media/pixelart")

    result = service.send_message(data={PARAM_MODE: "text", PARAM_TEXT: "hello", PARAM_FILE: "../../../etc/passwd"})

    assert result is False
    service._device.show_text.assert_not_called()


@pytest.mark.parametrize(("data", "stops"), [({PARAM_MODE: "brightness", "brightness": 50}, False), ({PARAM_MODE: "image", PARAM_FILE: "ha16.gif"}, True)])
def test_every_mode_but_brightness_stops_the_background_first(data, stops):
    service = make_mocked_service()

    assert service.send_message(data=data) is True
    assert (service._device.mock_calls[0] == call.stop_background()) == stops
    assert (call.stop_background() in service._device.mock_calls) == stops


def test_the_device_streams_under_the_lock_of_the_service():
    service = DivoomNotificationService(None, "10.0.0.5", "11:22:33:44:55:66", 1, "pixoo", "pixelart", "fonts", False)

    assert service._device.lock is service._lock
