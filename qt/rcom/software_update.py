"""Unprivileged UI bridge to the independent, root-configured updater service."""
from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from .standstill import require_update_idle


class SoftwareUpdates:
    actions = {"software_update", "software_update_refresh", "software_update_check"}
    service = "rcom-update.service"

    def __init__(self, runner, controller=None, config=Path("/etc/rcom/update.json"),
                 status=Path("/var/lib/rcom-updates/status.json")):
        self.runner, self.controller = runner, controller
        self.config, self.status = config, status
        self.task = None
        self.check_task = None
        self.source = None
        self.request_error = ""
        self.state = dict(available=False, busy=False, phase="idle", repository="", branch="",
                          installedCommit="", message="", error="", reason="Checking update service…",
                          checking=False, latestCommit="", comparison="unchecked", updateAvailable=None,
                          checkedAt="", checkError="")

    def compare_commits(self):
        if self.state["checking"] or self.state["checkError"] or not self.state["latestCommit"]:
            return
        installed = self.state["installedCommit"]
        if not installed:
            self.state.update(comparison="installed_unknown", updateAvailable=None)
        else:
            different = installed != self.state["latestCommit"]
            self.state.update(comparison="update_available" if different else "up_to_date", updateAvailable=different)

    async def check_latest(self):
        try:
            await self.refresh()
            if sys.platform != "linux":
                raise ValueError("Software update checks run on the Raspberry Pi.")
            if self.state["busy"]:
                raise ValueError("Wait for the current software update to finish")
            source = (self.state["repository"], self.state["branch"])
            repository, branch = source
            if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?", repository):
                raise ValueError("Configure an HTTPS GitHub repository without embedded credentials")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch):
                raise ValueError("Invalid update branch")
            output = await self.runner("git", "-c", "credential.interactive=false", "ls-remote", "--refs", "--",
                repository, "refs/heads/"+branch, timeout=15,
                environment=dict(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never"))
            matches = [line.split() for line in output.splitlines()]
            commits = [row[0].lower() for row in matches if len(row) == 2 and row[1] == "refs/heads/"+branch
                       and re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", row[0])]
            if len(commits) != 1:
                raise ValueError(f"Could not find branch '{branch}' on GitHub")
            if source != (self.state["repository"], self.state["branch"]):
                raise ValueError("The update source changed; check for updates again")
            self.state.update(latestCommit=commits[0], checkedAt=datetime.now(timezone.utc).isoformat(), checkError="")
        except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
            self.state.update(comparison="error", updateAvailable=None,
                              checkError=str(exc)[:1000] or "Update check timed out")
        finally:
            self.state["checking"] = False
        self.compare_commits()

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
        source = (values["repository"], values["branch"])
        if self.source != source:
            self.source = source
            self.state.update(latestCommit="", checkedAt="", updateAvailable=None, checkError="",
                              comparison="checking" if self.state["checking"] else "unchecked")
        self.compare_commits()
        if self.request_error and not active:
            self.state.update(phase="failed", message="Software update request failed.", error=self.request_error)

    def require_idle(self):
        if self.controller is None:
            raise ValueError("Instrument state is unavailable")
        require_update_idle(self.controller.snapshot())

    def dispatch(self, message):
        if message["action"] == "software_update_check":
            if self.state["busy"]:
                raise ValueError("Wait for the current software update to finish")
            if self.check_task and not self.check_task.done():
                raise ValueError("An update check is already in progress")
            self.state.update(checking=True, comparison="checking", updateAvailable=None, checkError="")
            self.check_task = asyncio.create_task(self.check_latest())
            return dict(accepted=True)
        if self.state["busy"] or self.task and not self.task.done():
            raise ValueError("A software update request is already in progress")
        install = message["action"] == "software_update"
        if install:
            if self.state["checking"]:
                raise ValueError("Wait for the update check to finish")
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
        tasks = [task for task in (self.task, self.check_task) if task and not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
