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
        self.remote = "a"*40+"\trefs/heads/main\n"
        async def runner(*args, **kwargs):
            self.calls.append(args)
            if "ls-remote" in args:
                self.assertEqual(kwargs["environment"]["GIT_TERMINAL_PROMPT"], "0")
                self.assertEqual(kwargs["timeout"], 15)
                return self.remote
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

    async def check(self):
        self.updates.dispatch(dict(action="software_update_check", repository="untrusted", branch="ignored"))
        await self.updates.check_task

    async def test_matching_and_different_commits_are_compared_without_installing(self):
        for installed, comparison in (("a"*40, "up_to_date"), ("b"*40, "update_available")):
            self.status.write_text(json.dumps(dict(installedCommit=installed)))
            await self.check()
            self.assertEqual(self.updates.state["latestCommit"], "a"*40)
            self.assertEqual(self.updates.state["comparison"], comparison)
            self.assertEqual(self.updates.state["updateAvailable"], comparison == "update_available")
            self.assertTrue(self.updates.state["checkedAt"])
            self.assertFalse(self.updates.state["busy"])
        self.assertFalse(any("start" in call for call in self.calls))
        request = next(call for call in self.calls if "ls-remote" in call)
        self.assertEqual(request[-2:], ("https://github.com/org/repo.git", "refs/heads/main"))

    async def test_unknown_installed_version_is_never_reported_as_current(self):
        await self.check()
        self.assertEqual(self.updates.state["comparison"], "installed_unknown")
        self.assertIsNone(self.updates.state["updateAvailable"])
        self.assertEqual(self.updates.state["latestCommit"], "a"*40)

    async def test_failed_check_keeps_install_available_and_error_survives_status_polling(self):
        self.status.write_text(json.dumps(dict(installedCommit="a"*40)))
        await self.check()
        original = self.updates.runner
        async def offline(*args, **kwargs):
            if "ls-remote" in args:
                raise asyncio.TimeoutError()
            return await original(*args, **kwargs)
        self.updates.runner = offline
        await self.check()
        await self.updates.refresh()
        self.assertEqual(self.updates.state["comparison"], "error")
        self.assertIsNone(self.updates.state["updateAvailable"])
        self.assertTrue(self.updates.state["checkError"])
        self.assertEqual(self.updates.state["latestCommit"], "a"*40)
        self.assertTrue(self.updates.state["available"])
        self.assertFalse(self.updates.state["busy"])
        self.assertEqual(self.updates.state["error"], "")

    async def test_empty_or_invalid_remote_response_cannot_report_up_to_date(self):
        for output in ("", "garbage\trefs/heads/main", "a"*40+"\trefs/heads/another"):
            self.remote = output
            await self.check()
            self.assertEqual(self.updates.state["comparison"], "error")
            self.assertTrue(self.updates.state["checkError"])

    async def test_check_does_not_lock_motion_and_duplicate_checks_are_refused(self):
        release = asyncio.Event()
        original = self.updates.runner
        async def slow(*args, **kwargs):
            if "ls-remote" in args:
                await release.wait()
            return await original(*args, **kwargs)
        self.updates.runner = slow
        self.snapshot.update(busy=True, status=dict(velocityActual=500), run=dict(state="running"))
        self.updates.dispatch(dict(action="software_update_check"))
        try:
            self.assertTrue(self.updates.state["checking"])
            self.assertFalse(self.updates.state["busy"])
            with self.assertRaisesRegex(ValueError, "check"):
                self.updates.dispatch(dict(action="software_update_check"))
            with self.assertRaisesRegex(ValueError, "check"):
                self.updates.dispatch(dict(action="software_update"))
        finally:
            release.set()
            await self.updates.check_task
        self.assertFalse(self.updates.state["checking"])
        self.assertFalse(any("start" in call for call in self.calls))

    async def test_local_refresh_recompares_after_install_without_polling_github(self):
        self.status.write_text(json.dumps(dict(installedCommit="b"*40)))
        await self.check()
        self.assertEqual(self.updates.state["comparison"], "update_available")
        self.status.write_text(json.dumps(dict(installedCommit="a"*40, phase="completed")))
        await self.updates.refresh()
        await self.updates.refresh()
        self.assertEqual(self.updates.state["comparison"], "up_to_date")
        self.assertEqual(sum("ls-remote" in call for call in self.calls), 1)
        self.config.write_text(json.dumps(dict(repository="https://github.com/org/repo.git", branch="release")))
        await self.updates.refresh()
        self.assertEqual(self.updates.state["comparison"], "unchecked")
        self.assertEqual(self.updates.state["latestCommit"], "")

    async def test_storage_transfer_does_not_block_read_only_update_checks(self):
        settings = HostSettings(self.root)
        settings.updates = self.updates
        settings.storage.state["busy"] = True
        try:
            settings.dispatch(dict(action="software_update_check"))
            await self.updates.check_task
            self.assertEqual(self.updates.state["latestCommit"], "a"*40)
        finally:
            await settings.close()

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
