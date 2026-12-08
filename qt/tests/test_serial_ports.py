from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from rcom.serial_ports import SerialPorts, enumerate_ports


class PortEnumerationTests(unittest.TestCase):
    def test_stable_by_id_preferred_and_aliases_deduplicated(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            device=root/"ttyACM0"
            device.touch()
            (root/"serial/by-id").mkdir(parents=True)
            (root/"serial/by-path").mkdir(parents=True)
            by_id=root/"serial/by-id/usb-ESP32-controller"
            by_path=root/"serial/by-path/usb-port-1"
            by_id.symlink_to(device)
            by_path.symlink_to(device)
            (root/"serial/by-id/disconnected").symlink_to(root/"absent")
            ports=enumerate_ports(lambda:[SimpleNamespace(device=str(device),description="ESP32")],root/"serial")
            self.assertEqual(len(ports),1)
            self.assertEqual(ports[0]["path"],str(by_id))
            self.assertIn(str(by_path),ports[0]["aliases"])
            self.assertIn(str(device),ports[0]["aliases"])
            self.assertIn("ESP32",ports[0]["label"])

    def test_no_alias_uses_device_path_and_handles_missing_description(self):
        ports=enumerate_ports(lambda:[SimpleNamespace(device="/dev/ttyUSB0",description=None)],Path("/missing-serial"))
        self.assertEqual(ports[0]["path"],"/dev/ttyUSB0")
        self.assertEqual(ports[0]["description"],"Serial port")

    def test_duplicate_alias_port_not_shown_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            device=root/"a-device"
            device.touch()
            link=root/"z-link"
            link.symlink_to(device)
            ports=enumerate_ports(lambda:[SimpleNamespace(device=str(link),description="USB"),SimpleNamespace(device=str(device),description="USB")],root/"missing")
            self.assertEqual(len(ports),1)
            self.assertEqual(ports[0]["device"],str(device))


class SerialPortRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_tracks_hotplug_and_removal(self):
        current=[]
        ports=SerialPorts(lambda:list(current))
        await ports.refresh()
        self.assertIn("No serial ports",ports.state["reason"])
        current.append(dict(path="/dev/ttyACM0"))
        await ports.refresh()
        self.assertEqual(ports.state["ports"],current)
        self.assertEqual(ports.state["reason"],"")
        current.clear()
        await ports.refresh()
        self.assertEqual(ports.state["ports"],[])

    async def test_failed_enumeration_clears_stale_results_and_reports_error(self):
        def fail(): raise OSError("Enumeration failed")
        ports=SerialPorts(fail)
        ports.state["ports"]=[dict(path="old")]
        await ports.refresh()
        self.assertEqual(ports.state["ports"],[])
        self.assertIn("Enumeration failed",ports.state["reason"])
        self.assertFalse(ports.state["busy"])

    async def test_refresh_dispatch_is_immediate_and_repeated_clicks_coalesce(self):
        calls=[]
        def discover():
            calls.append(1)
            return []
        ports=SerialPorts(discover)
        self.assertTrue(ports.dispatch()["accepted"])
        first=ports.task
        ports.dispatch()
        self.assertIs(ports.task,first)
        await first
        self.assertEqual(calls,[1])
        await ports.close()


if __name__=="__main__":
    unittest.main()
