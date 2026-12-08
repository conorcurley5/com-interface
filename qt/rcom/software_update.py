"""Unprivileged UI bridge to the independent, root-configured updater service."""
from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path


class SoftwareUpdates:
    actions = {"software_update", "software_update_refresh"}
    service = "rcom-update.service"

    def __init__(self, runner, controller=None, config=Path("/etc/rcom/update.json"),
                 status=Path("/var/lib/rcom-updates/status.json")):
        self.runner, self.controller = runner, controller
        self.config, self.status = config, status
        self.task = None
        self.request_error = ""
        self.state = dict(available=False, busy=False, phase="idle", repository="", branch="",
                          installedCommit="", message="", error="", reason="Checking update service…")

    async def refresh(self):
        if sys.platform != "linux":
            self.state.update(available=False, reason="Software updates run on the Raspberry Pi.")
            return
        values = json.loads(self.config.read_text())
        if not isinstance(values, dict) or not all(isinstance(values.get(k), str) for k in ("repository", "branch")):
            raise ValueError("Invalid /etc/rcom/update.json")
        output = await self.runner("systemctl", "show", self.service,
            "--property=LoadState,ActiveState,Result,Job", timeout=5)
        properties = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        available = properties.get("LoadState") == "loaded"
        job = (properties.get("Job") or "0").split()[0]
        active = properties.get("ActiveState") in {"active", "activating", "deactivating"} or job != "0"
        requesting = bool(self.task and not self.task.done())
        saved = {}
        try:
            saved = json.loads(self.status.read_text())
            if not isinstance(saved, dict):
                saved = {}
        except (OSError, ValueError):
            pass
        for key in ("phase", "message", "error", "installedCommit", "targetCommit", "startedAt", "finishedAt"):
            self.state[key] = saved.get(key, "")
        # A killed updater cannot leave the UI permanently stuck on "running".
        if not active and not requesting and (self.state["phase"] == "running" or properties.get("ActiveState") == "failed"):
            self.state.update(phase="failed", message="Software update did not finish.",
                              error=self.state["error"] or "Inspect journalctl -u rcom-update.service for details.")
        if active or requesting:
            self.state.update(phase="running", message=self.state["message"] if saved.get("phase") == "running" else "Starting software update…", error="")
        self.state.update(available=available, busy=active or requesting,
                          repository=values["repository"], branch=values["branch"],
                          reason="" if available else "Install the software update service on the Pi first.")
        if self.request_error and not active:
            self.state.update(phase="failed", message="Software update request failed.", error=self.request_error)

    def require_idle(self):
        if self.controller is None:
            raise ValueError("Instrument state is unavailable")
        snapshot = self.controller.snapshot()
        status = snapshot["status"]
        velocity = status.get("velocityActual")
        moving = type(velocity) in (int, float) and math.isfinite(velocity) and abs(velocity) > 1
        if (snapshot["busy"] or snapshot["stopping"] or status.get("busy") or status.get("moving")
                or snapshot["run"]["state"] not in {"idle", "completed", "cancelled", "interrupted", "faulted"}
                or moving):
            raise ValueError("Stop the instrument and recipe before updating")

    def dispatch(self, message):
        if self.state["busy"] or self.task and not self.task.done():
            raise ValueError("A software update request is already in progress")
        install = message["action"] == "software_update"
        if install:
            if not self.state["available"]:
                raise ValueError(self.state["reason"] or "Software updates are unavailable")
            self.require_idle()
        self.state.update(busy=True, error="")
        self.request_error = ""

        async def work():
            queued = False
            try:
                if install:
                    # Check again immediately before requesting the fixed unit.
                    self.require_idle()
                    await self.runner("systemctl", "--no-ask-password", "--no-block", "start", self.service, timeout=10)
                    queued = True
                await self.refresh()
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                self.request_error = str(exc)[:1000] or "Update request timed out"
                self.state.update(busy=queued, phase="failed", message="Software update status unavailable." if queued else "Software update request failed.", error=self.request_error)

        self.task = asyncio.create_task(work())
        return dict(accepted=True)

    async def run(self):
        while True:
            if not self.task or self.task.done():
                try:
                    await self.refresh()
                except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                    self.state.update(available=False,
                        reason="Software update setup is unavailable: " + (str(exc)[:500] or "request timed out"))
            await asyncio.sleep(2)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
