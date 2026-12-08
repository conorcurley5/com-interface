"""Firmware workflow fixtures: never build firmware or open a real serial port."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from rcom.config import Config
from rcom.controller import Controller
from rcom.firmware_update import FirmwareUpdates, load_config, port_identity
from rcom.protocol import DeviceError, SerialDevice
from rcom.recipes import RecipeStore
from rcom.settings import HostSettings


CONFIG = dict(repository="https://github.com/conorcurley5/rcom-device.git", branch="main",
              environment="esp32-s3-devkitc-1", project=".")
COMMIT = "a" * 40


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "firmware.json"
        self.config.write_text(json.dumps(CONFIG))
        self.pio = self.root / "pio"
        self.pio.touch(mode=0o755)
        self.controller = Controller(Config(), RecipeStore(self.root / "recipes", Config()))
        self.device = SerialDevice("runtime-fixture", 115200, self.controller.on_status, self.controller.on_link)
        self.controller.device = self.device
        self.controller.stop = AsyncMock()
        self.current_ports = [dict(device="/dev/ttyACM0", path="/dev/serial/by-id/esp", label="ESP32-S3 · /dev/ttyACM0",
                                   vid=0x303A, pid=0x1001, serialNumber="module-1", location="usb-1")]
        self.calls = []
        self.fail_upload = False
        self.fail_build = False

        async def runner(*args, **kwargs):
            self.calls.append(tuple(str(a) for a in args))
            if "clone" in args:
                path = Path(args[-1])
                path.mkdir(parents=True)
                (path / "platformio.ini").write_text("[env:esp32-s3-devkitc-1]\n")
            if "rev-parse" in args:
                return COMMIT
            if args[0] == self.pio:
                if "upload" in args:
                    self.assertTrue(self.device.suspended)
                    self.assertIsNone(self.device.serial)
                    if self.fail_upload:
                        raise RuntimeError("Upload failed")
                elif self.fail_build:
                    raise RuntimeError("Compile failed")
            return ""
        self.updater = FirmwareUpdates(self.root, self.controller, self.config, self.pio,
                                       discover=lambda: list(self.current_ports), runner=runner)
        self.config_patch = patch("rcom.firmware_update.load_config", return_value=dict(CONFIG))
        self.config_mock = self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.platform = patch("rcom.firmware_update.sys.platform", "linux")
        self.platform.start()
        self.addCleanup(self.platform.stop)
        self.updater.setup()

    async def asyncTearDown(self):
        await self.updater.close()

    async def action(self, action, **values):
        self.updater.dispatch(dict(action=action, **values))
        if self.updater.task:
            await self.updater.task

    async def prepared(self):
        await self.action("firmware_prepare", physicalStopped=True)
        self.assertEqual(self.updater.state["phase"], "bootloader")
        self.assertTrue(self.device.suspended)

    async def test_complete_download_build_select_flash_reset_and_reconnect(self):
        self.controller.online = True
        self.device.online = True
        close = SimpleNamespace(close=lambda: None)
        self.device.serial = close
        await self.prepared()
        self.assertIsNone(self.device.serial)
        self.assertEqual(self.controller.stop.await_count, 2)
        self.assertEqual(self.updater.state["commit"], COMMIT)
        with self.assertRaises(ValueError):
            self.updater.dispatch(dict(action="firmware_flash", portId="arbitrary"))
        await self.action("firmware_ports")
        await self.action("firmware_flash", portId=self.updater.state["ports"][0]["id"])
        self.assertEqual(self.updater.state["phase"], "reset")
        self.assertEqual(self.updater.state["uploadedCommit"], COMMIT)
        self.assertTrue(self.device.suspended)
        upload = next(call for call in self.calls if "upload" in call)
        self.assertEqual(upload[-2:], ("--upload-port", "/dev/ttyACM0"))
        self.assertIn("nobuild", upload)
        self.assertEqual(sum("clone" in call for call in self.calls), 1)
        # Firmware resumes on its normal configured port, never the bootloader port.
        self.controller.online = True
        await self.action("firmware_reconnect")
        self.assertFalse(self.device.suspended)
        self.assertEqual(self.device.port, "runtime-fixture")
        self.assertFalse(self.updater.state["active"])
        self.assertEqual(self.updater.state["phase"], "completed")
        self.assertTrue(self.controller.recovery_required)

    async def test_preparation_refuses_motion_and_requires_physical_standstill_confirmation(self):
        with self.assertRaisesRegex(ValueError, "Confirm"):
            self.updater.dispatch(dict(action="firmware_prepare"))
        for changes in (dict(velocityActual=100), dict(busy=True), dict(moving=True)):
            self.controller.status = changes
            with self.assertRaisesRegex(ValueError, "Stop"):
                self.updater.dispatch(dict(action="firmware_prepare", physicalStopped=True))
        self.assertFalse(self.calls)

    async def test_build_failure_retains_serial_and_releases_motion_reservation(self):
        self.fail_build = True
        await self.action("firmware_prepare", physicalStopped=True)
        self.assertFalse(self.device.suspended)
        self.assertFalse(self.updater.state["active"])
        self.assertEqual(self.controller.maintenance, "")
        self.assertIn("Compile failed", self.updater.state["error"])

    async def test_preparation_timeout_keeps_cached_packages_and_allows_explicit_retry(self):
        cached = self.updater.root / "platformio" / "packages" / "toolchain-fixture" / "compiler"
        cached.parent.mkdir(parents=True)
        cached.write_text("installed package")
        runner = self.updater.runner

        async def timeout_build(*args, **kwargs):
            if args[0] == self.pio:
                raise asyncio.TimeoutError()
            return await runner(*args, **kwargs)

        self.updater.runner = timeout_build
        await self.action("firmware_prepare", physicalStopped=True)
        self.assertEqual(self.updater.state["phase"], "failed")
        self.assertFalse(self.updater.state["active"])
        self.assertFalse(self.updater.state["busy"])
        self.assertFalse(self.device.suspended)
        self.assertEqual(self.controller.maintenance, "")
        self.assertIn("timed out", self.updater.state["error"])
        self.assertEqual(cached.read_text(), "installed package")
        self.assertFalse(any("upload" in call for call in self.calls))

        self.updater.runner = runner
        await self.prepared()
        self.assertEqual(cached.read_text(), "installed package")
        self.assertEqual(sum("clone" in call for call in self.calls), 2)

    async def test_cancel_preparation_waits_for_cleanup_keeps_cache_and_allows_retry(self):
        started = asyncio.Event()
        cleanup_started = asyncio.Event()
        finish_cleanup = asyncio.Event()
        cached = self.updater.root / "platformio" / "packages" / "toolchain-fixture" / "compiler"
        cached.parent.mkdir(parents=True)
        cached.write_text("installed package")
        runner = self.updater.runner

        async def downloading(*args, **kwargs):
            if args[0] != self.pio:
                return await runner(*args, **kwargs)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup_started.set()
                await finish_cleanup.wait()

        self.updater.runner = downloading
        self.updater.dispatch(dict(action="firmware_prepare", physicalStopped=True))
        await asyncio.wait_for(started.wait(), 1)
        preparation = self.updater.task
        self.updater.dispatch(dict(action="firmware_cancel"))
        await asyncio.wait_for(cleanup_started.wait(), 1)
        self.assertEqual(self.updater.state["phase"], "cancelling")
        self.assertTrue(self.updater.state["busy"])
        self.assertTrue(self.updater.state["active"])
        self.assertEqual(self.controller.maintenance, "firmware")
        with self.assertRaises(ValueError):
            self.updater.dispatch(dict(action="firmware_prepare", physicalStopped=True))
        finish_cleanup.set()
        await self.updater.task
        self.assertTrue(preparation.cancelled())
        self.assertEqual(self.updater.state["phase"], "cancelled")
        self.assertFalse(self.updater.state["active"])
        self.assertFalse(self.updater.state["busy"])
        self.assertEqual(self.updater.state["error"], "")
        self.assertEqual(self.controller.maintenance, "")
        self.assertFalse(self.device.suspended)
        self.assertEqual(cached.read_text(), "installed package")
        self.assertFalse(any("upload" in call for call in self.calls))
        self.updater.runner = runner
        await self.prepared()
        self.assertEqual(cached.read_text(), "installed package")

    async def test_preparation_can_be_cancelled_before_task_starts(self):
        self.updater.dispatch(dict(action="firmware_prepare", physicalStopped=True))
        self.updater.dispatch(dict(action="firmware_cancel"))
        await self.updater.task
        self.assertEqual(self.updater.state["phase"], "cancelled")
        self.assertFalse(self.updater.state["active"])
        self.assertFalse(self.calls)

    async def test_cancel_is_refused_outside_preparation(self):
        with self.assertRaisesRegex(ValueError, "Only firmware download/build"):
            self.updater.dispatch(dict(action="firmware_cancel"))
        await self.prepared()
        for phase in ("bootloader", "flashing", "reset", "reconnecting"):
            with self.subTest(phase=phase):
                self.updater.change(phase=phase)
                with self.assertRaisesRegex(ValueError, "Only firmware download/build"):
                    self.updater.dispatch(dict(action="firmware_cancel"))
                self.assertTrue(self.device.suspended)
                self.assertEqual(self.controller.maintenance, "firmware")

    async def test_failed_controlled_stop_never_downloads_or_releases_serial(self):
        self.controller.online = True
        self.controller.stop.side_effect = DeviceError("No confirmed stop")
        await self.action("firmware_prepare", physicalStopped=True)
        self.assertFalse(any("clone" in call for call in self.calls))
        self.assertFalse(self.device.suspended)
        self.assertFalse(self.updater.state["active"])

    async def test_wrong_vendor_and_replaced_or_unplugged_selection_never_flash(self):
        await self.prepared()
        self.current_ports.append(dict(device="/dev/ttyUSB0", label="Unrelated USB", vid=0x1234))
        await self.action("firmware_ports")
        self.assertEqual(len(self.updater.state["ports"]), 1)
        ident = self.updater.state["ports"][0]["id"]
        self.current_ports[0]["serialNumber"] = "different-module"
        await self.action("firmware_flash", portId=ident)
        self.assertFalse(any("upload" in call for call in self.calls))
        self.assertIn("disconnected or changed", self.updater.state["error"])
        self.assertTrue(self.device.suspended)

    async def test_failed_upload_can_retry_same_commit_then_exit(self):
        await self.prepared()
        await self.action("firmware_ports")
        ident = self.updater.state["ports"][0]["id"]
        self.fail_upload = True
        await self.action("firmware_flash", portId=ident)
        self.assertEqual(self.updater.state["phase"], "flash_failed")
        self.assertTrue(self.device.suspended)
        self.fail_upload = False
        await self.action("firmware_ports")
        await self.action("firmware_flash", portId=ident)
        self.assertEqual(self.updater.state["phase"], "reset")
        self.assertEqual(sum("clone" in call for call in self.calls), 1)
        await self.action("firmware_exit")
        self.assertFalse(self.updater.state["active"])
        self.assertFalse(self.device.suspended)

    async def test_interrupted_session_restores_serial_reservation_without_automatic_flash(self):
        await self.prepared()
        self.updater.change(phase="flashing", busy=True)
        restarted = FirmwareUpdates(self.root, self.controller, self.config, self.pio, runner=self.updater.runner)
        restarted.setup()
        self.assertTrue(restarted.state["active"])
        self.assertFalse(restarted.state["busy"])
        self.assertTrue(self.device.suspended)
        self.assertEqual(restarted.state["phase"], "bootloader")
        self.assertIsNone(restarted.task)
        self.assertIn("No flash was restarted", restarted.state["error"])
        self.config_mock.return_value = dict(CONFIG, environment="other")
        restarted.refresh_setup()
        self.assertFalse(restarted.state["available"])

    async def test_host_blocks_competing_storage_and_application_updates(self):
        settings = HostSettings(self.root, self.controller)
        settings.firmware = self.updater
        await self.prepared()
        for action in ("software_update", "storage_refresh", "display_save"):
            with self.assertRaisesRegex(ValueError, "firmware"):
                settings.dispatch(dict(action=action))
        with self.assertRaisesRegex(DeviceError, "firmware"):
            await self.controller.dispatch(dict(action="speed", value=100))
        with self.assertRaisesRegex(DeviceError, "physical stop"):
            await self.controller.dispatch(dict(action="stop"))
        await settings.close()

    async def test_host_allows_wifi_recovery_during_preparation_and_flashing(self):
        settings = HostSettings(self.root, self.controller)
        settings.firmware = self.updater
        settings.network.action = AsyncMock()
        await self.prepared()
        for phase in ("preparing", "flashing"):
            self.updater.change(phase=phase, busy=True)
            for action in ("network_scan", "network_connect", "network_disconnect", "network_radio"):
                with self.subTest(phase=phase, action=action):
                    request = dict(action=action, interface="wlan0")
                    self.assertTrue(settings.dispatch(request)["accepted"])
                    await settings.task
                    settings.network.action.assert_awaited_with(action, request)
                    self.assertTrue(self.updater.state["active"])
                    self.assertEqual(self.controller.maintenance, "firmware")
                    self.assertTrue(self.device.suspended)
        await settings.close()

    async def test_timeout_terminates_uploader_process_group(self):
        await self.prepared()
        # A real, harmless subprocess proves timeout cleanup and streamed logging.
        with self.assertRaisesRegex(asyncio.TimeoutError, "timed out after 0.1 seconds"):
            await self.updater.command(sys.executable, "-u", "-c", "import time; print('fixture output'); time.sleep(20)", timeout=0.1)
        self.assertIn("fixture output", self.updater.state["log"])


class ConfigTests(unittest.TestCase):
    def test_rejects_untrusted_config_credentials_commands_and_escaping_projects(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(CONFIG))
            trusted = SimpleNamespace(st_uid=0, st_mode=0o100644)
            with patch.object(Path, "stat", return_value=trusted):
                self.assertEqual(load_config(path), CONFIG)
                for bad in (dict(repository="https://token@github.com/org/repo"), dict(branch="--bad"),
                            dict(environment="env; echo bad"), dict(project="../../other"), dict(project="/tmp/other")):
                    path.write_text(json.dumps(dict(CONFIG, **bad)))
                    with self.assertRaises(ValueError):
                        load_config(path)
            with patch.object(Path, "stat", return_value=SimpleNamespace(st_uid=999, st_mode=0o100644)):
                with self.assertRaises(ValueError):
                    load_config(path)


class SerialReservationTests(unittest.IsolatedAsyncioTestCase):
    async def test_serial_pump_does_not_open_or_poll_until_resumed(self):
        device = SerialDevice("fixture", 115200, lambda _: None, lambda *_: None)
        opens = []
        class FakeSerial:
            def __init__(self, *args, **kwargs): opens.append(self)
            def reset_input_buffer(self): pass
            def read(self, count): return b""
            def write(self, data): return len(data)
            def close(self): pass
        device.suspend()
        with patch.dict("sys.modules", serial=SimpleNamespace(Serial=FakeSerial, SerialException=OSError)):
            task = asyncio.create_task(device.run())
            try:
                await asyncio.sleep(0.05)
                self.assertEqual(opens, [])
                device.resume()
                await asyncio.sleep(0.05)
                self.assertEqual(len(opens), 1)
                device.suspend()
                self.assertIsNone(device.serial)
                await asyncio.sleep(0.6)
                self.assertEqual(len(opens), 1)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
