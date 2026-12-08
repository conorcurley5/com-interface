from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable

LOG = logging.getLogger(__name__)
MAX_LINE = 16384


def reject_constant(value):
    raise ValueError(f"Non-JSON numeric constant: {value}")


class DeviceError(RuntimeError):
    pass


class JsonLines:
    """Bound memory and discard an entire oversized frame until newline."""

    def __init__(self):
        self.buffer = bytearray()
        self.discard = False
        self.invalid_frames = 0
        self.oversized_frames = 0

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        messages = []
        for byte in data:
            if byte == 10:
                if not self.discard and self.buffer:
                    try:
                        message = json.loads(self.buffer, parse_constant=reject_constant)
                        if isinstance(message, dict):
                            messages.append(message)
                        else:
                            self.invalid_frames += 1
                    except (ValueError, UnicodeError):
                        self.invalid_frames += 1
                        LOG.warning("Ignored malformed serial frame")
                self.buffer.clear()
                self.discard = False
            elif not self.discard:
                self.buffer.append(byte)
                if len(self.buffer) > MAX_LINE:
                    self.oversized_frames += 1
                    self.buffer.clear()
                    self.discard = True
        return messages


class SerialDevice:
    """One serial owner. No motion retries. Independent priority stop request."""

    simulated = False

    def __init__(self, port: str, baud: int, on_status: Callable, on_link: Callable):
        self.port, self.baud = port, baud
        self.on_status, self.on_link = on_status, on_link
        self.serial = None
        self.pending: dict[int, asyncio.Future] = {}
        self.next_id = 1
        self.lock = asyncio.Lock()
        self.last_status = 0.0
        self.online = False
        self._stop = False
        self.reconnect_requested = False
        self.suspended = False
        self.resumed = asyncio.Event()
        self.resumed.set()

    def suspend(self):
        self.suspended = True
        self.resumed.clear()
        self.close_link("Serial connection paused for firmware update")

    def resume(self):
        self.suspended = False
        self.resumed.set()

    def reconfigure(self, port: str, baud: int):
        self.port, self.baud = port, baud
        self.reconnect_requested = True

    def close_link(self, reason: str):
        self.online = False
        self.last_status = 0
        if self.serial:
            self.serial.close()
            self.serial = None
        for future in self.pending.values():
            if not future.done():
                future.set_exception(DeviceError(reason))
        self.pending.clear()
        self.on_link(False, reason)

    async def run(self):
        import serial

        backoff = 0.5
        try:
            while not self._stop:
                await self.resumed.wait()
                try:
                    self.reconnect_requested = False
                    self.serial = serial.Serial(self.port, self.baud, timeout=0, write_timeout=0.5,
                                                exclusive=True)
                    # Assert CDC connection for the ESP32's waitForSerialConnection().
                    self.serial.dtr = True
                    self.serial.reset_input_buffer()
                    parser = JsonLines()
                    self.last_status = 0
                    self.on_link(False, "Synchronising with controller…")
                    poll = 0.0
                    opened = time.monotonic()
                    previous_pump = opened
                    last_rx = None
                    max_pump_gap = 0.0
                    rx_bytes = rx_frames = polls = 0
                    invalid_at_status = oversized_at_status = 0
                    # A request can close the link after a timeout or failed
                    # write while this pump is asleep. Reconnect in that case.
                    while not self._stop and self.serial is not None:
                        if self.reconnect_requested:
                            raise DeviceError("Serial settings changed; reconnecting")
                        now = time.monotonic()
                        max_pump_gap = max(max_pump_gap, now - previous_pump)
                        previous_pump = now
                        data = self.serial.read(4096)
                        if data:
                            last_rx = now
                            rx_bytes += len(data)
                        for message in parser.feed(data):
                            rx_frames += 1
                            if message.get("type") == "boot":
                                raise DeviceError("Controller restarted; motion state is unknown")
                            if message.get("type") == "status" or isinstance(message.get("status"), dict):
                                self.last_status = now
                                self.on_status(message.get("status", message))
                                rx_bytes = rx_frames = polls = 0
                                invalid_at_status = parser.invalid_frames
                                oversized_at_status = parser.oversized_frames
                                max_pump_gap = 0.0
                                if not self.online:
                                    self.online = True
                                    backoff = 0.5
                                    self.on_link(True, "Controller connected")
                            ident = message.get("id")
                            future = self.pending.get(ident) if type(ident) is int else None
                            if future and not future.done() and type(message.get("ok")) is bool:
                                if message["ok"]:
                                    future.set_result(message)
                                else:
                                    future.set_exception(DeviceError(": ".join(str(message[k]) for k in
                                        ("error", "reason", "message") if message.get(k))))
                        if now - poll >= 0.2:
                            # Status is permitted by firmware while a command is busy.
                            self.write({"id": 0, "cmd": "get_status"})
                            polls += 1
                            poll = now
                        if now - (self.last_status or opened) > 3:
                            LOG.error(
                                "Serial telemetry timeout on %s: session_age=%.2fs "
                                "status_age=%.2fs rx_age=%s bytes_since_status=%d "
                                "json_frames_since_status=%d invalid_frames_since_status=%d "
                                "oversized_frames_since_status=%d polls_since_status=%d "
                                "max_pump_gap=%.2fs",
                                self.port, now - opened, now - (self.last_status or opened),
                                "never" if last_rx is None else f"{now - last_rx:.2f}s",
                                rx_bytes, rx_frames, parser.invalid_frames - invalid_at_status,
                                parser.oversized_frames - oversized_at_status, polls, max_pump_gap)
                            raise DeviceError("Controller telemetry timed out; state is unknown")
                        await asyncio.sleep(0.02)
                except (OSError, DeviceError, serial.SerialException) as exc:
                    self.close_link(str(exc))
                if not self._stop:
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 5)
        finally:
            self.close_link("Control service stopped")

    def write(self, payload: dict):
        if self.serial is None:
            raise DeviceError("Controller disconnected")
        data = (json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if len(data) > 1024:
            raise DeviceError("Command exceeds firmware frame limit")
        if self.serial.write(data) != len(data):
            self.close_link("Incomplete serial write; command outcome is unknown")
            raise DeviceError("Incomplete serial write; command outcome is unknown")

    async def request(self, cmd: str, *, timeout: float = 35, priority: bool = False, **params):
        async def execute():
            if not self.online:
                raise DeviceError("Controller disconnected")
            ident = self.next_id
            self.next_id += 1
            future = asyncio.get_running_loop().create_future()
            self.pending[ident] = future
            try:
                if cmd not in ("get_status", "sdo_read"):
                    LOG.info("Drive request id=%s cmd=%s parameters=%s", ident, cmd, params)
                self.write({"id": ident, "cmd": cmd, **params})
                result = await asyncio.wait_for(future, timeout)
                if cmd not in ("get_status", "sdo_read"):
                    LOG.info("Drive result id=%s cmd=%s response=%s", ident, cmd, result)
                return result
            except asyncio.TimeoutError as exc:
                self.close_link(f"{cmd} timed out; command outcome is unknown")
                raise DeviceError(f"{cmd} timed out; motion will not be retried") from exc
            except OSError as exc:
                self.close_link(str(exc))
                raise DeviceError(str(exc)) from exc
            finally:
                self.pending.pop(ident, None)
                if future.done() and not future.cancelled():
                    future.exception()  # Consume errors if write failed before awaiting it.
        if priority:
            return await execute()
        async with self.lock:
            return await execute()
