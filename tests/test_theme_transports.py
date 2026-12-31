"""The same signed deployment worker over Zigbee2MQTT, ZHA and Matter."""

import asyncio
import base64
import json
import struct
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import HomeAssistantError, PlatformNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from matter_server.common.models import EventType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message
from zigpy import types as t
from zigpy.zcl import Cluster, foundation

from custom_components.unfr0zen import themes
from custom_components.unfr0zen.link import entity_prefix
from custom_components.unfr0zen.matter_backend import MatterBackend
from custom_components.unfr0zen.native_theme_transport import (
    MAILBOX_OCTETS,
    MATTER_CLUSTER,
    MATTER_ENDPOINT,
    MATTER_MAILBOX,
    PROTOCOL,
    REQUEST,
    RESPONSE,
    REVISION,
    ZIGBEE_CLUSTER,
)
from custom_components.unfr0zen.theme_transport import MqttThemeTransport
from custom_components.unfr0zen.theme_wire import POLL, PUSH, rpc
from custom_components.unfr0zen.zha_backend import NEST_LABS, ZhaBackend

from .conftest import only, week
from .test_hot_water_z2m import DEVICE, IEEE, devices, setup as setup_z2m
from .test_matter import node
from .test_themes import CATALOG_BYTES, INVENTORY, ITEM, PACKAGE, SHA256, TEST_KEY


@pytest.fixture(autouse=True)
def signing_key(monkeypatch):
    monkeypatch.setattr(
        themes, "RELEASE_PUBLIC_KEY", base64.b64encode(TEST_KEY.public_key().public_bytes_raw()).decode()
    )


class Installer:
    def __init__(self):
        self.inventory = json.loads(json.dumps(INVENTORY))
        self.requests = []
        self.data = bytearray()
        self.fail_chunk = False

    def request(self, request):
        self.requests.append(request)
        op = request["op"]
        if op == "inventory":
            return self.inventory
        result = {"job": request["job"], "state": "receiving", "offset": len(self.data)}
        if op == "chunk":
            assert request["offset"] == len(self.data)
            if self.fail_chunk and self.data:
                self.fail_chunk = False
                return result | {"state": "error", "error": "interrupted radio write"}
            self.data.extend(base64.b64decode(request["data"]))
            return result | {"offset": len(self.data)}
        if op == "finish":
            assert bytes(self.data) == PACKAGE
            self.inventory["themes"].append(
                {
                    "id": ITEM["id"],
                    "label": ITEM["name"],
                    "source": "managed",
                    "version": ITEM["version"],
                    "sha256": SHA256,
                }
            )
            return result | {"state": "installed", "id": ITEM["id"], "sha256": SHA256}
        if op == "activate":
            self.inventory["active"] = request["id"]
            return result | {"state": "active", "id": request["id"]}
        return result


class WireDevice:
    """The decoded frames of one thermostat attribute mailbox."""

    def __init__(self, respond, request_size, response_size):
        self.respond = respond
        self.request_size, self.response_size = request_size, response_size
        self.frames = []
        self.token = None
        self.request_data = bytearray()
        self.response = None
        self.last = b""

    def write(self, frame):
        assert len(frame) <= self.request_size
        self.frames.append(frame)
        op, token, offset = struct.unpack("<BIH", frame[:7])
        assert token != 0
        if op == PUSH:
            if token != self.token:
                assert offset == 0
                self.token = token
                self.request_data.clear()
                self.response = None
            fragment = frame[8:]
            if offset == len(self.request_data):
                self.request_data.extend(fragment)
            else:
                assert self.request_data[offset : offset + len(fragment)] == fragment
            if frame[7] and self.response is None:
                self.response = json.dumps(self.respond(json.loads(self.request_data))).encode()
            self.last = struct.pack("<BIH", PUSH, token, len(self.request_data))
        else:
            assert op == POLL and token == self.token
            assert self.response is not None
            fragment = self.response[offset : offset + self.response_size - 10]
            self.last = struct.pack("<BIBHH", POLL, token, 1, len(self.response), offset) + fragment
        assert len(self.last) <= self.response_size


