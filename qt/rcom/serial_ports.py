"""Enumerate serial ports without opening them or disturbing the controller."""
from __future__ import annotations

import asyncio
from pathlib import Path


def enumerate_ports(comports=None, alias_root=Path("/dev/serial")):
    if comports is None:
        from serial.tools.list_ports import comports
    aliases = {}
    for folder in ("by-id", "by-path"):
        for link in sorted((alias_root / folder).glob("*")):
            try:
                if link.is_symlink():
                    aliases.setdefault(str(link.resolve(strict=True)), []).append(str(link))
            except (OSError, RuntimeError):
                continue
    result, seen = [], set()
    for port in sorted(comports(), key=lambda p: p.device):
        device = port.device
        canonical = str(Path(device).resolve())
        if canonical in seen:
            continue
        seen.add(canonical)
        links = aliases.get(canonical, [])
        stable = next((link for link in links if Path(link).parent.name == "by-id"), device)
        description = port.description if port.description and port.description != "n/a" else "Serial port"
        result.append(dict(path=stable, device=device, description=description,
            label=f"{description} · {device}", aliases=list(dict.fromkeys([device, canonical, *links])),
            vid=getattr(port, "vid", None), pid=getattr(port, "pid", None),
            serialNumber=getattr(port, "serial_number", None), location=getattr(port, "location", None)))
    return result


class SerialPorts:
    def __init__(self, discover=enumerate_ports):
        self.discover = discover
        self.state = dict(ports=[], busy=False, reason="Checking serial ports…")
        self.task = None

    async def refresh(self):
        if self.state["busy"]:
            return
        self.state["busy"] = True
        try:
            ports = await asyncio.to_thread(self.discover)
            self.state.update(ports=ports, reason="" if ports else "No serial ports detected. Connect the controller and refresh.")
        except (ImportError, OSError, RuntimeError) as exc:
            self.state.update(ports=[], reason=f"Could not list serial ports: {exc}")
        finally:
            self.state["busy"] = False

    def dispatch(self):
        if not self.state["busy"] and (not self.task or self.task.done()):
            self.task = asyncio.create_task(self.refresh())
        return dict(accepted=True)

    async def run(self):
        while True:
            await self.refresh()
            await asyncio.sleep(5)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
