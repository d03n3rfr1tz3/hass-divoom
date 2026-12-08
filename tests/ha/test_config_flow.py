"""HA integration tests for the divoom config flow (user step + zeroconf step)."""
from __future__ import annotations

import ipaddress
from types import SimpleNamespace

import pytest

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.divoom.const import (
    CONF_ADAPTER,
    CONF_DEVICE_TYPE,
    CONF_ESCAPE_PAYLOAD,
    CONF_MEDIA_DIR,
    CONF_MEDIA_DIR_DEFAULT,
    CONF_SEND_DELAY,
    DOMAIN,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME, CONF_PORT

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def make_bluetooth_info(source: str) -> SimpleNamespace:
    """The three attributes async_step_bluetooth reads, instead of a full
    BluetoothServiceInfoBleak."""
    return SimpleNamespace(name="Pixoo-573A", address="11:22:33:44:55:66", source=source)


def make_zeroconf_info(properties: dict) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ipaddress.ip_address("10.0.0.42"),
        ip_addresses=[ipaddress.ip_address("10.0.0.42")],
        port=7777,
        hostname="pixoo-573a.local.",
        type="_divoom_esp32._tcp.local.",
        name="Pixoo-573A._divoom_esp32._tcp.local.",
        properties=properties,
    )


def port_key(result):
    return next(key for key in result["data_schema"].schema if key == CONF_PORT)


async def choose(hass, result, next_step_id):
    """Pick an entry of the menu the flow currently shows."""
    assert result["type"] == FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": next_step_id}
    )


async def test_user_step_with_known_mac_creates_entry(hass):
    """Entering the MAC by hand goes straight to the device_type step. The
    device_port step is only reached via discovery."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "direct")
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "direct"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: "1"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device_type"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MAC] == "11:22:33:44:55:aa"
    assert result["data"][CONF_DEVICE_TYPE] == "pixoo"
    assert result["data"][CONF_ADAPTER] is None

    await hass.async_block_till_done()


async def test_user_step_with_adapter_stores_it_lowercased(hass):
    """The adapter is compared against the discovery source and written into a
    bind() call, so it is normalized the same way the MAC is."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "direct")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: "1", CONF_ADAPTER: "AA:BB:CC:DD:EE:FF"},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADAPTER] == "aa:bb:cc:dd:ee:ff"
    assert result["data"][CONF_HOST] is None

    await hass.async_block_till_done()


async def test_user_step_via_proxy_stores_the_host(hass):
    """The proxy form asks for the host only, so no ignored adapter ends up
    next to it."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "proxy")
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "proxy"
    assert CONF_ADAPTER not in result["data_schema"].schema

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: "1", CONF_HOST: "10.0.0.42"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == "10.0.0.42"
    assert result["data"][CONF_ADAPTER] is None

    await hass.async_block_till_done()


async def test_an_undiscovered_device_is_named_after_its_type(hass):
    """Without a discovered name, the entry is named after its device type,
    so devices of different types get their own service slug and notify name."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "proxy")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: "1", CONF_HOST: "10.0.0.42"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoomax"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == "Divoom Pixoo Max"
    assert result["data"][CONF_NAME] == "Divoom Pixoo Max"

    await hass.async_block_till_done()


async def test_bluetooth_step_suggests_the_discovering_adapter(hass):
    """The adapter that saw the device is the one it is paired with, so it is
    the obvious default for the connection."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_bluetooth_info("AA:BB:CC:DD:EE:FF"),
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device_port"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PORT: "1"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADAPTER] == "aa:bb:cc:dd:ee:ff"

    await hass.async_block_till_done()


async def test_bluetooth_step_ignores_a_remote_scanner_as_adapter(hass):
    """A device seen through an ESPHome proxy carries that proxy as source.
    Binding a local socket to it would fail, so it must not be taken over."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=make_bluetooth_info("11:11:11:11:11:11"),
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PORT: "1"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_ADAPTER] is None

    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("device_name", "device_type"),
    [
        ("Pixoo-573A", "pixoo"),
        ("Divoom MiniToo-App", "minitoo"),
        ("Divoom Tiivoo 2-Light", "tiivoo2"),
        ("Divoom FlowToo-App", "flowtoo"),
        ("TimeBox-Evo-light", "timebox"),
        ("Timebox-Evo-audio", "timebox"),
        ("TimeBox-mini-light", "timeboxmini"),
        ("TimeBox-audio", "timeboxmini"),
        ("TimeBox-light", "timeboxmini"),
    ],
)
async def test_zeroconf_step_with_properties_creates_entry(hass, device_name, device_type):
    """With both properties in the discovery info, device type and name are
    detected from the mDNS name."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=make_zeroconf_info(
            {"device_mac": "11:22:33:44:55:66", "device_name": device_name}
        ),
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device_port"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PORT: "1"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device_type"
    # auto-detected from the advertised name prefix
    device_type_key = next(
        key for key in result["data_schema"].schema if key == CONF_DEVICE_TYPE
    )
    assert device_type_key.default() == device_type

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: device_type}
    )

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MAC] == "11:22:33:44:55:66"

    await hass.async_block_till_done()


async def test_zeroconf_step_missing_device_mac_is_handled(hass):
    """A missing device_mac property aborts the flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=make_zeroconf_info({"device_name": "Pixoo-573A"}),
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "invalid_discovery_info"


