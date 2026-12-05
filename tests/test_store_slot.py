"""Unit tests for store_slot: images stored as one animation in a design slot."""
from __future__ import annotations

import pytest

from custom_components.divoom.devices import divoom as divoom_module
from custom_components.divoom.devices.divoom import DivoomUnsupportedError
from custom_components.divoom.devices.ditoo import Ditoo
from custom_components.divoom.devices.minitoo import MiniToo
from custom_components.divoom.devices.pixoo import Pixoo
from custom_components.divoom.devices.timebox import Timebox
from custom_components.divoom.devices.tivoo import Tivoo
from custom_components.divoom.devices.tiivoo2 import Tiivoo2
from custom_components.divoom.devices.pixoomax import PixooMax
from tests.support import solid_gif

FLAGS = [0xAA, 0x08, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0xAA, 0x09, 0x00, 0x00, 0x00, 0x06, 0x00, 0x00, 0x00]


def _recording_device(monkeypatch, cls=PixooMax):
    device = cls(mac="11:22:33:44:55:66")
    calls = []
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: calls.append((command, list(args or []), skipRead)) or 1)
    monkeypatch.setattr(divoom_module, "sleep", lambda seconds: None)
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


def test_send_delay_is_restored(monkeypatch, tmp_path):
    device, _ = _recording_device(monkeypatch)
    device.store_slot([solid_gif(str(tmp_path / "a.gif"), 2, size=32)], number=0)
    assert device.senddelay == 0


@pytest.mark.parametrize("number", [-1, 3])
def test_slot_outside_the_three_is_refused(monkeypatch, tmp_path, number):
    device, calls = _recording_device(monkeypatch)
    with pytest.raises(ValueError):
        device.store_slot([solid_gif(str(tmp_path / "a.gif"), 2, size=32)], number=number)
    assert calls == []


@pytest.mark.parametrize("cls", [Pixoo, Ditoo, Timebox])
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


@pytest.mark.parametrize("cls", [Tivoo])
def test_devices_without_slots_refuse(tmp_path, cls):
    with pytest.raises(DivoomUnsupportedError):
        cls(mac="11:22:33:44:55:66").store_slot([solid_gif(str(tmp_path / "a.gif"), 2)], number=0)


def _custom_device(monkeypatch, answered=True):
    """MiniToo that records JSON requests and 0xbe packets; every awaited mark arrives unless answered is False."""
    device = MiniToo(mac="11:22:33:44:55:66")
    sent = []
    monkeypatch.setattr(device, "send_json", lambda payload: sent.append(("json", payload)) or 1)
    monkeypatch.setattr(device, "send_command",
        lambda command, args=None, skipRead=None, timeout=0.2: sent.append(("cmd", command, list(args or []))) or 1)
    monkeypatch.setattr(device, "_await_mark", lambda mark, timeout: answered)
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
    monkeypatch.setattr(device, "send_json", lambda payload: sent.append(payload) or 1)
    monkeypatch.setattr(device, "send_command", lambda command, args=None, skipRead=None, timeout=0.2: 1)
    monkeypatch.setattr(device, "_await_mark", lambda mark, timeout: True)
    gif = solid_gif(str(tmp_path / "a.gif"), 2, size=64)
    assert device.store_slot([gif], number=0) == 1
    assert sent[0]["ClockId"] == 984 and sent[0]["CustomId"] == 900101
    with pytest.raises(ValueError):
        device.store_slot([gif], number=1)