@pytest.mark.parametrize("sizes", [(73, 72), (768, 768)])
async def test_wire_pages_both_directions_and_replays_identical_lost_frame(sizes):
    requests = []

    def respond(value):
        requests.append(value)
        return {"payload": "y" * 1800}

    wire = WireDevice(respond, *sizes)
    # The first request was accepted but the radio read failed; the next
    # returns a stale token. Only the identical third frame can advance it.
    reads = 0

    async def exchange(frame):
        nonlocal reads
        wire.write(frame)
        reads += 1
        if reads == 1:
            raise HomeAssistantError("radio read lost")
        if reads == 2:
            return bytes([PUSH]) + struct.pack("<IH", wire.token ^ 1, 1)
        return wire.last

    request = {"op": "chunk", "data": "x" * 1800}
    assert await rpc(exchange, request, *sizes) == {"payload": "y" * 1800}
    assert requests == [request]
    assert wire.frames[0] == wire.frames[1] == wire.frames[2]
    assert len(wire.frames) > 6


async def wait_query(manager):
    query = manager.transport.query
    if query:
        await query
    await manager.hass.async_block_till_done()


async def exercise_install(hass, manager, installer, select_id):
    installer.fail_chunk = True

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == themes.CATALOG else PACKAGE

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", ITEM["id"], themes.ThemeCatalog(hass))
        await manager.task
    assert manager.pending is not None
    assert manager.progress["state"] == "error"
    assert manager.progress["error_key"] == "theme_device_error"
    job = manager.pending["job"]
    await wait_query(manager)
    await manager.action("retry", "")
    await manager.task
    await wait_query(manager)
    assert manager.progress["state"] == "installed"
    assert manager.pending is None
    assert manager.inventory["active"] == "stock"
    assert any(theme["id"] == ITEM["id"] for theme in manager.inventory["themes"])
    assert {r["job"] for r in installer.requests if r["op"] != "inventory"} == {job}
    assert hass.states.get(select_id).attributes["theme_inventory"] == manager.inventory
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select_id, "option": ITEM["name"]}, blocking=True
    )
    if manager.task:
        await manager.task
    await wait_query(manager)
    assert manager.inventory["active"] == ITEM["id"]
    assert hass.states.get(select_id).state == ITEM["name"]


@pytest.mark.parametrize("state_first", [True, False])
async def test_zigbee2mqtt_asks_for_the_inventory_whichever_report_comes_first(hass, state_first):
    """Z2M's retained device state, carrying the inventory, and its bridge
    device list, naming the theme cluster, arrive in either order."""
    entry = MagicMock()
    entry.data = {"transport": "zigbee2mqtt", "base": "zigbee2mqtt", "friendly_name": "Hallway", "ieee": IEEE}
    entry.async_create_background_task = lambda hass, coro, name: hass.async_create_task(coro)
    transport = MqttThemeTransport(hass, entry)
    transport.inventory, transport.status, transport.changed = MagicMock(), MagicMock(), MagicMock()
    transport.busy = lambda: False
    state = MagicMock(retain=True, payload=json.dumps({"theme_install_inventory": Installer().inventory}))
    listed = MagicMock(payload=json.dumps(devices("64516")))
    with patch.object(MqttThemeTransport, "send", AsyncMock()) as send:
        for report in ([transport._state, state], [transport._devices, listed])[:: 1 if state_first else -1]:
            report[0](report[1])
        await hass.async_block_till_done()
    send.assert_awaited_once_with({"op": "inventory"})


