"""Bounded binary RPC framing used by Matter and Zigbee theme attributes."""

import asyncio
from collections.abc import Awaitable, Callable
import json
import secrets
import struct

from homeassistant.exceptions import HomeAssistantError

PUSH = 0x01
POLL = 0x02
WIRE_ERROR = 0x7F
MAX_REQUEST = 24 * 1024
MAX_RESPONSE = 65535
WIRE_ERRORS = {
    1: "malformed request",
    2: "busy",
    3: "unknown token",
    4: "offset conflict",
    5: "request too large",
}


async def rpc(
    exchange: Callable[[bytes], Awaitable[bytes]], request: dict, request_size: int, response_size: int
) -> dict:
    """Send and receive one JSON operation, retrying identical wire frames."""
    data = json.dumps(request, separators=(",", ":")).encode()
    if len(data) > MAX_REQUEST:
        raise HomeAssistantError("Theme request is too large")
    token = secrets.randbits(32) or 1

    async def matched(frame: bytes, op: int, accept: Callable[[bytes], bool]) -> bytes:
        attempts = 0
        while attempts < 3:
            try:
                reply = await exchange(frame)
            except HomeAssistantError, TimeoutError:
                attempts += 1
                if attempts == 3:
                    raise
                continue
            if len(reply) < 5 or len(reply) > response_size or int.from_bytes(reply[1:5], "little") != token:
                attempts += 1
                continue
            if reply[0] == WIRE_ERROR:
                code = reply[5] if len(reply) == 6 else 1
                if code == 2:
                    # A previous RPC may still be finishing on the thermostat.
                    # The caller's operation timeout bounds these polls.
                    await asyncio.sleep(0.25)
                    continue
                raise HomeAssistantError(f"Theme transport rejected request: {WIRE_ERRORS.get(code, code)}")
            if reply[0] == op and accept(reply):
                return reply
            attempts += 1
        raise HomeAssistantError("No matching theme transport response. Retry the operation.")

    fragment_size = request_size - 8
    for offset in range(0, len(data), fragment_size):
        fragment = data[offset : offset + fragment_size]
        end = offset + len(fragment)
        packet = struct.pack("<BIHB", PUSH, token, offset, end == len(data)) + fragment
        await matched(
            packet, PUSH, lambda reply, end=end: len(reply) == 7 and int.from_bytes(reply[5:7], "little") == end
        )

    received = bytearray()
    total = None
    while total is None or len(received) < total:
        offset = len(received)
        reply = await matched(
            struct.pack("<BIH", POLL, token, offset),
            POLL,
            lambda reply, offset=offset: len(reply) >= 10 and int.from_bytes(reply[8:10], "little") == offset,
        )
        _, _, state, size, _ = struct.unpack("<BIBHH", reply[:10])
        fragment = reply[10:]
        if state == 0 and size == 0 and not fragment and not received:
            await asyncio.sleep(0.2)
            continue
        if (
            state != 1
            or not 0 < size <= MAX_RESPONSE
            or (total is not None and total != size)
            or not fragment
            or len(received) + len(fragment) > size
        ):
            raise HomeAssistantError("Invalid theme transport response")
        total = size
        received.extend(fragment)
    try:
        value = json.loads(received)
    except ValueError, TypeError:
        raise HomeAssistantError("Invalid theme transport JSON response") from None
    if not isinstance(value, dict):
        raise HomeAssistantError("Invalid theme transport response")
    return value
