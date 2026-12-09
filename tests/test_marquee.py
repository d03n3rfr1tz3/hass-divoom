"""Unit tests for show_text: the marquee of the LED editor and the choice
between it and the classic text."""
from __future__ import annotations

import logging
import threading
from types import SimpleNamespace

import pytest
from PIL import Image, ImageFont

from custom_components.divoom.devices import divoom as divoom_module
from custom_components.divoom.devices.aurabox import Aurabox
from custom_components.divoom.devices.divoom import MARQUEE_FONT
from custom_components.divoom.devices.minitoo import MiniToo
from custom_components.divoom.devices.pixoo import Pixoo
from custom_components.divoom.devices.pixoomax import PixooMax
from tests.cases import DEVICE_CLASSES
from tests.support import solid_color, solid_gif

MARQUEE_TYPES = {"Pixoo", "PixooMax", "Backpack", "Ditoo", "DitooMic", "Timoo", "Tivoo", "Timebox"}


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
    return [args for command, args, _ in calls if command == "set marquee font"]


def test_marquee_follows_the_led_editor_devices():
    marquee = {cls.__name__ for cls in DEVICE_CLASSES.values() if cls.marquee}
    assert marquee == MARQUEE_TYPES


def test_glyph_is_packed_as_columns_with_bit_0_at_the_top():
    glyph = Pixoo(mac="11:22:33:44:55:66").process_glyph("A", ImageFont.truetype(MARQUEE_FONT, 16))
    columns = [glyph[i] | glyph[i + 1] << 8 for i in range(0, 32, 2)]
    assert columns == [0x1ffc, 0x0204, 0x0204, 0x1ff8] + [0] * 12


def test_space_is_an_empty_glyph():
    glyph = Pixoo(mac="11:22:33:44:55:66").process_glyph(" ", ImageFont.truetype(MARQUEE_FONT, 16))
    assert glyph == [0] * 32


def _marquee_frame(backgrounds, text=None, pixels=None):
    """Frame 0 with 256 colors: the backgrounds from 0, the text over index i at i + 127."""
    over = [text or [0xff - value for value in background] for background in backgrounds]
    padding = 127 - len(backgrounds)
    palette = backgrounds + [[0, 0, 0]] * padding + over + [text or [0xff] * 3] * (padding + 2)
    return [0xaa, 0x07, 0x04, 0x43, 0x00, 0x00, 0x00] + sum(palette, []) + (pixels or [0] * 256)


def _pixel_frame(pixels=None):
    """A frame without colors, keeping those of frame 0."""
    return [0xaa, 0x07, 0x01, 0x43, 0x00, 0x01, 0x00] + (pixels or [0] * 256)


