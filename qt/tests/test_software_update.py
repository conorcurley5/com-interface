"""Exercise update dispatch and restart recovery without systemd or root."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from rcom.software_update import SoftwareUpdates
from rcom.settings import HostSettings
from rcom.daemon import Server


class SoftwareUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "update.json"
        self.status = self.root / "status.json"
        self.config.write_text(json.dumps(dict(repository="https://github.com/org/repo.git", branch="main")))
        self.snapshot = dict(busy=False, stopping=False, status={}, run=dict(state="idle"))
        self.controller = SimpleNamespace(snapshot=lambda: self.snapshot, dispatch=AsyncMock(return_value={}))
        self.properties = "LoadState=loaded\nActiveState=inactive\nResult=success\nJob=0\n"
        self.calls = []
        async def runner(*args, **kwargs):
            self.calls.append(args)
            if "start" in args:
                self.properties = "LoadState=loaded\nActiveState=activating\nResult=success\nJob=123\n"
                return ""
            return self.properties
        self.updates = SoftwareUpdates(runner, self.controller, self.config, self.status)
        self.platform = patch("rcom.software_update.sys.platform", "linux")
        self.platform.start()
        self.addCleanup(self.platform.stop)
        await self.updates.refresh()

    async def asyncTearDown(self):
        await self.updates.close()

    async def test_fixed_service_starts_without_waiting_and_rejects_duplicate_clicks(self):
        self.updates.dispatch(dict(action="software_update", repository="untrusted", command="bad"))
        self.assertTrue(self.updates.state["busy"])
        with self.assertRaises(ValueError):
            self.updates.dispatch(dict(action="software_update"))
        await self.updates.task
        self.assertIn(("systemctl", "--no-ask-password", "--no-block", "start", "rcom-update.service"), self.calls)
        self.assertTrue(self.updates.state["busy"])
        # A new control service reads the result written by the independent updater.
        self.status.write_text(json.dumps(dict(phase="completed", message="Updated", installedCommit="abc123")))
        self.properties = "LoadState=loaded\nActiveState=inactive\nResult=success\nJob=0\n"
        restarted = SoftwareUpdates(self.updates.runner, self.controller, self.config, self.status)
        await restarted.refresh()
        self.assertFalse(restarted.state["busy"])
        self.assertEqual(restarted.state["installedCommit"], "abc123")
        self.assertEqual(restarted.state["phase"], "completed")

    async def test_motion_recipe_and_busy_state_refuse_updates_but_disconnected_idle_can_update(self):
        cases = [dict(busy=True), dict(stopping=True), dict(status=dict(velocityActual=-20)),
                 dict(status=dict(moving=True)), dict(run=dict(state="running")), dict(status=dict(busy=True))]
        for values in cases:
            original = self.snapshot
            self.snapshot = dict(original, **values)
            with self.assertRaises(ValueError):
                self.updates.dispatch(dict(action="software_update"))
            self.snapshot = original
        self.assertFalse(any("start" in call for call in self.calls))
        self.snapshot.update(online=False, canVerified=False)
        self.updates.dispatch(dict(action="software_update"))
        await self.updates.task

    async def test_failed_start_reports_error_across_subsequent_refreshes(self):
        original = self.updates.runner
        async def denied(*args, **kwargs):
            if "start" in args:
                raise RuntimeError("Access denied")
            return await original(*args, **kwargs)
        self.updates.runner = denied
        self.updates.dispatch(dict(action="software_update"))
        await self.updates.task
        await self.updates.refresh()
        self.assertFalse(self.updates.state["busy"])
        self.assertEqual(self.updates.state["error"], "Access denied")

    async def test_settled_noise_can_update_but_unsettled_or_above_tolerance_cannot(self):
        self.snapshot.update(config=dict(standstill_tolerance=5), standstill=dict(settled=False))
        self.snapshot["status"] = dict(velocityActual=3)
        with self.assertRaisesRegex(ValueError, "settle"):
            self.updates.require_idle()
        self.snapshot["standstill"]["settled"] = True
        for speed in (-3, 3, 5):
            self.snapshot["status"]["velocityActual"] = speed
            self.updates.require_idle()
        self.snapshot["status"]["velocityActual"] = 6
        with self.assertRaisesRegex(ValueError, "Stop"):
            self.updates.require_idle()

    async def test_aborted_updater_does_not_leave_ui_busy_forever(self):
        self.status.write_text(json.dumps(dict(phase="running", message="Installing")))
        self.properties = "LoadState=loaded\nActiveState=failed\nResult=timeout\nJob=0\n"
        await self.updates.refresh()
        self.assertFalse(self.updates.state["busy"])
        self.assertEqual(self.updates.state["phase"], "failed")
        self.assertTrue(self.updates.state["error"])

    async def test_update_blocks_new_control_commands_but_stop_remains_available(self):
        settings = HostSettings(self.root)
        settings.updates = self.updates
        self.updates.state["busy"] = True
        server = Server(self.controller, settings)
        requests = asyncio.StreamReader()
        requests.feed_data(b'{"id":1,"action":"speed","value":100}\n{"id":2,"action":"stop"}\n')
        requests.feed_eof()
        class Writer:
            def __init__(self): self.messages = []
            def write(self, data): self.messages.append(json.loads(data))
            async def drain(self): pass
            def close(self): pass
            async def wait_closed(self): pass
        writer = Writer()
        try:
            await server.client(requests, writer)
            self.controller.dispatch.assert_awaited_once_with(dict(id=2, action="stop"))
            self.assertFalse(writer.messages[1]["ok"])
            self.assertTrue(writer.messages[2]["ok"])
        finally:
            await settings.close()


if __name__ == "__main__":
    unittest.main()