async def test_zigbee2mqtt_asks_for_the_inventory_when_its_revision_changes_instead_of_polling(hass):
    entry = MagicMock()
    entry.data = {"transport": "zigbee2mqtt", "base": "zigbee2mqtt", "friendly_name": "Hallway", "ieee": IEEE}
    entry.async_create_background_task = lambda hass, coro, name: hass.async_create_task(coro)
    transport = MqttThemeTransport(hass, entry)
    transport.inventory, transport.status, transport.changed = MagicMock(), MagicMock(), MagicMock()
    transport.busy = lambda: False

    def state(revision):
        return MagicMock(retain=False, payload=json.dumps({"theme_install_revision": revision}))

    with patch.object(MqttThemeTransport, "send", AsyncMock()) as send:
        transport._devices(MagicMock(payload=json.dumps(devices("64516"))))
        await hass.async_block_till_done()
        assert send.await_count == 1
        for revision, asked in ((5, 1), (5, 1), (6, 2)):
            transport._state(state(revision))
            await hass.async_block_till_done()
            assert send.await_count == asked, revision
        transport._poll()
        await hass.async_block_till_done()
        assert send.await_count == 2, "polled although the converter reports the revision"


@pytest.mark.parametrize("reports_revision", [True, False])
async def test_zigbee2mqtt_capability_discovery_and_deployment(hass, mqtt_mock, reports_revision):
    installer = Installer()

    def revision():
        """What newer firmware reports as its inventory changes."""
        return {"theme_install_revision": len(installer.requests)} if reports_revision else {}

    entry, sent = await setup_z2m(
        hass,
        mqtt_mock,
        devices("64516"),
        {"heating_times": week(), "theme_install_inventory": installer.inventory} | revision(),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    manager = only(entry).runtime_data.themes
    assert manager.inventory == installer.inventory
    assert any(
        topic == f"{DEVICE}/set"
        and payload.get("theme_install", {}).get("op") == "inventory"
        and payload["theme_install"].get("request_id")
        for topic, payload in sent
    )
    entity = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    assert entity is not None

    request_ids = set()

    async def publish(topic, payload, *args, **kwargs):
        if topic != f"{DEVICE}/set":
            return
        request = json.loads(payload)["theme_install"]
        request_id = request.pop("request_id")
        assert request_id not in request_ids
        request_ids.add(request_id)
        assert args[:2] == (1, False) or (kwargs.get("qos") == 1 and kwargs.get("retain") is False)
        await asyncio.sleep(0)  # The answer comes once the request is on its way.
        result = installer.request(request)
        if request["op"] == "inventory":
            async_fire_mqtt_message(hass, DEVICE, json.dumps({"theme_install_inventory": result}))
            return
        # An unrelated temperature report repeats a stale error for this same
        # persisted job. Only this send's request_id can complete it. The
        # inventory's revision comes before the answer to what changed it.
        async_fire_mqtt_message(
            hass,
            DEVICE,
            json.dumps(
                {
                    "temperature": 21,
                    "theme_install_status": {
                        "job": request["job"],
                        "request_id": "old-request",
                        "state": "error",
                        "error": "stale",
                    },
                }
                | revision()
            ),
        )
        async_fire_mqtt_message(hass, DEVICE, json.dumps({"theme_install_status": result | {"request_id": request_id}}))

    mqtt_mock.async_publish.side_effect = publish
    await exercise_install(hass, manager, installer, entity)
    async_fire_mqtt_message(hass, f"{DEVICE}/availability", '{"state":"offline"}')
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "unavailable"
    with pytest.raises(HomeAssistantError, match="offline"):
        await manager.action("activate", "stock")


async def test_old_zigbee2mqtt_firmware_keeps_legacy_theme_selector(hass, mqtt_mock):
    entry, sent = await setup_z2m(
        hass,
        mqtt_mock,
        devices(),
        {
            "heating_times": week(),
            "theme": "Stock",
            "themes": INVENTORY["themes"],
        },
    )
    manager = only(entry).runtime_data.themes
    assert not manager.inventory
    assert all("theme_install" not in payload for _, payload in sent)
    entity = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    assert "theme_inventory" not in hass.states.get(entity).attributes
    await hass.services.async_call("select", "select_option", {"entity_id": entity, "option": "Local"}, blocking=True)
    assert (f"{DEVICE}/set", {"theme": "Local"}) in sent


class MatterServer:
    def __init__(self, installer, *, capability=True, extension=True, mailbox=False):
        self.node = node()
        if capability:
            self.node.node_data.attributes[f"{MATTER_ENDPOINT}/29/1"] = [MATTER_CLUSTER] + (
                [MATTER_MAILBOX] if mailbox else []
            )
        self.paths = []
        self.wire = WireDevice(installer.request, 768, 768)
        self.extension = extension
        self.subscribers = []
        self.subscribe_events = MagicMock(side_effect=self.subscribe)
        self.write_attribute = AsyncMock(side_effect=self.write)
        self.read_attribute = AsyncMock(side_effect=self.read)

    def subscribe(self, callback, **filters):
        self.subscribers.append((callback, filters))
        return lambda: None

    async def write(self, node_id, path, frame):
        assert node_id == self.node.node_id
        self.paths.append(path)
        # Like the stock server: only a cluster it has a model for is writable.
        if path == f"{MATTER_ENDPOINT}/{MATTER_CLUSTER}/{REQUEST}":
            if not self.extension:
                raise KeyError(MATTER_CLUSTER)
        else:
            assert path == f"{MATTER_ENDPOINT}/{MATTER_MAILBOX}/{MAILBOX_OCTETS}"
        self.wire.write(frame)
        return [{"status": 0}]

    async def read(self, node_id, path):
        assert node_id == self.node.node_id
        if path.endswith(f"/{PROTOCOL}"):
            return {path: 1}
        assert path.endswith(f"/{RESPONSE}")
        return {path: base64.b64encode(self.wire.last).decode()}

    def offline(self):
        self.node.node_data.available = False
        for callback, filters in self.subscribers:
            if filters.get("event_filter") == EventType.NODE_UPDATED:
                callback(EventType.NODE_UPDATED, self.node.node_data)


async def setup_native(hass, transport, patcher, *, legacy=False):
    owner = MockConfigEntry(domain=transport)
    owner.add_to_hass(hass)
    identifier = (transport, IEEE if transport == "matter" else "00:12:4b:00:12:34:56:78")
    source = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id,
        identifiers={identifier},
        name="Hall",
    )
    data = {"device_id": source.id} if transport == "matter" else {"ieee": identifier[1]}
    if legacy:
        native = er.async_get(hass).async_get_or_create(
            "select",
            transport,
            "native-theme",
            config_entry=owner,
            device_id=source.id,
            original_name="Home screen theme",
            suggested_object_id="native_theme",
        )
        hass.states.async_set(native.entity_id, "Stock", {"options": ["Stock", "Local"]})
    entry = MockConfigEntry(domain="unfr0zen", data={"transport": transport, **data})
    entry.add_to_hass(hass)
    patcher.start()
    try:
        with patch(
            "custom_components.unfr0zen.calendar.async_start_calendars", side_effect=PlatformNotReady("offline")
        ):
            assert await hass.config_entries.async_setup(entry.entry_id)
        manager = only(entry).runtime_data.themes
        await wait_query(manager)
        await hass.async_block_till_done()
        entity = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
        return entry, manager, entity
    except BaseException:
        patcher.stop()
        raise


