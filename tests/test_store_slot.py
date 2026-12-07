"""Unit tests for store_slot: images stored as one animation in a design slot."""
from __future__ import annotations

import logging
import re

import pytest

from custom_components.divoom.devices.aurabox import Aurabox
from custom_components.divoom.devices.backpack import Backpack
from custom_components.divoom.devices.divoom import DivoomUnsupportedError
from custom_components.divoom.devices.ditoo import Ditoo
from custom_components.divoom.devices.ditoomic import DitooMic
from custom_components.divoom.devices.flowtoo import FlowToo
from custom_components.divoom.devices.minitoo import MiniToo
from custom_components.divoom.devices.pixoo import Pixoo
from custom_components.divoom.devices.timebox import Timebox
from custom_components.divoom.devices.timeboxmini import TimeboxMini
from custom_components.divoom.devices.timoo import Timoo
from custom_components.divoom.devices.tivoo import Tivoo
from custom_components.divoom.devices.tiivoo2 import Tiivoo2
from custom_components.divoom.devices.pixoomax import PixooMax
from PIL import Image
from tests.support import FakeClock, make_connected_device, solid_gif

FLAGS = [0xAA, 0x08, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0xAA, 0x09, 0x00, 0x00, 0x00, 0x06, 0x00, 0x00, 0x00]


def _recording_device(monkeypatch, cls=PixooMax):
    device = cls(mac="11:22:33:44:55:66")
    calls = []
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: calls.append((command, list(args or []), skipRead)) or 1)
    monkeypatch.setattr(device, "_await_mark", lambda mark, timeout: True)
    return device, calls


def _animation(device, path):
    frames, _ = device.process_image(path)
    return [byte for pair in frames for byte in pair[0]]


def test_images_are_joined_with_the_flag_frames_once(monkeypatch, tmp_path):
    device, calls = _recording_device(monkeypatch)
    first = solid_gif(str(tmp_path / "first.gif"), 3, size=32)
    second = solid_gif(str(tmp_path / "second.gif"), 2, size=32)

    device.store_slot([first, second], number=2)

    blob = FLAGS + _animation(device, first)[len(FLAGS):] + _animation(device, second)[len(FLAGS):]
    size = list(len(blob).to_bytes(4, byteorder="little"))
    assert all(command == "set user gif" and skipRead for command, _, skipRead in calls)
    assert calls[0][1] == [0x00] + size + [2]
    assert calls[-1][1] == [0x02]
    sent = []
    for index, (_, args, _) in enumerate(calls[1:-1]):
        assert args[:7] == [0x01] + size + list(index.to_bytes(2, byteorder="little"))
        assert len(args) - 7 <= 256
        sent += args[7:]
    assert sent == blob
    assert len(calls) - 2 == -(-len(blob) // 256)


@pytest.mark.parametrize("number", [-1, 3])
def test_slot_outside_the_three_is_refused(monkeypatch, tmp_path, number):
    device, calls = _recording_device(monkeypatch)
    with pytest.raises(ValueError):
        device.store_slot([solid_gif(str(tmp_path / "a.gif"), 2, size=32)], number=number)
    assert calls == []


@pytest.mark.parametrize("cls", [Pixoo, Backpack, Ditoo, DitooMic, Timoo, Tivoo, Timebox])
def test_16x16_devices_store_without_flag_frames(monkeypatch, tmp_path, cls):
    device, calls = _recording_device(monkeypatch, cls)
    first = solid_gif(str(tmp_path / "first.gif"), 3)
    second = solid_gif(str(tmp_path / "second.gif"), 2)

    device.store_slot([first, second], number=1)

    blob = _animation(device, first) + _animation(device, second)
    assert blob[:len(FLAGS)] != FLAGS
    size = list(len(blob).to_bytes(4, byteorder="little"))
    assert calls[0] == ("set user gif", [0x00] + size + [1], True)
    assert calls[-1] == ("set user gif", [0x02], True)
    assert [byte for _, args, _ in calls[1:-1] for byte in args[7:]] == blob


@pytest.mark.parametrize("cls", [Aurabox, TimeboxMini])
def test_devices_without_slots_refuse(tmp_path, cls):
    with pytest.raises(DivoomUnsupportedError):
        cls(mac="11:22:33:44:55:66").store_slot([solid_gif(str(tmp_path / "a.gif"), 2)], number=0)


def _custom_device(monkeypatch, answered=True):
    """MiniToo that records JSON requests and 0xbe packets; every awaited mark arrives unless answered is False."""
    device = MiniToo(mac="11:22:33:44:55:66")
    sent = []
    monkeypatch.setattr(device, "send_json", lambda payload, skipRead=None: sent.append(("json", payload)) or 1)
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: sent.append(("cmd", command, list(args or []))) or 1)
    monkeypatch.setattr(device, "_await_mark", lambda mark, timeout: answered)
    device.resendwindow = 0
    return device, sent


