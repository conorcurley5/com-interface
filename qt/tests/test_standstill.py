import asyncio
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rcom.config import Config
from rcom.controller import Controller
from rcom.firmware_update import FirmwareUpdates
from rcom.recipes import RecipeStore
from rcom.standstill import Standstill, require_update_idle


class StandstillTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.config = Config()
        self.tracker = Standstill(self.config, clock=lambda: self.now)

    def observe(self, at, speed, **kwargs):
        self.now = at
        self.tracker.observe(speed, **kwargs)
        return self.tracker.snapshot()

    def test_stationary_noise_settles_without_changing_reported_samples(self):
        for at, speed in ((0, -3), (0.25, 3), (0.5, -2), (0.75, 2)):
            self.assertFalse(self.observe(at, speed)["settled"])
        self.assertTrue(self.observe(1, -3)["settled"])
        self.assertEqual(self.tracker.snapshot()["tolerance"], 5)

    def test_excursion_restarts_timer_and_threshold_is_inclusive(self):
        self.observe(0, -5)
        self.observe(0.5, 5)
        self.assertFalse(self.observe(0.9, 6)["withinTolerance"])
        self.assertFalse(self.observe(1, 3)["settled"])
        self.assertFalse(self.observe(1.9, -3)["settled"])
        self.assertTrue(self.observe(2, 0)["settled"])

    def test_gaps_missing_samples_and_explicit_motion_cannot_prove_standstill(self):
        for invalid in (None, True, float("nan"), float("inf")):
            self.tracker.reset()
            self.observe(0, 0)
            self.observe(0.5, invalid)
            self.assertFalse(self.observe(1, 0)["settled"])
        self.tracker.reset()
        self.observe(0, 0)
        self.observe(1, 0)
        self.now = 3.1
        self.assertFalse(self.tracker.snapshot()["settled"])
        self.assertFalse(self.observe(3.1, 0)["settled"])
        self.assertFalse(self.observe(3.5, 0, moving=True)["settled"])
        self.assertFalse(self.observe(4, 0)["settled"])

    def test_config_change_and_reconnect_reset_previous_standstill(self):
        self.observe(0, 3)
        self.observe(1, -3)
        self.assertTrue(self.tracker.snapshot()["settled"])
        self.tracker.configure(replace(self.config, standstill_tolerance=2))
        self.assertFalse(self.tracker.snapshot()["settled"])
        self.assertFalse(self.observe(2, 3)["withinTolerance"])
        self.tracker.reset()
        self.assertFalse(self.tracker.snapshot()["known"])

    def test_legacy_config_loads_defaults_and_invalid_values_are_rejected(self):
        self.assertEqual(Config.load(None).standstill_tolerance, 5)
        self.assertEqual(Config.load(None).standstill_settle_ms, 1000)
        for field, values in (("standstill_tolerance", (-1, 101, True, 2.5)),
                              ("standstill_settle_ms", (0, 99, 10001, True, 1.5))):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    replace(self.config, **{field: value})


class ControllerStandstillTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.c = Controller(Config(), RecipeStore(self.root / "recipes", Config()))
        self.now = 0.0
        self.c.standstill.clock = lambda: self.now
        self.speed = -3

    async def test_stop_verification_accepts_noisy_zero_only_after_continuous_settling(self):
        async def fresh(): self.c.on_status(dict(velocityActual=self.speed, busy=False))
        async def request(*args, **kwargs): return dict(value=self.speed)
        async def tick(seconds):
            self.now += seconds
            self.speed = -self.speed
        self.c.fresh_status = fresh
        self.c.device = SimpleNamespace(request=request, simulated=False)
        with patch("rcom.controller.asyncio.sleep", side_effect=tick):
            await self.c.wait_stopped()
        self.assertGreaterEqual(self.now, 1)
        self.assertEqual(abs(self.c.snapshot()["status"]["velocityActual"]), 3)
        self.assertTrue(self.c.snapshot()["standstill"]["settled"])

    async def test_firmware_and_app_policy_use_same_settled_measurement(self):
        firmware = FirmwareUpdates(self.root, self.c)
        for at in (0, 0.5):
            self.now = at
            self.c.on_status(dict(velocityActual=3))
            with self.assertRaisesRegex(ValueError, "settle"):
                firmware.require_idle()
        self.now = 1
        self.c.on_status(dict(velocityActual=-3))
        firmware.require_idle()
        self.c.run["state"] = "running"
        with self.assertRaisesRegex(ValueError, "Stop"):
            firmware.require_idle()
        self.c.run["state"] = "idle"
        self.c.status["busy"] = True
        with self.assertRaisesRegex(ValueError, "Stop"):
            require_update_idle(self.c.snapshot())

    async def test_link_loss_clears_settled_state(self):
        self.c.on_status(dict(velocityActual=0))
        self.now = 1
        self.c.on_status(dict(velocityActual=0))
        self.assertTrue(self.c.snapshot()["standstill"]["settled"])
        self.c.on_link(False, "disconnected")
        self.assertFalse(self.c.snapshot()["standstill"]["known"])
