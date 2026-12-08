import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from rcom.power import PowerSettings
from rcom.settings import HostSettings
from rcom.protocol import DeviceError


class PowerTests(unittest.IsolatedAsyncioTestCase):
    def make_power(self,online=True,blocked=lambda: ""):
        self.controller=SimpleNamespace(online=online,maintenance="",recovery_required=False,operation=None,stopping=False,stop=AsyncMock())
        self.runner=AsyncMock()
        with patch("rcom.power.sys.platform","linux"),patch("rcom.power.shutil.which",return_value="/usr/bin/busctl"):
            self.power=PowerSettings(self.controller,self.runner,blocked)
        return self.power

    async def asyncTearDown(self):
        if hasattr(self,"power"): await self.power.close()

    async def test_stops_and_verifies_before_requesting_only_fixed_poweroff(self):
        power=self.make_power()
        order=[]
        async def stopped(): order.append("stop")
        async def off(*args,**kwargs):
            order.append("poweroff")
            self.assertEqual(self.controller.maintenance,"shutdown")
        self.controller.stop.side_effect=stopped
        self.runner.side_effect=off
        self.assertEqual(power.dispatch(dict(action="system_shutdown")),dict(accepted=True))
        await power.task
        self.assertEqual(order,["stop","poweroff"])
        self.assertTrue(power.state["requested"])
        self.assertTrue(power.state["busy"])
        self.runner.assert_awaited_once_with("busctl","--system","call","org.freedesktop.login1","/org/freedesktop/login1","org.freedesktop.login1.Manager","PowerOff","b","false",timeout=20)
        with self.assertRaisesRegex(ValueError,"already"):
            power.dispatch(dict(action="system_shutdown"))

    async def test_stop_failure_never_powers_off_and_restores_recovery(self):
        power=self.make_power()
        self.controller.stop.side_effect=DeviceError("Zero velocity could not be verified")
        power.dispatch(dict(action="system_shutdown"))
        await power.task
        self.runner.assert_not_awaited()
        self.assertIn("Zero velocity",power.state["error"])
        self.assertFalse(power.state["busy"])
        self.assertEqual(self.controller.maintenance,"")
        self.assertTrue(self.controller.recovery_required)

    async def test_permission_failure_is_reported_without_leaving_motion_unlocked(self):
        power=self.make_power()
        self.runner.side_effect=RuntimeError("Access denied")
        power.dispatch(dict(action="system_shutdown"))
        await power.task
        self.assertIn("Access denied",power.state["error"])
        self.assertTrue(self.controller.recovery_required)
        self.assertFalse(power.state["requested"])

    async def test_offline_shutdown_needs_explicit_physical_stop_confirmation(self):
        power=self.make_power(online=False)
        for value in (None,False,"true",1):
            with self.assertRaisesRegex(ValueError,"physically stopped"):
                power.dispatch(dict(action="system_shutdown",offlineStopConfirmed=value))
        power.dispatch(dict(action="system_shutdown",offlineStopConfirmed=True))
        await power.task
        self.controller.stop.assert_not_awaited()
        self.assertTrue(power.state["requested"])

    async def test_in_progress_stop_is_awaited_before_own_verified_stop(self):
        power=self.make_power()
        self.controller.stopping=True
        power.dispatch(dict(action="system_shutdown"))
        await asyncio.sleep(.02)
        self.runner.assert_not_awaited()
        self.controller.stopping=False
        await power.task
        self.controller.stop.assert_awaited_once()
        self.runner.assert_awaited_once()

    async def test_blocking_operations_and_unsupported_hosts_do_not_run_commands(self):
        power=self.make_power(blocked=lambda:"Wait for the USB operation")
        with self.assertRaisesRegex(ValueError,"USB"):
            power.dispatch(dict(action="system_shutdown"))
        self.assertEqual(self.controller.maintenance,"")
        with patch("rcom.power.sys.platform","darwin"):
            unsupported=PowerSettings(self.controller,self.runner)
        with self.assertRaisesRegex(ValueError,"Raspberry Pi"):
            unsupported.dispatch(dict(action="system_shutdown"))
        self.runner.assert_not_awaited()

    async def test_host_blocks_updates_transfers_and_new_commands_during_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            host=HostSettings(Path(directory))
            for component,key in ((host.updates,"busy"),(host.firmware,"active"),(host.storage,"busy")):
                component.state[key]=True
                self.assertTrue(host.shutdown_blocked())
                component.state[key]=False
            host.power.state["busy"]=True
            with self.assertRaisesRegex(ValueError,"Shutdown"):
                host.dispatch(dict(action="notifications_save"))
            host.sessions=SimpleNamespace(dispatch=Mock(return_value={}))
            host.dispatch(dict(action="session_event",event="Shutdown screen"))
            host.sessions.dispatch.assert_called_once()
            host.sessions=None
            await host.close()