async def test_matter_vendor_attributes_over_compatible_server(hass):
    installer = Installer()
    server = MatterServer(installer)
    patcher = patch.object(MatterBackend, "_node", return_value=(server, server.node))
    entry, manager, entity = await setup_native(hass, "matter", patcher)
    try:
        assert entity is not None
        assert manager.inventory == installer.inventory
        await exercise_install(hass, manager, installer, entity)
        server.offline()
        await hass.async_block_till_done()
        assert hass.states.get(entity).state == "unavailable"
        with pytest.raises(HomeAssistantError, match="offline"):
            await manager.action("activate", "stock")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


@pytest.mark.parametrize("reports_revision", [True, False])
async def test_matter_reads_the_inventory_again_when_its_revision_changes_instead_of_polling(hass, reports_revision):
    installer = Installer()
    server = MatterServer(installer)
    path = f"{MATTER_ENDPOINT}/{MATTER_CLUSTER}/{REVISION}"
    if reports_revision:
        server.node.node_data.attributes[path] = 1
    patcher = patch.object(MatterBackend, "_node", return_value=(server, server.node))
    entry, manager, _ = await setup_native(hass, "matter", patcher)
    try:
        writes = len(server.paths)
        manager.transport._poll()
        await wait_query(manager)
        # Older firmware, without the revision, is still polled.
        assert (len(server.paths) > writes) != reports_revision
        writes = len(server.paths)
        revised = [c for c, f in server.subscribers if f.get("attr_path_filter") == path]
        assert [f["event_filter"] for _, f in server.subscribers if f.get("attr_path_filter") == path] == [
            EventType.ATTRIBUTE_UPDATED
        ]
        revised[0](EventType.ATTRIBUTE_UPDATED, (server.node.node_id, path, 2))
        await wait_query(manager)
        assert len(server.paths) > writes
        assert manager.transport.evented
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