def _payload(device, path):
    frames, speed = device._load(path)
    return device._encode_media(frames, speed)


def test_minitoo_stores_each_image_as_a_custom_page_item(monkeypatch, tmp_path):
    device, sent = _custom_device(monkeypatch)
    first = solid_gif(str(tmp_path / "first.gif"), 3, size=64)
    second = solid_gif(str(tmp_path / "second.gif"), 2, size=64)

    assert device.store_slot([first, second], number=1) == 2

    requests = [item[1] for item in sent if item[0] == "json"]
    adds = [r for r in requests if r["Command"] == "Channel/SetCustom"]
    assert [r["CustomId"] for r in adds] == [901101, 901102]
    assert all(r["ClockId"] == 986 and r["CustomPageIndex"] == 1 for r in requests)
    for path, add in zip([first, second], adds):
        payload = _payload(device, path)
        fileid = add["FileId"]
        assert fileid.startswith("group1/M00/HA/02/ha") and len(fileid) == 51
        at = sent.index(("json", add))
        start = sent[at + 1]
        size = list(len(payload).to_bytes(4, "little"))
        assert start == ("cmd", 0xBE, [0x00] + size + [len(fileid)] + list(fileid.encode()))
        chunks = sent[at + 2:at + 2 + -(-len(payload) // 256)]
        body = []
        for index, (_, command, args) in enumerate(chunks):
            assert command == 0xBE and args[:7] == [0x01] + size + list(index.to_bytes(2, "little"))
            body += args[7:]
        assert bytes(body) == payload
    deletes = [r["CustomId"] for r in requests if r["Command"] == "Channel/DeleteCustom"]
    assert deletes == list(range(901103, 901100 + MiniToo.CUSTOM_MAX_ITEMS + 1))


def test_minitoo_file_id_follows_the_content(monkeypatch, tmp_path):
    device, sent = _custom_device(monkeypatch)
    red = solid_gif(str(tmp_path / "red.gif"), 2, size=64)
    device.store_slot([red, red], number=0)
    adds = [item[1] for item in sent if item[0] == "json" and item[1]["Command"] == "Channel/SetCustom"]
    assert adds[0]["FileId"] == adds[1]["FileId"] and adds[0]["CustomId"] != adds[1]["CustomId"]


def test_minitoo_skips_an_image_the_device_does_not_ask_for(monkeypatch, tmp_path):
    device, sent = _custom_device(monkeypatch, answered=False)
    assert device.store_slot([solid_gif(str(tmp_path / "a.gif"), 2, size=64)], number=0) == 0
    assert not [item for item in sent if item[0] == "cmd"]


@pytest.mark.parametrize("number", [-1, 2])
def test_minitoo_page_outside_the_two_is_refused(monkeypatch, tmp_path, number):
    device, sent = _custom_device(monkeypatch)
    with pytest.raises(ValueError):
        device.store_slot([solid_gif(str(tmp_path / "a.gif"), 2, size=64)], number=number)
    assert sent == []


def test_tiivoo2_stores_on_custom_1_only(monkeypatch, tmp_path):
    device = Tiivoo2(mac="11:22:33:44:55:66")
    sent = []
    monkeypatch.setattr(device, "send_json", lambda payload, skipRead=None: sent.append(payload) or 1)
    monkeypatch.setattr(device, "send_command", lambda command, args=None, skipRead=None, timeout=0.2: 1)
    monkeypatch.setattr(device, "_await_mark", lambda mark, timeout: True)
    device.resendwindow = 0
    gif = solid_gif(str(tmp_path / "a.gif"), 2, size=64)
    assert device.store_slot([gif], number=0) == 1
    assert sent[0]["ClockId"] == 984 and sent[0]["CustomId"] == 900101
    with pytest.raises(ValueError):
        device.store_slot([gif], number=1)


# --- on the wire ---

SLOT_DEVICES = [(PixooMax, 32), (Pixoo, 16), (Backpack, 16), (Ditoo, 16), (DitooMic, 16), (Timoo, 16), (Tivoo, 16), (Timebox, 16)]
CUSTOM_DEVICES = [MiniToo, Tiivoo2, FlowToo]
FILE_ID = re.compile(rb'"FileId":"([^"]+)"')
SEND_MODE = bytes.fromhex("01 09 00 04 bd 55 13 01 1e 00 51 01 02") # as captured from a Backpack
START_ACK = bytes.fromhex("01 05 00 04 b1 55 0f 01 02")


def _slot_device(answer=True):
    """Answers the 0x8c start like a Backpack: its send mode, then the start ack."""
    def respond(data):
        if data[3:5] == b"\x8c\x00": # escaped chunks may arrive split into short pieces
            return SEND_MODE + (START_ACK if answer else b"")
        return None
    return respond


def _message(command, args, escape=False, wide=True):
    """A message as the device expects it, built without make_message. wide is
    the 16x16/32x32 checksum that grows to 4 bytes, else it is masked to 16 bits."""
    payload = list((len(args) + 3).to_bytes(2, "little")) + [command] + list(args)
    total = sum(payload)
    if wide:
        body = payload + list(total.to_bytes(4 if total >= 65535 else 2, "little"))
    else:
        body = payload + list((total & 0xFFFF).to_bytes(2, "little"))
    if escape:
        body = [byte for value in body for byte in ([0x03, value + 0x03] if 0x01 <= value <= 0x03 else [value])]
    return bytes([0x01] + body + [0x02])


def _stamps(recorder, clock):
    """Clock reading at each write."""
    stamps = []
    sendall = recorder.sendall

    def stamped(data, *args, **kwargs):
        stamps.append(clock.now)
        return sendall(data, *args, **kwargs)

    recorder.sendall = stamped
    return stamps


def _gaps(stamps):
    return [later - earlier for earlier, later in zip(stamps, stamps[1:])]


def _cut_after(device, recorder, writes):
    """Drop the link once `writes` messages are out, so the next send returns 0."""
    sendall = recorder.sendall

    def cut(data, *args, **kwargs):
        result = sendall(data, *args, **kwargs)
        if len(recorder.sent_messages) == writes:
            device.socket = None
        return result

    recorder.sendall = cut


def _close(device, recorder, peer):
    device.disconnect()
    recorder.close()
    peer.close()


@pytest.mark.parametrize("escape", [False, True])
@pytest.mark.parametrize(("cls", "size"), SLOT_DEVICES)
def test_slot_transfer_on_the_wire(tmp_path, cls, size, escape):
    device, recorder, peer = make_connected_device(cls, responder=_slot_device(), escapePayload=escape)
    gif = solid_gif(str(tmp_path / "a.gif"), 20, size=size)
    try:
        device.store_slot([gif], number=2)
    finally:
        _close(device, recorder, peer)

    blob = _animation(device, gif)
    total = list(len(blob).to_bytes(4, "little"))
    expected = [_message(0x8C, [0x00] + total + [2], escape)]
    expected += [_message(0x8C, [0x01] + total + list(index.to_bytes(2, "little")) + blob[at:at + 256], escape)
                 for index, at in enumerate(range(0, len(blob), 256))]
    expected.append(_message(0x8C, [0x02], escape))
    assert len(expected) >= 5
    assert recorder.sent_messages == expected
    assert expected[-1] == bytes.fromhex("01 04 00 8c 03 05 92 00 02" if escape else "01 04 00 8c 02 92 00 02")


@pytest.mark.parametrize("senddelay", [0, 0.05])
@pytest.mark.parametrize(("cls", "size"), SLOT_DEVICES)
def test_slot_transfer_timing(monkeypatch, tmp_path, cls, size, senddelay):
    """The chunks follow the start ack at once, every write paced by senddelay alone."""
    clock = FakeClock(monkeypatch)
    device, recorder, peer = make_connected_device(cls, responder=_slot_device())
    device.senddelay = senddelay
    stamps = _stamps(recorder, clock)
    try:
        device.store_slot([solid_gif(str(tmp_path / "a.gif"), 20, size=size)], number=0)
    finally:
        _close(device, recorder, peer)

    assert len(stamps) >= 5
    assert _gaps(stamps) == pytest.approx([senddelay] * (len(stamps) - 1))


@pytest.mark.parametrize(("cls", "size"), SLOT_DEVICES)
def test_slot_transfer_goes_on_without_the_start_ack(monkeypatch, tmp_path, caplog, cls, size):
    """Without the start ack the chunks go out after 1 s anyway."""
    clock = FakeClock(monkeypatch, wall=True)
    device, recorder, peer = make_connected_device(cls, responder=_slot_device(answer=False))
    _idle_moves_clock(monkeypatch, device, clock)
    stamps = _stamps(recorder, clock)
    gif = solid_gif(str(tmp_path / "a.gif"), 20, size=size)
    try:
        device.store_slot([gif], number=0)
    finally:
        _close(device, recorder, peer)

    assert _gaps(stamps)[0] == pytest.approx(1, abs=0.11)
    assert len(recorder.sent_messages) == -(-len(_animation(device, gif)) // 256) + 2
    assert "sending anyway" in caplog.text


@pytest.mark.parametrize(("cls", "size"), SLOT_DEVICES)
def test_cut_slot_transfer_raises(monkeypatch, tmp_path, cls, size):
    FakeClock(monkeypatch)
    device, recorder, peer = make_connected_device(cls, responder=_slot_device())
    _cut_after(device, recorder, 3)
    try:
        with pytest.raises(OSError, match="truncated after 2 chunks"):
            device.store_slot([solid_gif(str(tmp_path / "a.gif"), 20, size=size)], number=0)
    finally:
        _close(device, recorder, peer)


def test_pixoo_max_joins_16x16_frames_and_stills_behind_the_flag_frames(monkeypatch, tmp_path):
    """A 16x16 GIF keeps its small frames, a still adds one frame."""
    device, calls = _recording_device(monkeypatch)
    small = solid_gif(str(tmp_path / "small.gif"), 3)
    big = solid_gif(str(tmp_path / "big.gif"), 2, size=32)
    still = str(tmp_path / "still.png")
    Image.new("RGB", (32, 32), (10, 20, 30)).save(still)

    device.store_slot([small, big, still], number=0)

    assert _animation(device, small)[:len(FLAGS)] != FLAGS
    sent = [byte for _, args, _ in calls[1:-1] for byte in args[7:]]
    assert sent == FLAGS + _animation(device, small) + _animation(device, big)[len(FLAGS):] \
        + _animation(device, still)[len(FLAGS):]


def _noise_gif(path, frames):
    """An animation that zstd cannot squeeze into one 256-byte chunk."""
    import random

    rng = random.Random(frames)
    images = [Image.frombytes("RGB", (64, 64), rng.randbytes(64 * 64 * 3)) for _ in range(frames)]
    images[0].save(path, save_all=True, append_images=images[1:], duration=100, loop=0)
    return path


def _reply(args):
    """A device message carrying args, enveloped like a 128x128 device's own."""
    payload = list((len(args) + 3).to_bytes(2, "little")) + [0x04] + list(args)
    return bytes(MiniToo(mac="00:00:00:00:00:00").make_message(payload))


class CustomPage:
    """Plays a device filling a custom page: it asks for the file named by
    Channel/SetCustom and takes the 0xbe transfer. `silent` maps an item
    (1-based) to the stage left unanswered: request or start. `resend` is
    (after, index): once `after` chunks are in (None: all of them), ask for
    chunk index again."""

    def __init__(self, silent=None, resend=None):
        self.silent = silent or {}
        self.resend = resend
        self.item = 0
        self.total = 0
        self.seen = 0

    def __call__(self, data):
        if data[3] == 0x01 and b'"Channel/SetCustom"' in data:
            self.item += 1
            if self.silent.get(self.item) == "request":
                return None
            return _reply([0xBD, 0x55, 0x30] + list(FILE_ID.search(data).group(1)))
        if data[3] == 0xBE and data[4] == 0x00:
            self.total = -(-int.from_bytes(data[5:9], "little") // 256)
            self.seen = 0
            return None if self.silent.get(self.item) == "start" else _reply([0xBE, 0x55, 0x00])
        if data[3] == 0xBE and data[4] == 0x01:
            self.seen += 1
            if self.resend and self.seen == (self.resend[0] or self.total):
                return _reply([0xBE, 0x55, 0x01] + list(self.resend[1].to_bytes(2, "little")))
        return None


def _idle_moves_clock(monkeypatch, device, clock):
    """A receive() that gets nothing lets the clock run on by its timeout, so
    the device's timeouts pass at once."""
    receive = device.receive

    def idle(num_bytes=1024, timeout=0.2):
        got = receive(num_bytes, timeout=min(timeout, 0.01))
        if not got:
            clock.now += timeout
        return got

    monkeypatch.setattr(device, "receive", idle)


def _custom_page(monkeypatch, cls, silent=None, wall=True, resend=None):
    clock = FakeClock(monkeypatch, wall=wall)
    device, recorder, peer = make_connected_device(cls, responder=CustomPage(silent, resend))
    if wall:
        _idle_moves_clock(monkeypatch, device, clock)
    return clock, device, recorder, peer


def _json(message):
    import json

    return json.loads(message[4:-3])


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_on_the_wire(monkeypatch, tmp_path, cls):
    import hashlib
    import json

    _, device, recorder, peer = _custom_page(monkeypatch, cls)
    gif = _noise_gif(str(tmp_path / "a.gif"), 3)
    try:
        assert device.store_slot([gif], number=0) == 1
    finally:
        _close(device, recorder, peer)

    payload = _payload(device, gif)
    fileid = "group1/M00/HA/01/ha" + hashlib.sha1(payload).hexdigest()[:32]
    page = {"ClockId": 984, "CustomPageIndex": 0, "Language": "en", "LcdIndependence": 0, "LcdIndex": 0,
            "PageIndex": 0, "ParentClockId": 0, "ParentItemId": ""}

    def request(body):
        return _message(0x01, list(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()), wide=False)

    total = list(len(payload).to_bytes(4, "little"))
    expected = [request(dict(page, AuthorId=0, Command="Channel/SetCustom", CustomId=900101, FileId=fileid, GalleryId=0)),
                _message(0xBE, [0x00] + total + [len(fileid)] + list(fileid.encode()), wide=False)]
    expected += [_message(0xBE, [0x01] + total + list(index.to_bytes(2, "little")) + list(payload[at:at + 256]), wide=False)
                 for index, at in enumerate(range(0, len(payload), 256))]
    expected += [request(dict(page, Command="Channel/DeleteCustom", CustomId=900100 + item))
                 for item in range(2, cls.CUSTOM_MAX_ITEMS + 1)]
    assert len(payload) > 256
    assert recorder.sent_messages == expected


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_timing(monkeypatch, tmp_path, cls):
    """Every write, chunks included, is paced by senddelay alone."""
    clock, device, recorder, peer = _custom_page(monkeypatch, cls, wall=False)
    device.senddelay = type(device).senddelay
    stamps = _stamps(recorder, clock)
    try:
        assert device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0) == 1
    finally:
        _close(device, recorder, peer)

    assert device.senddelay == 0.015
    assert _gaps(stamps) == pytest.approx([0.015] * (len(stamps) - 1))


@pytest.mark.parametrize(("stage", "gap", "waited"), [("request", 0, 6), ("start", 1, 4)])
@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_waits_for_each_answer(monkeypatch, tmp_path, cls, stage, gap, waited):
    """How long each unanswered stage is waited for before going on."""
    clock, device, recorder, peer = _custom_page(monkeypatch, cls, silent={1: stage})
    stamps = _stamps(recorder, clock)
    try:
        assert device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0) == 0
    finally:
        _close(device, recorder, peer)

    assert _gaps(stamps)[gap] == pytest.approx(waited, abs=0.11)
    assert [_json(message)["CustomId"] for message in recorder.sent_messages[-(cls.CUSTOM_MAX_ITEMS - 1):]] \
        == list(range(900102, 900100 + cls.CUSTOM_MAX_ITEMS + 1))


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_item_is_stored_once_the_resend_window_passes(monkeypatch, tmp_path, cls):
    """No confirmation is awaited after the last chunk, only resend requests for resendwindow."""
    clock, device, recorder, peer = _custom_page(monkeypatch, cls)
    stamps = _stamps(recorder, clock)
    try:
        assert device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0) == 1
    finally:
        _close(device, recorder, peer)

    assert _gaps(stamps)[-(cls.CUSTOM_MAX_ITEMS - 1)] == pytest.approx(device.resendwindow, abs=0.06)


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_counts_only_the_items_taken(monkeypatch, tmp_path, cls):
    """An item the device never asks for is left out, the rest is still stored and the tail deleted."""
    _, device, recorder, peer = _custom_page(monkeypatch, cls, silent={2: "request"})
    gif = _noise_gif(str(tmp_path / "a.gif"), 3)
    try:
        assert device.store_slot([gif, gif], number=0) == 1
    finally:
        _close(device, recorder, peer)

    deletes = [message for message in recorder.sent_messages if b"DeleteCustom" in message]
    assert [_json(message)["CustomId"] for message in deletes] == list(range(900103, 900100 + cls.CUSTOM_MAX_ITEMS + 1))


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_goes_on_after_a_transfer_not_taken(monkeypatch, tmp_path, cls):
    _, device, recorder, peer = _custom_page(monkeypatch, cls, silent={1: "start"})
    first = _noise_gif(str(tmp_path / "first.gif"), 3)
    second = _noise_gif(str(tmp_path / "second.gif"), 2)
    try:
        assert device.store_slot([first, second], number=0) == 1
    finally:
        _close(device, recorder, peer)

    starts = [message for message in recorder.sent_messages if message[3] == 0xBE and message[4] == 0x00]
    chunks = [message for message in recorder.sent_messages if message[3] == 0xBE and message[4] == 0x01]
    assert len(starts) == 2
    assert len(chunks) == -(-len(_payload(device, second)) // 256)


@pytest.mark.parametrize("after", [2, None])
@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_resends_a_requested_chunk(monkeypatch, tmp_path, cls, after):
    """A chunk asked for again goes out once more, mid-stream or after the last chunk."""
    _, device, recorder, peer = _custom_page(monkeypatch, cls, resend=(after, 1))
    gif = _noise_gif(str(tmp_path / "a.gif"), 3)
    try:
        assert device.store_slot([gif], number=0) == 1
    finally:
        _close(device, recorder, peer)

    chunks = [message for message in recorder.sent_messages if message[3] == 0xBE and message[4] == 0x01]
    assert len(chunks) == -(-len(_payload(device, gif)) // 256) + 1
    assert chunks.count(chunks[1]) == 2


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_deletes_wait_for_no_answer(monkeypatch, tmp_path, caplog, cls):
    """The deletes go out without reading an answer, even with debug logging."""
    _, device, recorder, peer = _custom_page(monkeypatch, cls)
    caplog.set_level(logging.DEBUG, logger=device.logger.name)
    skips = []
    send_payload = device.send_payload
    def spy(payload, skipRead=None, timeout=0.2):
        if b"DeleteCustom" in bytes(payload): skips.append(skipRead)
        return send_payload(payload, skipRead=skipRead, timeout=timeout)
    monkeypatch.setattr(device, "send_payload", spy)
    try:
        assert device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0) == 1
    finally:
        _close(device, recorder, peer)

    assert skips == [True] * (cls.CUSTOM_MAX_ITEMS - 1)


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_cut_custom_page_transfer_raises(monkeypatch, tmp_path, cls):
    _, device, recorder, peer = _custom_page(monkeypatch, cls)
    _cut_after(device, recorder, 3)
    try:
        with pytest.raises(OSError, match="truncated after 1 chunks"):
            device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0)
    finally:
        _close(device, recorder, peer)


@pytest.mark.parametrize("cls", CUSTOM_DEVICES)
def test_custom_page_with_debug_logging(monkeypatch, tmp_path, caplog, cls):
    monkeypatch.setattr(cls, "CUSTOM_MAX_ITEMS", 2)
    _, device, recorder, peer = _custom_page(monkeypatch, cls)
    caplog.set_level(logging.DEBUG, logger=device.logger.name)
    try:
        assert device.store_slot([_noise_gif(str(tmp_path / "a.gif"), 3)], number=0) == 1
    finally:
        _close(device, recorder, peer)