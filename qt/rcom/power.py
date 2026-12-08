"""Confirmed Pi power-off, with motion stopped before asking logind to shut down."""
from __future__ import annotations

import asyncio
import logging
import shutil
import sys
import time

LOG = logging.getLogger(__name__)


class PowerSettings:
    actions = {"system_shutdown"}

    def __init__(self, controller, runner, blocked=lambda: ""):
        self.controller, self.runner, self.blocked = controller, runner, blocked
        available = sys.platform == "linux" and bool(shutil.which("busctl"))
        self.state = dict(available=available,busy=False,requested=False,phase="idle",error="",
                          reason="" if available else "Shutdown is available on the Raspberry Pi with systemd.")
        self.task = None

    def dispatch(self, message):
        c = self.controller
        if not self.state["available"] or c is None:
            raise ValueError(self.state["reason"] or "Instrument control is unavailable")
        if self.state["busy"]:
            raise ValueError("Shutdown is already in progress")
        reason = self.blocked()
        if reason:
            raise ValueError(reason)
        if c.maintenance:
            raise ValueError("Finish the current maintenance operation before shutting down")
        if not c.online and message.get("offlineStopConfirmed") is not True:
            raise ValueError("Controller is offline. Confirm that the instrument is physically stopped before shutting down.")
        previous = c.maintenance
        c.maintenance = "shutdown"
        self.state.update(busy=True,error="",phase="stopping")
        async def work():
            try:
                LOG.info("Instrument shutdown requested")
                deadline=time.monotonic()+30
                while c.stopping:
                    if time.monotonic()>deadline:
                        raise RuntimeError("Wait for the current stop operation before shutting down")
                    await asyncio.sleep(.1)
                if c.online:
                    await c.stop()
                else:
                    # No motion request may survive an offline operator shutdown.
                    operation = c.operation
                    if operation and not operation.done():
                        operation.cancel()
                        await asyncio.gather(operation,return_exceptions=True)
                    if c.online:
                        await c.stop()
                    else:
                        LOG.warning("Shutdown with controller offline; operator confirmed physical standstill")
                self.state["phase"] = "powering_off"
                await self.runner("busctl","--system","call","org.freedesktop.login1",
                    "/org/freedesktop/login1","org.freedesktop.login1.Manager","PowerOff","b","false",timeout=20)
                self.state["requested"] = True
                LOG.info("Pi power-off accepted by systemd-logind")
            except Exception as exc:
                self.state.update(error="Shutdown failed: "+str(exc),phase="failed")
                LOG.error("%s",self.state["error"])
            finally:
                if not self.state["requested"]:
                    self.state["busy"] = False
                    c.maintenance = previous
                    c.recovery_required = True
        self.task = asyncio.create_task(work())
        return dict(accepted=True)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