async def test_stock_matter_server_deploys_through_the_unit_testing_mailbox(hass):
    installer = Installer()
    server = MatterServer(installer, extension=False, mailbox=True)
    patcher = patch.object(MatterBackend, "_node", return_value=(server, server.node))
    entry, manager, entity = await setup_native(hass, "matter", patcher)
    try:
        assert manager.inventory == installer.inventory
        await exercise_install(hass, manager, installer, entity)
        assert set(server.paths) == {f"{MATTER_ENDPOINT}/{MATTER_MAILBOX}/{MAILBOX_OCTETS}"}
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


async def test_stock_matter_server_reports_extension_requirement_without_deployment(hass, hass_ws_client):
    installer = Installer()
    server = MatterServer(installer, extension=False)
    patcher = patch.object(MatterBackend, "_node", return_value=(server, server.node))
    entry, manager, entity = await setup_native(hass, "matter", patcher, legacy=True)
    try:
        assert not manager.inventory and not manager.online
        assert manager.error == "theme_matter_unavailable"
        assert hass.states.get(entity).state == "Stock"
        assert hass.states.get(entity).attributes["theme_progress"]["error_key"] == "theme_matter_unavailable"
        assert not installer.requests
        client = await hass_ws_client(hass)
        await client.send_json_auto_id({"type": "unfr0zen/themes", "entity_id": entity, "op": "browse"})
        result = await client.receive_json()
        assert not result["success"] and result["error"]["translation_key"] == "theme_matter_unavailable"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


async def test_old_matter_firmware_does_not_probe_unknown_vendor_cluster(hass):
    installer = Installer()
    server = MatterServer(installer, capability=False)
    patcher = patch.object(MatterBackend, "_node", return_value=(server, server.node))
    entry, manager, entity = await setup_native(hass, "matter", patcher, legacy=True)
    try:
        assert not manager.inventory and manager.error is None
        assert hass.states.get(entity).state == "Stock"
        server.write_attribute.assert_not_awaited()
        server.read_attribute.assert_not_awaited()
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


def zha_cluster(installer):
    endpoint = MagicMock(endpoint_id=1)
    endpoint.device.ieee = t.EUI64.convert("00:12:4b:00:12:34:56:78")
    endpoint.device.available = True
    wire = WireDevice(installer.request, 57, 72)

    async def request(cluster, sequence, data, **kwargs):
        hdr, rest = foundation.ZCLHeader.deserialize(data)
        assert hdr.manufacturer == NEST_LABS
        if hdr.command_id == foundation.GeneralCommand.Read_Attributes:
            attr = int.from_bytes(rest[:2], "little")
            value = (
                foundation.TypeValue(type=0x20, value=t.uint8_t(1))
                if attr == PROTOCOL
                else foundation.TypeValue(type=0x41, value=t.LVBytes(wire.last))
            )
            assert attr in (PROTOCOL, RESPONSE)
            record = foundation.ReadAttributeRecord(attrid=attr, status=foundation.Status.SUCCESS, value=value)
            return foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Read_Attributes_rsp].schema(
                status_records=[record]
            )
        assert hdr.command_id == foundation.GeneralCommand.Write_Attributes
        decoded, _ = foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Write_Attributes].schema.deserialize(rest)
        record = decoded.attributes[0]
        assert record.attrid == REQUEST and record.value.type == 0x41
        wire.write(bytes(record.value.value))
        result = foundation.WriteAttributesStatusRecord(status=foundation.Status.SUCCESS)
        return foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Write_Attributes_rsp].schema(
            status_records=[result]
        )

    endpoint.request = AsyncMock(side_effect=request)
    return Cluster.from_id(endpoint, ZIGBEE_CLUSTER)