def test_marquee_sends_the_led_editor_sequence(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("Hi", None, color2=[0x10, 0x20, 0x30])

    fnt = ImageFont.truetype(MARQUEE_FONT, 16)
    glyphs = _units("H") + device.process_glyph("H", fnt) + _units("i") + device.process_glyph("i", fnt)
    frame = _marquee_frame([[0x10, 0x20, 0x30]])
    assert len(frame) == 0x407 and len(_pixel_frame()) == 0x107
    assert calls == [
        ("set marquee", [0x01], True),
        ("set marquee text", [0x00, 15], True),
        ("set marquee frame", [0x00, 0x00, 0x07, 0x04] + frame, True),
        ("set marquee font", [2, 0, 2] + glyphs, True),
        ("set marquee text", [0x01, 2] + _units("Hi"), True),
        ("set marquee frame", [0x01, 0x00, 0x07, 0x01] + _pixel_frame(), True), # the text shows from a frame without colors on
    ]


def test_marquee_text_takes_color1(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("Hi", None, color1=[250, 0, 0])
    assert _background_frames(calls)[0] == [0x00, 0x00, 0x07, 0x04] + _marquee_frame([[0, 0, 0]], [250, 0, 0])


def test_marquee_palette_puts_the_text_color_over_every_background_index():
    pixels, palette = Pixoo(mac="11:22:33:44:55:66").marquee_palette([([0, 1], [[1, 2, 3], [4, 5, 6]])], [9, 9, 9])
    assert pixels == [[0, 1]]
    assert palette == [[1, 2, 3], [4, 5, 6]] + [[0, 0, 0]] * 125 + [[9, 9, 9]] * 129


def test_marquee_palette_inverts_each_background_color_without_text_color():
    colors = [[index, 2 * index, 255 - index] for index in range(127)]
    _, palette = Pixoo(mac="11:22:33:44:55:66").marquee_palette([(list(range(127)), colors)])
    assert palette[:127] == colors
    assert palette[127:254] == [[255 - r, 255 - g, 255 - b] for r, g, b in colors]
    assert palette[254:] == [palette[253]] * 2


def test_marquee_palette_is_shared_by_all_frames():
    pixels, palette = Pixoo(mac="11:22:33:44:55:66").marquee_palette(
        [([0, 1], [[1, 1, 1], [2, 2, 2]]), ([0, 1], [[3, 3, 3], [1, 1, 1]])])
    assert pixels == [[0, 1], [2, 0]]
    assert palette[:3] == [[1, 1, 1], [2, 2, 2], [3, 3, 3]]


def test_marquee_palette_quantizes_more_than_127_colors_over_all_frames():
    colors = [[index, 0, 0] for index in range(200)]
    frames = [(list(range(100)), colors[:100]), (list(range(100)), colors[100:])]
    pixels, palette = Pixoo(mac="11:22:33:44:55:66").marquee_palette(frames, [0, 0, 255])
    assert len(palette) == 256 and palette[127:] == [[0, 0, 255]] * 129
    assert all(pixel < 127 for frame in pixels for pixel in frame)
    assert all(abs(palette[pixel][0] - original) <= 2 and palette[pixel][1:] == [0, 0]
        for original, pixel in enumerate(pixels[0] + pixels[1]))


@pytest.mark.parametrize(("count", "packets"), [
    (1, [(0, 1)]), (5, [(0, 5), (5, 0)]), (7, [(0, 5), (5, 2)]), (10, [(0, 5), (5, 5), (10, 0)])])
def test_glyphs_go_in_packets_of_five(monkeypatch, count, packets):
    device, calls = _recording_device(monkeypatch)
    device.show_text("x" * count, None)

    font_args = _font_args(calls)
    assert [(args[1], args[2]) for args in font_args] == packets
    assert all(args[0] == count and len(args) == 3 + 34 * args[2] for args in font_args)


def test_marquee_sends_the_speed(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("Hi", None, speed=30)
    assert ("set marquee text", [0x00, 30], True) in calls


def test_marquee_replaces_chars_beyond_one_utf16_unit(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.show_text("a\U0001F600b", None)
    assert ("set marquee text", [0x01, 3] + _units("a b"), True) in calls


def test_text_is_cut_to_255_chars(monkeypatch, caplog):
    device, calls = _recording_device(monkeypatch)
    with caplog.at_level(logging.WARNING):
        device.show_text("x" * 300, None)
    assert ("set marquee text", [0x01, 255] + _units("x" * 255), True) in calls
    assert "keeping 255" in caplog.text


@pytest.mark.parametrize("classic", [{"size": 12}, {"font": MARQUEE_FONT}])
def test_classic_fields_select_the_classic_text(monkeypatch, classic):
    device, calls = _recording_device(monkeypatch)
    font = classic.pop("font", None)
    device.show_text("Hi", font, **classic)
    assert {command for command, _, _ in calls} <= {"set image", "set animation frame"}


@pytest.mark.parametrize(("color1", "color2", "text"), [
    (None, None, [255, 255, 255]), (None, [255, 0, 0], [0, 255, 255]), ([250, 0, 0], [255, 0, 0], [250, 0, 0])])
def test_classic_text_color_defaults_to_the_inverted_background(monkeypatch, color1, color2, text):
    device = Pixoo(mac="11:22:33:44:55:66")
    colors = []
    convert = device.convert_color
    monkeypatch.setattr(device, "convert_color", lambda color: colors.append(list(color)) or convert(color))
    device.process_text("Hi", None, color1=color1, color2=color2)
    assert text in colors


@pytest.mark.parametrize(("color2", "text"), [(None, (255, 255, 255)), ([255, 0, 0], (0, 255, 255))])
def test_divoom128_text_color_defaults_to_the_inverted_background(monkeypatch, color2, text):
    device = MiniToo(mac="11:22:33:44:55:66")
    images = []
    monkeypatch.setattr(device, "send_media", lambda frames, speed: images.extend(frames) or 1)
    device.show_text("Hi", None, color2=color2)
    assert text in {color for _, color in images[0].getcolors(1 << 16)}


def test_devices_without_led_editor_take_the_classic_text(monkeypatch):
    device, calls = _recording_device(monkeypatch, Aurabox)
    device.show_text("Hi", None)
    assert {command for command, _, _ in calls} <= {"set image", "set animation frame"}


@pytest.mark.parametrize("device_cls", [ # the others pack the time into 100ms steps
    cls for cls in DEVICE_CLASSES.values() if cls.marquee], ids=lambda cls: cls.__name__)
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


class _Threads:
    """Records the threads show_marquee starts, without running them."""
    def __init__(self, monkeypatch):
        self.started = []
        threads = self
        class Thread:
            def __init__(self, target, args, name, daemon):
                self.target, self.args, self.daemon = target, args, daemon
            def start(self):
                threads.started.append(self)
        monkeypatch.setattr(divoom_module, "threading", SimpleNamespace(Thread=Thread, Event=threading.Event))


def _background_frames(calls):
    return [args for command, args, _ in calls if command == "set marquee frame"]


@pytest.mark.parametrize("device_cls", [Pixoo, PixooMax])
def test_background_file_shows_its_first_frame_in_16x16(monkeypatch, tmp_path, device_cls):
    device, calls = _recording_device(monkeypatch, device_cls)
    threads = _Threads(monkeypatch)
    device.show_text("Hi", None, file=solid_gif(str(tmp_path / "bg.gif"), 3, size=32))

    assert _background_frames(calls) == [[0x00, 0x00, 0x07, 0x04] + _marquee_frame([list(solid_color(index)) for index in range(3)])]
    stop, frames = threads.started[0].args
    assert threads.started[0].daemon and device.background is stop
    assert [(frame, delay) for frame, delay in frames] == [(_pixel_frame([index] * 256), 0.1) for index in range(3)]


@pytest.mark.parametrize(("time", "duration", "delay"), [(None, 100, 0.1), (200, 100, 0.2), (30, 100, 0.06), (None, 20, 0.06)])
def test_background_takes_time_over_the_gif_timing_with_at_least_60ms(monkeypatch, tmp_path, time, duration, delay):
    device, _ = _recording_device(monkeypatch)
    threads = _Threads(monkeypatch)
    device.show_text("Hi", None, time=time, file=solid_gif(str(tmp_path / "bg.gif"), 2, duration=duration))
    _, frames = threads.started[0].args
    assert [frame_delay for _, frame_delay in frames] == [delay, delay]


def test_static_background_file_sends_frame_1_and_does_not_stream(monkeypatch, tmp_path):
    device, calls = _recording_device(monkeypatch)
    threads = _Threads(monkeypatch)
    path = str(tmp_path / "bg.png")
    Image.new("RGB", (16, 16), solid_color(5)).save(path)
    device.show_text("Hi", None, file=path)

    assert _background_frames(calls) == [[0x00, 0x00, 0x07, 0x04] + _marquee_frame([list(solid_color(5))]),
                                         [0x01, 0x00, 0x07, 0x01] + _pixel_frame()]
    assert threads.started == [] and device.background is None


class _Stop:
    """A stop event that lets the stream run for a number of waits."""
    def __init__(self, waits, set_after_wait=False):
        self.waits, self.delays, self.set_after_wait = waits, [], set_after_wait
    def wait(self, delay):
        self.delays.append(delay)
        return len(self.delays) > self.waits
    def is_set(self):
        return self.set_after_wait


def test_stream_sends_the_frames_in_turn_after_the_time_of_the_one_before(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    stop = _Stop(3)
    device.stream_background(stop, [([0xaa, 1], 0.1), ([0xaa, 2], 0.2)])

    assert stop.delays == [0.1, 0.2, 0.1, 0.2]
    assert _background_frames(calls) == [[1, 0, 2, 0, 0xaa, 2], [2, 0, 2, 0, 0xaa, 1], [3, 0, 2, 0, 0xaa, 2]]


def test_stream_sends_nothing_once_stopped_while_waiting_for_the_lock(monkeypatch):
    device, calls = _recording_device(monkeypatch)
    device.stream_background(_Stop(1, set_after_wait=True), [([0xaa, 1], 0.1), ([0xaa, 2], 0.1)])
    assert calls == []


def test_stream_ends_when_a_frame_is_not_sent(monkeypatch, caplog):
    device, _ = _recording_device(monkeypatch)
    monkeypatch.setattr(device, "send_command", lambda *args, **kwargs: 0)
    stop = _Stop(5)
    device.background = stop
    with caplog.at_level(logging.WARNING):
        device.stream_background(stop, [([0xaa, 1], 0.1), ([0xaa, 2], 0.1)])
    assert len(stop.delays) == 1
    assert device.background is None
    assert "background stopped" in caplog.text


def test_stream_runs_until_stop_background(monkeypatch, tmp_path):
    device, calls = _recording_device(monkeypatch)
    sent = []
    monkeypatch.setattr(device, "send_background_frame", lambda index, frame: sent.append(index) or (len(sent) < 3 or device.stop_background()))
    device.show_text("Hi", None, time=60, file=solid_gif(str(tmp_path / "bg.gif"), 2))

    stream = next(thread for thread in threading.enumerate() if thread.name.startswith("divoom background"))
    stream.join(5)
    assert not stream.is_alive()
    assert sent == [0, 1, 2] and device.background is None


@pytest.mark.parametrize("stop", ["disconnect", "show_marquee"])
def test_disconnect_and_a_new_marquee_stop_the_background(monkeypatch, tmp_path, stop):
    device, _ = _recording_device(monkeypatch)
    _Threads(monkeypatch)
    device.show_text("Hi", None, file=solid_gif(str(tmp_path / "bg.gif"), 2))
    background = device.background

    device.disconnect() if stop == "disconnect" else device.show_marquee("Ho")
    assert background.is_set() and device.background is None


@pytest.mark.parametrize(("device_cls", "classic"), [(Pixoo, {"size": 16}), (Aurabox, {})])
def test_classic_text_ignores_the_background_file(monkeypatch, tmp_path, caplog, device_cls, classic):
    device, calls = _recording_device(monkeypatch, device_cls)
    with caplog.at_level(logging.WARNING):
        device.show_text("Hi", None, file=solid_gif(str(tmp_path / "bg.gif"), 2), **classic)
    assert {command for command, _, _ in calls} <= {"set image", "set animation frame"}
    assert "ignoring it" in caplog.text


def test_divoom128_text_ignores_the_background_file(monkeypatch, caplog):
    device = MiniToo(mac="11:22:33:44:55:66")
    monkeypatch.setattr(device, "send_media", lambda frames, speed: 1)
    with caplog.at_level(logging.WARNING):
        assert device.show_text("Hi", None, file="bg.gif")
    assert "ignoring it" in caplog.text
