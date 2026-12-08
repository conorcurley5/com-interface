from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from rcom.config import Config, save_json
from rcom.controller import Controller
from rcom.daemon import Server
from rcom.recipes import RecipeStore
from rcom.settings import DisplaySettings, HostSettings, NetworkSettings, split_nmcli
from rcom.simulator import SimulatedDevice


class InstrumentSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = replace(Config(), homing_method=35)
        self.controller = Controller(self.config, RecipeStore(self.root / "recipes", self.config), self.root / "instrument.json")
        c = self.controller
        c.device = SimulatedDevice(c.on_status, c.on_link)
        self.device_task = asyncio.create_task(c.device.run())
        await asyncio.sleep(0)
        await c.operation
        await c.recover()
        await c.enable()
        await c.home()

    async def asyncTearDown(self):
        self.device_task.cancel()
        if self.controller.operation:
            self.controller.operation.cancel()
        await asyncio.gather(self.device_task, self.controller.operation, return_exceptions=True)
        self.temp.cleanup()

    async def save(self, **values):
        candidate = replace(self.config, **values)
        result = await self.controller.dispatch(dict(action="save_config", config=asdict(candidate)))
        self.assertTrue(result["accepted"])
        await self.controller.operation
        return candidate

    async def test_persist_reload_and_apply_new_velocity_settings(self):
        c = self.controller
        await c.configure_velocity()
        self.assertTrue(c.velocity_settings_applied)
        candidate = await self.save(max_speed=1800, acceleration=2222,
                                    standstill_tolerance=7, standstill_settle_ms=500)
        self.assertEqual(c.config, candidate)
        self.assertEqual(c.store.config, candidate)
        self.assertEqual(Config.load(None, self.root / "instrument.json"), candidate)
        self.assertEqual(c.standstill.snapshot()["tolerance"], 7)
        self.assertEqual(c.standstill.snapshot()["settleMs"], 500)
        self.assertFalse(c.standstill.snapshot()["settled"])
        self.assertTrue(c.recovery_required)
        self.assertFalse(c.velocity_settings_applied)
        self.assertEqual(c.config_revision, 1)
        await c.recover()
        original = c.device.request
        calls = []
        async def request(command, **kwargs):
            calls.append((command, kwargs))
            return await original(command, **kwargs)
        c.device.request = request
        await c.speed(1600)
        config_call = next(kw for command, kw in calls if command == "configure_velocity")
        self.assertEqual(config_call["maxVelocity"], 1800)
        self.assertEqual(config_call["acceleration"], 2222)

    async def test_motion_refuses_save_without_changing_disk_or_active_config(self):
        c = self.controller
        await c.speed(200)
        await asyncio.sleep(0.15)
        await self.save(max_speed=1800)
        self.assertIn("Stop motion", c.config_error)
        self.assertEqual(c.config, self.config)
        self.assertFalse((self.root / "instrument.json").exists())

    async def test_busy_and_invalid_config_rejected_before_save(self):
        c = self.controller
        for candidate in (dict(max_speed=0), dict(max_speed=True), dict(port="x\n"), dict(homing_method=128)):
            values = dict(asdict(c.config), **candidate)
            with self.assertRaises(ValueError):
                await c.dispatch(dict(action="save_config", config=values))
        c.status["busy"] = True
        with self.assertRaises(RuntimeError):
            await c.dispatch(dict(action="save_config", config=asdict(self.config)))
        self.assertFalse((self.root / "instrument.json").exists())

    async def test_existing_recipe_limits_cannot_silently_disappear(self):
        c = self.controller
        c.store.save(dict(name="High speed", steps=[dict(kind="speed", value=1400, duration=1)]))
        c.recipes = c.store.list()
        with self.assertRaisesRegex(ValueError, "High speed"):
            await self.save(max_speed=1200)
        self.assertEqual(c.config, self.config)

    async def test_storage_failure_retains_active_settings(self):
        with patch("rcom.controller.save_json", side_effect=OSError("Read only")):
            await self.save(max_speed=1800)
        self.assertEqual(self.controller.config, self.config)
        self.assertIn("Read only", self.controller.config_error)
        self.assertFalse(self.controller.config_saving)

    async def test_offline_serial_settings_can_be_saved_for_reconnection(self):
        c = self.controller
        c.device.simulated = False
        c.device.reconfigure = lambda port, baud: setattr(self, "serial_settings", (port, baud))
        c.online = False
        await self.save(port="/dev/ttyACM1", baud=230400, homing_method=None)
        self.assertEqual(self.serial_settings, ("/dev/ttyACM1", 230400))
        self.assertIsNone(c.config.homing_method)

    async def test_stop_can_cancel_a_slow_config_validation(self):
        c = self.controller
        c.fresh_status = AsyncMock(side_effect=lambda: None)
        # Cancel before the newly scheduled save coroutine starts.
        await c.dispatch(dict(action="save_config", config=asdict(self.config)))
        await c.stop()
        await asyncio.sleep(0)
        self.assertFalse(c.config_saving)
        self.assertFalse((self.root / "instrument.json").exists())


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    def make_network(self, fail=False, scan_output=None):
        self.calls = []
        self.password_files = []
        async def runner(*args, **kwargs):
            self.calls.append(args)
            if "passwd-file" in args:
                path = Path(args[args.index("passwd-file")+1])
                self.password_files.append(path)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.read_text(), "802-11-wireless-security.psk: spaced secret! \n")
                if fail:
                    raise RuntimeError("Authentication failed")
            if args[-2:] == ("radio", "wifi"):
                return "enabled"
            if args[-2:] == ("device", "status"):
                return "wlan0:wifi:connected"
            if "IN-USE,SSID,SIGNAL,SECURITY,BSSID" in args:
                return scan_output if scan_output is not None else "*:Lab\\: West:88:WPA2:AA\\:BB\\:CC\\:DD\\:EE\\:01"
            if "IP4.ADDRESS,GENERAL.CONNECTION" in args:
                return "IP4.ADDRESS[1]:192.168.1.42/24\nGENERAL.CONNECTION:Lab\\: West"
            return ""
        network = NetworkSettings(runner)
        network.state.update(available=True, reason="", interface="wlan0", interfaces=["wlan0"],
            networks=[dict(ssid="Lab: West", bssid="AA:BB:CC:DD:EE:01", strength=88, security="WPA2", active=False)])
        return network

    async def test_scan_parses_escaped_ssids_and_signal(self):
        network = self.make_network()
        with patch("rcom.settings.sys.platform", "linux"), patch("rcom.settings.shutil.which", return_value="/usr/bin/nmcli"):
            await network.refresh(scan=True)
        self.assertEqual(network.state["networks"][0]["ssid"], "Lab: West")
        self.assertEqual(network.state["networks"][0]["bssid"], "AA:BB:CC:DD:EE:01")
        self.assertEqual(network.state["networks"][0]["strength"], 88)
        self.assertEqual(network.state["address"], "192.168.1.42/24")
        self.assertTrue(any("rescan" in args for args in self.calls))
        self.assertEqual(split_nmcli(r"A\\B\:C:value"), ["A\\B:C", "value"])

    async def test_scan_shows_strongest_ap_per_ssid_and_preserves_connected_badge(self):
        network = self.make_network(scan_output="\n".join([
            r"*:Lab\: West:35:WPA2:AA\:BB\:CC\:DD\:EE\:01",
            r":Lab\: West:92:WPA2:AA\:BB\:CC\:DD\:EE\:02",
            r":Lab\: West:60:WPA2:AA\:BB\:CC\:DD\:EE\:03",
            r":Guest:95::AA\:BB\:CC\:DD\:EE\:04",
            r":Guest:70::AA\:BB\:CC\:DD\:EE\:05",
            r":lab\: West:45:WPA2:AA\:BB\:CC\:DD\:EE\:06",
            r"::100::AA\:BB\:CC\:DD\:EE\:07",
        ]))
        with patch("rcom.settings.sys.platform", "linux"), patch("rcom.settings.shutil.which", return_value="/usr/bin/nmcli"):
            await network.refresh(scan=True)
        self.assertEqual(network.state["networks"], [
            dict(ssid="Lab: West", strength=92, security="WPA2", bssid="AA:BB:CC:DD:EE:02", active=True),
            dict(ssid="Guest", strength=95, security="Open", bssid="AA:BB:CC:DD:EE:04", active=False),
            dict(ssid="lab: West", strength=45, security="WPA2", bssid="AA:BB:CC:DD:EE:06", active=False),
        ])
        await network.connect(dict(interface="wlan0", bssid="AA:BB:CC:DD:EE:04", password=""))
        self.assertIn("AA:BB:CC:DD:EE:04", self.calls[-1])

    async def test_equal_strength_aps_prefer_connected_ap_regardless_of_scan_order(self):
        rows = [r":Lab:80:WPA2:AA\:BB\:CC\:DD\:EE\:01", r"*:Lab:80:WPA2:AA\:BB\:CC\:DD\:EE\:02"]
        for order in (rows, list(reversed(rows))):
            network = self.make_network(scan_output="\n".join(order))
            with patch("rcom.settings.sys.platform", "linux"), patch("rcom.settings.shutil.which", return_value="/usr/bin/nmcli"):
                await network.refresh()
            self.assertEqual(len(network.state["networks"]), 1)
            self.assertEqual(network.state["networks"][0]["bssid"], "AA:BB:CC:DD:EE:02")
            self.assertTrue(network.state["networks"][0]["active"])

    async def test_password_file_is_private_removed_and_never_in_arguments(self):
        network = self.make_network()
        await network.connect(dict(interface="wlan0", bssid="AA:BB:CC:DD:EE:01", password=" spaced secret! "))
        self.assertTrue(self.password_files)
        self.assertTrue(all(not path.exists() for path in self.password_files))
        self.assertFalse(any(" spaced secret! " in str(args) for args in self.calls))
        self.assertNotIn(" spaced secret! ", json.dumps(network.state))
        self.assertTrue(any("modify" in args and "yes" in args for args in self.calls))

    async def test_failed_password_removes_new_profile_and_credentials(self):
        network = self.make_network(fail=True)
        with self.assertRaisesRegex(RuntimeError, "Authentication"):
            await network.connect(dict(interface="wlan0", bssid="AA:BB:CC:DD:EE:01", password=" spaced secret! "))
        self.assertTrue(any("delete" in args for args in self.calls))
        self.assertTrue(all(not path.exists() for path in self.password_files))

    async def test_saved_connection_has_no_new_profile_or_password(self):
        network = self.make_network()
        await network.connect(dict(interface="wlan0", bssid="AA:BB:CC:DD:EE:01", password=""))
        self.assertEqual(len(self.calls), 1)
        self.assertIn("connect", self.calls[0])

    async def test_invalid_interface_bssid_and_newline_password_never_run_commands(self):
        network = self.make_network()
        for values in (dict(interface="; bad"), dict(bssid="--help"), dict(password="secret\nvalue")):
            message = dict(interface="wlan0", bssid="AA:BB:CC:DD:EE:01", password="password")
            message.update(values)
            with self.assertRaises(ValueError):
                await network.connect(message)
        self.assertFalse(self.calls)

    async def test_unsupported_host_reports_unavailable(self):
        network = self.make_network()
        with patch("rcom.settings.sys.platform", "darwin"):
            await network.refresh()
        self.assertFalse(network.state["available"])
        self.assertFalse(self.calls)


class DisplayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.backlights = self.root / "backlights"
        target = self.backlights / "touchscreen"
        target.mkdir(parents=True)
        (target / "brightness").write_text("128")
        (target / "max_brightness").write_text("255")
        self.display = DisplaySettings(self.root / "display.json", self.backlights)
        await self.display.refresh()

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_brightness_scales_to_hardware_range_and_restores_after_restart(self):
        await self.display.action(dict(display=dict(id="touchscreen", brightness=75, idleDimSeconds=120)))
        target = self.backlights / "touchscreen/brightness"
        self.assertEqual(target.read_text(), "191")
        target.write_text("10")
        restarted = DisplaySettings(self.root / "display.json", self.backlights)
        await restarted.restore()
        self.assertEqual(target.read_text(), "191")
        self.assertEqual(restarted.state["idleDimSeconds"], 120)

    async def test_invalid_values_and_paths_do_not_write(self):
        for values in (dict(id="../../escape", brightness=50), dict(id="touchscreen", brightness=0),
                       dict(id="touchscreen", brightness=True), dict(idleDimSeconds=7)):
            with self.assertRaises(ValueError):
                await self.display.action(dict(display=values))
        self.assertEqual((self.backlights / "touchscreen/brightness").read_text(), "128")

    async def test_idle_dimming_remains_available_without_backlight(self):
        display = DisplaySettings(self.root / "display.json", self.root / "missing")
        with patch("rcom.settings.sys.platform", "darwin"):
            await display.action(dict(display=dict(idleDimSeconds=60)))
        self.assertFalse(display.state["backlights"])
        self.assertIn("No controllable backlight", display.state["reason"])
        self.assertEqual(display.state["idleDimSeconds"], 60)

    async def test_hdmi_ddc_brightness(self):
        calls = []
        async def runner(*args, **kwargs):
            calls.append(args)
            if "detect" in args:
                return "Display 1\n   I2C bus: /dev/i2c-1"
            if "getvcp" in args:
                return "VCP 10 C 40 100"
            return ""
        display = DisplaySettings(self.root / "ddc.json", self.root / "missing", runner)
        with patch("rcom.settings.sys.platform", "linux"), patch("rcom.settings.shutil.which", return_value="/usr/bin/ddcutil"):
            await display.refresh()
            self.assertEqual(display.state["backlights"][0]["brightness"], 40)
            await display.action(dict(display=dict(id="ddc-1", brightness=70)))
        self.assertTrue(any("setvcp" in args and "70" in args for args in calls))


class SettingsIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_wifi_does_not_block_stop_or_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = HostSettings(Path(directory))
            started = asyncio.Event()
            release = asyncio.Event()
            async def slow(*args):
                started.set()
                await release.wait()
            settings.network.action = slow
            controller = Controller(Config(), RecipeStore(Path(directory)/"recipes", Config()))
            controller.dispatch = AsyncMock(return_value={})
            server = Server(controller, settings)
            requests = asyncio.StreamReader()
            requests.feed_data(b'{"id":1,"action":"network_connect"}\n{"id":2,"action":"stop"}\n')
            requests.feed_eof()
            class Writer:
                def __init__(self): self.messages=[]
                def write(self, data): self.messages.append(json.loads(data))
                async def drain(self): pass
                def close(self): pass
                async def wait_closed(self): pass
            writer = Writer()
            try:
                await asyncio.wait_for(server.client(requests, writer), 0.5)
                await asyncio.wait_for(started.wait(), 0.5)
                controller.dispatch.assert_awaited_once_with(dict(id=2, action="stop"))
                self.assertTrue(settings.busy)
                self.assertIn("hostSettings", server.snapshot())
                self.assertEqual(writer.messages[-1]["id"], 2)
            finally:
                release.set()
                await settings.close()

    def test_atomic_config_overrides_base_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            base, saved = Path(directory)/"base.json", Path(directory)/"instrument.json"
            save_json(base, dict(port="/dev/ttyACM0", max_speed=2000))
            save_json(saved, dict(acceleration=3456))
            config = Config.load(str(base), saved)
            self.assertEqual(config.port, "/dev/ttyACM0")
            self.assertEqual(config.max_speed, 2000)
            self.assertEqual(config.acceleration, 3456)
            self.assertFalse(list(Path(directory).glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
