"""Unit tests for show_text: the scrolling text of the LED editor and the choice
between it and the classic text."""
from __future__ import annotations

import logging

import pytest
from PIL import ImageFont

from custom_components.divoom.devices import divoom as divoom_module
from custom_components.divoom.devices.aurabox import Aurabox
from custom_components.divoom.devices.divoom import MARQUEE_FONT
from custom_components.divoom.devices.pixoo import Pixoo
from tests.cases import DEVICE_CLASSES

NATIVE_TYPES = {"Pixoo", "PixooMax", "Backpack", "Ditoo", "DitooMic", "Timoo", "Tivoo", "Timebox"}


def _recording_device(monkeypatch, device_cls=Pixoo):
    device = device_cls(mac="11:22:33:44:55:66")
    calls = []
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: calls.append((command, list(args or []), skipRead)) or 1)
    monkeypatch.setattr(divoom_module.time, "sleep", lambda seconds: None)
    return device, calls


def _units(text):
    return list(text.encode("utf-16-le"))


def _font_args(calls):
    return [args for command, args, _ in calls if command == "set led font"]


def test_native_text_follows_the_led_editor_devices():
    native = {cls.__name__ for cls in DEVICE_CLASSES.values() if cls.native_text}
    assert native == NATIVE_TYPES


def test_glyph_is_packed_as_columns_with_bit_0_at_the_top():
    glyph = Pixoo(mac="11:22:33:44:55:66").process_glyph("A", ImageFont.truetype(MARQUEE_FONT, 16))
    columns = [glyph[i] | glyph[i + 1] << 8 for i in range(0, 32, 2)]
    assert columns == [0x1ffc, 0x0204, 0x0204, 0x1ff8] + [0] * 12


def test_space_is_an_empty_glyph():
    glyph = Pixoo(mac="11:22:33:44:55:66").process_glyph(" ", ImageFont.truetype(MARQUEE_FONT, 16))
    assert glyph == [0] * 32


def test_marquee_sends_the_led_editor_sequence(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("Hi", None, color2=[0x10, 0x20, 0x30])

    fnt = ImageFont.truetype(MARQUEE_FONT, 16)
    glyphs = _units("H") + device.process_glyph("H", fnt) + _units("i") + device.process_glyph("i", fnt)
    frame = [0xaa, 42, 0x00, 0x43, 0x00, 0x00, 0x01, 0x10, 0x20, 0x30] + [0] * 32
    assert calls == [
        ("set movie play", [0x01], True),
        ("set led font", [2, 0, 2] + glyphs, True),
        ("set led word", [0x01, 2] + _units("Hi"), True),
        ("set led word", [0x00, 15], True),
        ("set movie frame", [0x00, 0x00, 42, 0x00] + frame, True),
    ]


@pytest.mark.parametrize(("count", "packets"), [
    (1, [(0, 1)]), (5, [(0, 5), (5, 0)]), (7, [(0, 5), (5, 2)]), (10, [(0, 5), (5, 5), (10, 0)])])
def test_glyphs_go_in_packets_of_five(monkeypatch, count, packets):
    device, calls = _recording_device(monkeypatch)
    device.show_text("x" * count, None)

    font_args = _font_args(calls)
    assert [(args[1], args[2]) for args in font_args] == packets
    assert all(args[0] == count and len(args) == 3 + 34 * args[2] for args in font_args)


def test_marquee_pauses_after_glyphs_and_text_unless_senddelay_is_longer(monkeypatch):
    device, _ = _recording_device(monkeypatch)
    pauses = []
    monkeypatch.setattr(divoom_module.time, "sleep", pauses.append)
    device.show_text("x" * 7, None)
    assert pauses == [0.04] * 3

    pauses.clear()
    device.senddelay = 0.05
    device.show_text("x" * 7, None)
    assert pauses == []


def test_marquee_sends_the_speed(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("Hi", None, speed=30)
    assert ("set led word", [0x00, 30], True) in calls


def test_marquee_replaces_chars_beyond_one_utf16_unit(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("a\U0001F600b", None)
    assert ("set led word", [0x01, 3] + _units("a b"), True) in calls


def test_text_is_cut_to_255_chars(monkeypatch, caplog):
    device, calls = _recording_device(monkeypatch)
    with caplog.at_level(logging.WARNING):
        device.show_text("x" * 300, None)
    assert ("set led word", [0x01, 255] + _units("x" * 255), True) in calls
    assert "keeping 255" in caplog.text


@pytest.mark.parametrize("classic", [{"size": 12}, {"color1": [255, 255, 255]}, {"font": MARQUEE_FONT}])
def test_classic_fields_select_the_classic_text(monkeypatch, classic):
    device, calls = _recording_device(monkeypatch)
    font = classic.pop("font", None)
    device.show_text("Hi", font, **classic)
    assert {command for command, _, _ in calls} <= {"set image", "set animation frame"}


def test_devices_without_led_editor_take_the_classic_text(monkeypatch):
    device, calls = _recording_device(monkeypatch, Aurabox)
    device.show_text("Hi", None)
    assert {command for command, _, _ in calls} <= {"set image", "set animation frame"}


@pytest.mark.parametrize("device_cls", [ # the others pack the time into 100ms steps
    cls for cls in DEVICE_CLASSES.values() if cls.native_text], ids=lambda cls: cls.__name__)
def test_classic_speed_sets_the_frame_time(device_cls):
    device = device_cls(mac="11:22:33:44:55:66")
    for text in ("Hi", "Hello Home Assistant"): # the longer text scrolls in bigger steps
        default = _frame_times(device.process_text(text, None))
        slower = _frame_times(device.process_text(text, None, speed=10))
        assert [time * 2 for time in default] == slower
        assert _frame_times(device.process_text(text, None, time=80, speed=10)) == [80] * len(default)


def _frame_times(encoded):
    frames, _ = encoded
    flags = 2 if frames[0][0][5] == 0x05 else 0 # the Pixoo-Max starts with two flag frames
    return [payload[3] | payload[4] << 8 for payload, _ in frames[flags:]]
