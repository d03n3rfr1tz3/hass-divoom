"""Unit tests for the static text: the built-in pixel font, its layout and the
frames it sends."""
from __future__ import annotations

import os

import pytest

from custom_components.divoom.devices import divoom as divoom_module
from custom_components.divoom.devices import pixelfont
from custom_components.divoom.devices.aurabox import Aurabox
from custom_components.divoom.devices.divoom import MARQUEE_FONT
from custom_components.divoom.devices.pixoo import Pixoo
from custom_components.divoom.devices.pixoomax import PixooMax
from custom_components.divoom.devices.timebox import Timebox

WHITE, BLACK = [255, 255, 255], [0, 0, 0]


def _rows(img):
    return ["".join("#" if img.getpixel((x, y)) != (0, 0, 0) else "." for x in range(img.width)) for y in range(img.height)]


def _recording_device(monkeypatch, device_cls):
    device = device_cls(mac="11:22:33:44:55:66")
    calls = []
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: calls.append((command, list(args or []), skipRead)) or 1)
    monkeypatch.setattr(divoom_module.time, "sleep", lambda seconds: None)
    return device, calls


def test_scale_one_draws_the_font_pixels_centered():
    rows = _rows(pixelfont.render("45.0", 16, WHITE, BLACK))
    assert rows[5:10] == [
        ".#.#.###...###..",
        ".#.#.#.....#.#..",
        ".###.###...#.#..",
        "...#...#...#.#..",
        "...#.###.#.###..",
    ]
    assert set("".join(rows[:5] + rows[10:])) == {"."}


def test_text_grows_to_fill_bigger_screens():
    assert pixelfont.layout("45.0", 16)[0] == 1
    assert pixelfont.layout("45.0", 32)[0] == 3
    assert pixelfont.layout("OK", 16)[0] == 2
    assert pixelfont.layout("OK", 128)[0] == 25


@pytest.mark.parametrize("size", [10, 11, 16, 32, 128])
def test_thin_strokes_stay_one_pixel_wide(size):
    rows = _rows(pixelfont.render("H", size, WHITE, BLACK))
    middle = [row for row in rows if row.count("#") > 2][0]
    assert all(row.count("#") in (0, 2) for row in rows if row != middle)


def test_bold_scales_the_font_pixels_into_blocks():
    rows = _rows(pixelfont.render("I", 16, WHITE, BLACK, bold=True))
    lit = [row for row in rows if "#" in row]
    assert len(lit) == 15 and lit[0].count("#") == 9 and lit[3].count("#") == 3


def test_words_wrap_and_lines_close_up_before_cutting_off():
    scale, gap, lines, fits = pixelfont.layout("TV AUDIO", 16)
    assert (scale, gap, lines, fits) == (1, 0, ["TV", "AUDI", "O"], True)


def test_text_too_long_is_cut_off():
    assert pixelfont.layout("A" * 40, 16)[3] is False
    assert pixelfont.render("A" * 40, 16, WHITE, BLACK).size == (16, 16)


def test_lowercase_and_accents_fall_back_to_the_capitals():
    assert _rows(pixelfont.render("é", 16, WHITE, BLACK)) == _rows(pixelfont.render("E", 16, WHITE, BLACK))
    assert _rows(pixelfont.render("☃", 16, WHITE, BLACK)) == _rows(pixelfont.render("?", 16, WHITE, BLACK))
    assert _rows(pixelfont.render("ß", 16, WHITE, BLACK)) == _rows(pixelfont.render("SS", 16, WHITE, BLACK))


def test_font_fills_the_screen():
    img = pixelfont.render_font("8", MARQUEE_FONT, None, 16, WHITE, BLACK)
    rows = _rows(img)
    lit = [y for y, row in enumerate(rows) if "#" in row]
    assert lit[-1] - lit[0] >= 10


def test_font_keeps_words_whole_when_a_smaller_size_fits_them():
    arial = os.path.join(os.path.dirname(MARQUEE_FONT), "arial.ttf")
    rows = _rows(pixelfont.render_font("HELLO", arial, None, 128, WHITE, BLACK))
    lit = [y for y, row in enumerate(rows) if "#" in row]
    assert len(lit) == lit[-1] - lit[0] + 1 # one line has no empty rows in between


@pytest.mark.parametrize("device_cls", [Timebox, Pixoo, PixooMax, Aurabox])
def test_static_text_is_one_still_frame(monkeypatch, device_cls):
    device, calls = _recording_device(monkeypatch, device_cls)
    sent = []
    monkeypatch.setattr(device, "send_frames", lambda frames, count: sent.append(count) or 1)
    device.show_text("45.0", None, static=True, color1=WHITE, color2=BLACK)
    assert sent == [1]
    assert not any(command.startswith("set marquee") for command, _, _ in calls)


def test_static_text_matches_the_rendered_image(monkeypatch):
    device, _ = _recording_device(monkeypatch, Timebox)
    img = pixelfont.render("HI", 16, WHITE, BLACK)
    expected = device.encode_frames(device.decode_image(img, (16, 16), 0), False)
    assert device.process_static_text("HI", None, color1=WHITE, color2=BLACK) == expected


def test_words_stay_whole_when_a_smaller_scale_fits_them():
    assert pixelfont.layout("45.5", 128)[2] == ["45.5"]
    assert pixelfont.layout("DOLBY ATMOS", 32)[2] == ["DOLBY", "ATMOS"]