async def test_zha_vendor_attribute_deployment_and_unavailable_fallback(hass):
    installer = Installer()
    cluster = zha_cluster(installer)

    def find(_self, cluster_id=0x201):
        if cluster_id != ZIGBEE_CLUSTER:
            raise HomeAssistantError("cluster absent")
        return cluster

    patcher = patch.object(ZhaBackend, "_cluster", find)
    device_patcher = patch.object(ZhaBackend, "_device", return_value=cluster.endpoint.device)
    device_patcher.start()
    entry, manager, entity = await setup_native(hass, "zha", patcher)
    try:
        assert entity is not None
        assert manager.inventory == installer.inventory
        await exercise_install(hass, manager, installer, entity)
        cluster.endpoint.device.available = False
        manager.transport.refresh()
        await wait_query(manager)
        await hass.async_block_till_done()
        assert hass.states.get(entity).state == "unavailable"
        with pytest.raises(HomeAssistantError, match="offline"):
            await manager.action("activate", "stock")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()
        device_patcher.stop()


async def test_zha_reads_the_inventory_again_when_the_unit_reports_its_revision(hass):
    installer = Installer()
    cluster = zha_cluster(installer)

    def find(_self, cluster_id=0x201):
        if cluster_id != ZIGBEE_CLUSTER:
            raise HomeAssistantError("cluster absent")
        return cluster

    patcher = patch.object(ZhaBackend, "_cluster", find)
    device_patcher = patch.object(ZhaBackend, "_device", return_value=cluster.endpoint.device)
    device_patcher.start()
    entry, manager, _ = await setup_native(hass, "zha", patcher)
    try:
        transport = manager.transport
        with patch.object(type(transport), "_rpc", AsyncMock(return_value=installer.inventory)) as rpc_:
            transport._poll()
            await wait_query(manager)
            assert rpc_.await_count == 1, "polled before any report"
            cluster.listener_event("attribute_updated", REVISION, 2, None)
            await hass.async_block_till_done()
            await wait_query(manager)
            assert rpc_.await_count == 2
            transport._poll()
            await wait_query(manager)
            assert rpc_.await_count == 2, "polled although the unit reports its revision"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()
        device_patcher.stop()


async def test_old_zha_firmware_retains_legacy_select_without_cluster(hass):
    patcher = patch.object(ZhaBackend, "_cluster", side_effect=HomeAssistantError("cluster absent"))
    entry, manager, entity = await setup_native(hass, "zha", patcher, legacy=True)
    try:
        assert not manager.inventory and not manager.online and manager.error is None
        assert hass.states.get(entity).state == "Stock"
        assert hass.states.get(entity).attributes["options"] == ["Stock", "Local"]
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        patcher.stop()


async def test_zigbee2mqtt_inventory_query_keeps_inflight_status_correlation(hass):
    entry = MockConfigEntry(
        domain="unfr0zen",
        data={
            "transport": "zigbee2mqtt",
            "base": "zigbee2mqtt",
            "friendly_name": "Hallway",
            "ieee": IEEE,
        },
    )
    transport = MqttThemeTransport(hass, entry)
    with patch("custom_components.unfr0zen.theme_transport.mqtt.async_publish", new_callable=AsyncMock) as publish:
        await transport.send({"op": "begin", "job": "job"})
        expected = transport.request_id
        await transport.send({"op": "inventory"})
    assert transport.request_id == expected
    inventory_request = json.loads(publish.call_args.args[2])["theme_install"]
    assert inventory_request["op"] == "inventory" and inventory_request["request_id"] != expected