async def test_zeroconf_step_missing_device_name_is_handled(hass):
    """A missing device_name property falls back to "Device"."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=make_zeroconf_info({"device_mac": "11:22:33:44:55:66"}),
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device_port"


@pytest.mark.parametrize("connection", ["direct", "proxy"])
async def test_user_step_port_defaults_to_auto(hass, connection):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, connection)

    assert port_key(result).default() == "0"


@pytest.mark.parametrize(
    ("device_name", "expected"),
    [("Pixoo-573A", "0"), ("Ditoo-Light", "0"), ("TimeBox-mini-light", "0"), ("Aurabox-light", "4")],
)
async def test_discovery_port_defaults_to_auto_except_for_the_aurabox(hass, device_name, expected):
    """Auto looks the channel up, only the Aurabox keeps its fixed port."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=SimpleNamespace(name=device_name, address="11:22:33:44:55:66", source="11:11:11:11:11:11"),
    )
    assert result["step_id"] == "device_port"
    assert port_key(result).default() == expected

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_ZEROCONF},
        data=make_zeroconf_info({"device_mac": "11:22:33:44:55:77", "device_name": device_name}),
    )
    assert result["step_id"] == "device_port"
    assert port_key(result).default() == expected


@pytest.mark.parametrize(("port", "expected"), [("0", 0), ("2", 2)])
async def test_port_is_stored_as_a_number(hass, port, expected):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "direct")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: port}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_TYPE: "pixoo"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORT] == expected

    await hass.async_block_till_done()


@pytest.mark.parametrize("port", ["abc", "-1", "70000"])
async def test_port_rejects_anything_but_a_port_number(hass, port):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await choose(hass, result, "direct")

    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_MAC: "11:22:33:44:55:AA", CONF_PORT: port}
        )


@pytest.mark.parametrize(("stored", "suggested"), [(0, "0"), (2, "2")])
async def test_reconfigure_suggests_the_stored_port(hass, stored, suggested):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: stored,
            CONF_DEVICE_TYPE: "pixoo",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_direct")

    assert port_key(result).description == {"suggested_value": suggested}


async def test_reconfigure_updates_connection_and_keeps_identity(hass):
    """Reconfigure changes the connection, port and device type only. The MAC
    is the unique_id and the name is what the service names derive from.
    Switching from the proxy to a direct connection drops the host."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_HOST: "10.0.0.42",
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoo",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_direct")
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure_direct"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PORT: "2", CONF_DEVICE_TYPE: "ditoo"}
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] is None
    assert entry.data[CONF_PORT] == 2
    assert entry.data[CONF_DEVICE_TYPE] == "ditoo"
    assert entry.data[CONF_MAC] == "11:22:33:44:55:66"
    assert entry.data[CONF_NAME] == "Divoom Pixoo"

    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("adapter_input", "expected_adapter"),
    [
        ({CONF_ADAPTER: "AA:BB:CC:DD:EE:FF"}, "AA:BB:CC:DD:EE:FF"),
        ({}, None),
    ],
)
async def test_reconfigure_sets_and_clears_the_adapter(hass, adapter_input, expected_adapter):
    """Reconfigure sets the adapter, and leaving the field out clears it,
    handing the choice back to the system."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoo",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_direct")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_PORT: "1", CONF_DEVICE_TYPE: "pixoo", **adapter_input},
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ADAPTER] == expected_adapter

    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("delay_input", "expected_delay"),
    [({CONF_SEND_DELAY: 80}, 80), ({}, None)],
)
async def test_reconfigure_sets_and_clears_the_send_delay(hass, delay_input, expected_delay):
    """Reconfigure sets the send delay, and leaving the field out hands it
    back to the device default."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_HOST: "10.0.0.42",
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoomax",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
            CONF_SEND_DELAY: 40,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_proxy")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "10.0.0.42", CONF_PORT: "1", CONF_DEVICE_TYPE: "pixoomax", **delay_input},
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_SEND_DELAY] == expected_delay

    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("delay", [-1, 251])
async def test_reconfigure_rejects_a_send_delay_out_of_range(hass, delay):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_HOST: "10.0.0.42",
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoomax",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_proxy")

    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_HOST: "10.0.0.42", CONF_PORT: "1", CONF_DEVICE_TYPE: "pixoomax", CONF_SEND_DELAY: delay},
        )


async def test_reconfigure_via_proxy_drops_the_adapter(hass):
    """An adapter left next to a host would be ignored, so switching to the
    proxy clears it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="11:22:33:44:55:66",
        title="Divoom Pixoo",
        data={
            CONF_NAME: "Divoom Pixoo",
            CONF_ADAPTER: "aa:bb:cc:dd:ee:ff",
            CONF_HOST: None,
            CONF_MAC: "11:22:33:44:55:66",
            CONF_PORT: 1,
            CONF_DEVICE_TYPE: "pixoo",
            CONF_MEDIA_DIR: CONF_MEDIA_DIR_DEFAULT,
            CONF_ESCAPE_PAYLOAD: None,
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await choose(hass, result, "reconfigure_proxy")
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure_proxy"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: "10.0.0.42", CONF_PORT: "1", CONF_DEVICE_TYPE: "pixoo"},
    )
    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "10.0.0.42"
    assert entry.data[CONF_ADAPTER] is None

    await hass.async_block_till_done(wait_background_tasks=True)
