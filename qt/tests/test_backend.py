from __future__ import annotations

import asyncio
import json
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import unittest
from dataclasses import replace
from pathlib import Path

from rcom.config import Config
from rcom.controller import Controller
from rcom.protocol import DeviceError, JsonLines, MAX_LINE, SerialDevice
from rcom.recipes import RecipeStore, validate_recipe
from rcom.simulator import SimulatedDevice


class ProtocolTests(unittest.TestCase):
    def test_fragmented_and_multiple_frames(self):
        parser = JsonLines()
        self.assertEqual(parser.feed(b'{"id":'), [])
        self.assertEqual(parser.feed(b'1,"ok":true}\r\n{"type":"status"}\n'),
                         [dict(id=1, ok=True), dict(type="status")])

    def test_bad_json_and_entire_oversize_frame_are_discarded(self):
        parser = JsonLines()
        frames = parser.feed(b'x'*(MAX_LINE+1)+b'{"ok":true}\nnot json\n[]\n{"velocityActual":NaN}\n{"id":2}\n')
        self.assertEqual(frames, [dict(id=2)])
        self.assertLessEqual(len(parser.buffer), MAX_LINE)
        self.assertEqual(parser.invalid_frames, 3)
        self.assertEqual(parser.oversized_frames, 1)

    def test_recipe_validation_rejects_nonfinite_out_of_range_and_path_injection(self):
        config = Config()
        for value in (float("nan"), float("inf"), 1501, True, "100", 1.2):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_recipe(dict(name="Test", steps=[dict(kind="speed",value=value,duration=1)]), config)
        with self.assertRaises(ValueError):
            validate_recipe(dict(id="../../bad",name="Test",steps=[dict(kind="stop")]), config)
        with self.assertRaises(ValueError):
            Config(max_speed=32769)
        with self.assertRaises(ValueError):
            Config(position_timeout=0)

    def test_atomic_recipe_roundtrip_and_corruption_is_reported(self):
        with tempfile.TemporaryDirectory() as path:
            store = RecipeStore(Path(path), Config())
            saved = store.save(dict(name="Test",steps=[dict(kind="wait",duration=0.5)]))
            self.assertEqual(store.get(saved["id"]), saved)
            saved["name"] = "Updated"
            store.save(saved)
            (Path(path)/"broken.json").write_text("{")
            self.assertEqual(store.list(), [saved])
            self.assertEqual(len(store.warnings), 1)
            self.assertEqual(list(Path(path).glob("*.tmp")), [])
            store.delete(saved["id"])

    def test_recipe_profiles_roundtrip_and_legacy_fields_stay_optional(self):
        steps = [dict(kind="speed", value=-100, duration=1, acceleration=123, deceleration=456),
                 dict(kind="position", value=50, acceleration=789, deceleration=2**31-1, position_velocity=1500),
                 dict(kind="speed", value=100, duration=1), dict(kind="position", value=0)]
        with tempfile.TemporaryDirectory() as path:
            store = RecipeStore(Path(path), Config())
            saved = store.save(dict(name="Profiles", steps=steps))
            self.assertEqual(saved["steps"], steps)
            self.assertEqual(store.get(saved["id"]), saved)
            self.assertEqual(store.list(), [saved])

    def test_recipe_profiles_reject_invalid_values(self):
        for kind in ("speed", "position"):
            fields = ("acceleration", "deceleration", "position_velocity") if kind == "position" else ("acceleration", "deceleration")
            for field in fields:
                high = Config().max_speed if field == "position_velocity" else 2**31-1
                for value in (0, -1, True, None, "100", 1.5, float("nan"), float("inf"), high+1):
                    with self.subTest(kind=kind, field=field, value=value), self.assertRaises(ValueError):
                        step = dict(kind=kind, value=0, duration=1, **{field: value})
                        validate_recipe(dict(name="Invalid profile", steps=[step]), Config())

    def test_recipe_imaging_defaults_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as path:
            store = RecipeStore(Path(path), Config())
            saved = store.save(dict(name="Imaging", imaging={}, steps=[dict(kind="stop")]))
            self.assertEqual(saved["imaging"], dict(trigger_mode="On", exposure_time=100))
            self.assertEqual(store.get(saved["id"]), saved)
            saved["imaging"] = dict(trigger_mode="Off", exposure_time=250.5)
            self.assertEqual(store.save(saved)["imaging"], saved["imaging"])
        for imaging in (None, [], dict(trigger_mode="Bad"), dict(exposure_time=0),
                        dict(exposure_time=True), dict(exposure_time=float("nan"))):
            with self.subTest(imaging=imaging), self.assertRaises(ValueError):
                validate_recipe(dict(name="Bad", imaging=imaging, steps=[dict(kind="stop")]), Config())


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = replace(Config(), homing_method=35)
        self.controller = Controller(self.config, RecipeStore(Path(self.temp.name), self.config))
        c = self.controller
        c.device = SimulatedDevice(c.on_status,c.on_link)
        self.calls = []
        self.original = c.device.request

        async def request(cmd, **kwargs):
            self.calls.append((cmd, kwargs))
            return await self.original(cmd, **kwargs)
        c.device.request = request
        self.device_task = asyncio.create_task(c.device.run())
        await asyncio.sleep(0)
        if c.operation:
            await c.operation
        await c.recover()
        await c.enable()
        await c.home()

    async def asyncTearDown(self):
        if self.controller.operation and not self.controller.operation.done():
            self.controller.operation.cancel()
            await asyncio.gather(self.controller.operation,return_exceptions=True)
        self.device_task.cancel()
        await asyncio.gather(self.device_task,return_exceptions=True)
        self.temp.cleanup()

    async def test_speed_limit_is_enforced_before_transmission(self):
        count = len(self.calls)
        with self.assertRaises(ValueError):
            await self.controller.speed(1501)
        self.assertEqual(len(self.calls),count)
        await self.controller.speed(-100)
        self.assertEqual(self.controller.device.state["targetVelocity"],-100)

    async def test_position_waits_for_target_after_ack(self):
        await self.controller.position(100)
        names = [cmd for cmd,_ in self.calls]
        self.assertLess(names.index("move_abs"),names.index("wait_target"))
        self.assertTrue(self.controller.status["targetReached"])
        self.assertEqual(self.controller.status["positionActual"],100)

    async def test_recipe_runs_sequentially_and_finishes_stopped(self):
        recipe = validate_recipe(dict(name="Sequence",steps=[dict(kind="speed",value=100,duration=0.1),
            dict(kind="position",value=50),dict(kind="wait",duration=0.1),dict(kind="stop")]),self.config)
        await self.controller.run_recipe(recipe)
        self.assertEqual(self.controller.run["state"],"completed")
        self.assertEqual(self.controller.run["step"],4)
        self.assertEqual(self.controller.device.state["targetVelocity"],0)
        self.assertLessEqual(abs(self.controller.status["velocityActual"]),1)

    async def test_consecutive_speed_steps_never_stop_between_targets(self):
        c = self.controller
        config = replace(self.config, max_speed=3000)
        c.config = c.store.config = config
        values = [500, 1500, 2000, 1200, 1800]
        steps = [dict(kind="speed", value=value, duration=0.1, acceleration=100+i*100, deceleration=200+i*200)
                 for i, value in enumerate(values)]
        recipe = validate_recipe(dict(name="Long velocity sequence", steps=steps), config)
        self.calls.clear()
        await c.run_recipe(recipe)
        targets = [i for i, (cmd, _) in enumerate(self.calls) if cmd == "set_velocity"]
        self.assertEqual([self.calls[i][1]["value"] for i in targets], values)
        self.assertEqual(sum(cmd == "configure_velocity" for cmd, _ in self.calls), 1)
        for previous, following in zip(targets, targets[1:]):
            between = [cmd for cmd, _ in self.calls[previous+1:following]]
            self.assertNotIn("stop", between)
            self.assertNotIn("configure_velocity", between)
            self.assertIn("sdo_write", between)
        self.assertEqual([cmd for cmd, _ in self.calls].count("stop"), 2)
        self.assertEqual(c.device.profile_registers["6083"], steps[-1]["acceleration"])
        self.assertEqual(c.device.profile_registers["6084"], steps[-1]["deceleration"])

    async def test_long_velocity_sequence_with_sparse_telemetry_keeps_configuration(self):
        c = self.controller
        request, status = c.device.request, c.on_status
        def sparse(values):
            return {key: value for key, value in values.items() if key not in ("modeDisplay", "velocityConfigured", "positionConfigured")}
        async def reply(cmd, **kwargs):
            result = await request(cmd, **kwargs)
            return sparse(result) if cmd == "get_status" else result
        c.device.on_status = lambda values: status(sparse(values))
        values = [10, 30, 50, 20, 40, 60]
        recipe = validate_recipe(dict(name="Sparse telemetry", steps=[dict(kind="speed", value=v, duration=0.1) for v in values]), self.config)
        self.calls.clear()
        with patch.object(c.device, "request", side_effect=reply):
            await c.run_recipe(recipe)
        self.assertEqual([kw["value"] for cmd, kw in self.calls if cmd == "set_velocity"], values)
        self.assertEqual(sum(cmd == "configure_velocity" for cmd, _ in self.calls), 1)
        self.assertFalse(any(cmd == "sdo_write" for cmd, _ in self.calls))
        self.assertEqual(sum(cmd == "stop" for cmd, _ in self.calls), 2)

    async def test_consecutive_positions_retain_mode_without_extra_halt_or_reconfiguration(self):
        steps = [dict(kind="position", value=value, acceleration=100+i, deceleration=200+i, position_velocity=300+i)
                 for i, value in enumerate((10, 20, 30, 5))]
        recipe = validate_recipe(dict(name="Position sequence", steps=steps), self.config)
        self.calls.clear()
        await self.controller.run_recipe(recipe)
        targets = [i for i, (cmd, _) in enumerate(self.calls) if cmd == "move_abs"]
        self.assertEqual([self.calls[i][1]["position"] for i in targets], [10, 20, 30, 5])
        self.assertEqual(sum(cmd == "configure_position" for cmd, _ in self.calls), 1)
        for previous, following in zip(targets, targets[1:]):
            between = [cmd for cmd, _ in self.calls[previous+1:following]]
            self.assertNotIn("stop", between)
            self.assertNotIn("configure_position", between)
            self.assertIn("wait_target", between)
        self.assertEqual(self.controller.device.profile_registers["6081"], steps[-1]["position_velocity"])

    async def test_failed_live_profile_write_stops_instead_of_reconfiguring_or_advancing(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Profile failure", steps=[
            dict(kind="speed", value=10, duration=0.1, acceleration=100, deceleration=200),
            dict(kind="speed", value=20, duration=0.1, acceleration=300, deceleration=400)]), self.config)
        request = c.device.request
        async def fail(cmd, **kwargs):
            if cmd == "sdo_write" and kwargs["index"] == "6084":
                raise DeviceError("Ramp write failed")
            return await request(cmd, **kwargs)
        self.calls.clear()
        with patch.object(c.device, "request", side_effect=fail):
            await c._execute("run_recipe", lambda: c.run_recipe(recipe))
        self.assertEqual([kw["value"] for cmd, kw in self.calls if cmd == "set_velocity"], [10])
        self.assertEqual(sum(cmd == "configure_velocity" for cmd, _ in self.calls), 1)
        self.assertEqual(c.run["state"], "faulted")
        self.assertTrue(c.recovery_required)
        self.assertFalse(c.velocity_settings_applied)
        self.assertEqual(c.device.state["targetVelocity"], 0)

    async def test_lost_mode_faults_recipe_instead_of_resetting_and_resuming(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Mode loss", steps=[dict(kind="speed", value=v, duration=0.1) for v in (10, 20, 30)]), self.config)
        hold = c.hold
        async def change_mode(duration):
            await hold(duration)
            c.device.state.update(modeDisplay=1, velocityConfigured=False)
            await c.fresh_status()
        self.calls.clear()
        with patch.object(c, "hold", side_effect=change_mode):
            await c._execute("run_recipe", lambda: c.run_recipe(recipe))
        self.assertEqual(sum(cmd == "configure_velocity" for cmd, _ in self.calls), 1)
        self.assertEqual([kw["value"] for cmd, kw in self.calls if cmd == "set_velocity"], [10])
        self.assertEqual(c.run["state"], "faulted")
        self.assertIn("mode/configuration was lost", c.error)

    async def test_wait_stops_before_starting_its_timer(self):
        recipe = validate_recipe(dict(name="Stationary wait", steps=[dict(kind="speed", value=100, duration=0.1),
            dict(kind="wait", duration=0.1), dict(kind="speed", value=200, duration=0.1)]), self.config)
        hold = self.controller.hold
        async def observed(duration):
            if self.controller.run["step"] == 2:
                self.assertEqual(self.controller.device.state["targetVelocity"], 0)
                self.assertTrue(self.controller.standstill.snapshot()["settled"])
            await hold(duration)
        with patch.object(self.controller, "hold", side_effect=observed):
            await self.controller.run_recipe(recipe)

    def imaging_session(self):
        async def watch():
            await asyncio.Future()
        return SimpleNamespace(start=AsyncMock(), finish=AsyncMock(), watch=watch)

    async def test_imaging_starts_before_motion_and_finishes_after_verified_stop(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Video", imaging={}, steps=[dict(kind="speed", value=100, duration=0.1)]), self.config)
        session = self.imaging_session()
        async def start(*args):
            self.assertFalse(any(cmd == "set_velocity" for cmd, _ in self.calls))
        async def finish(outcome):
            self.assertEqual(outcome, "completed")
            self.assertTrue(c.standstill.snapshot()["settled"])
            self.assertEqual(c.run["phase"], "finishing")
            self.assertLess(c.snapshot()["run"]["progress"], 1)
            return dict(url="file:///recordings/this-run.mp4", file="this-run.mp4", error="")
        session.start.side_effect, session.finish.side_effect = start, finish
        self.calls.clear()
        with patch("rcom.controller.RecipeImaging", return_value=session):
            await c.run_recipe(recipe)
        session.start.assert_awaited_once_with(recipe, True)
        session.finish.assert_awaited_once_with("completed")
        self.assertEqual(c.run["state"], "completed")
        self.assertEqual(c.run["recording"]["url"], "file:///recordings/this-run.mp4")
        self.assertEqual(c.run["steps"], recipe["steps"])
        self.assertEqual(c.run["completedSteps"], 1)
        self.assertTrue(c.run["runId"])
        self.assertEqual(c.snapshot()["run"]["progress"], 1)

    async def test_run_progress_counts_completed_steps_and_active_hold_and_freezes_on_stop(self):
        c = self.controller
        c.run = dict(state="running", started=90, elapsed=0, step=2, total=4,
                     completedSteps=1, phase="holding", holdStarted=98, holdDuration=4)
        with patch("rcom.controller.time.monotonic", return_value=100):
            self.assertEqual(c.snapshot()["run"]["progress"], 0.375)
            c.run.update(state="cancelled", elapsed=9)
            self.assertEqual(c.snapshot()["run"]["progress"], 0.3125)
        c.run.update(state="completed", completedSteps=4, phase="completed")
        self.assertEqual(c.snapshot()["run"]["progress"], 1)

    async def test_remaining_time_uses_known_holds_and_measured_motion(self):
        c=self.controller
        run=dict(state="running",step=1,phase="holding",stepStarted=96,holdStarted=98,holdDuration=10,
                 motionTimings={},steps=[dict(kind="speed",duration=10,value=500),dict(kind="wait",duration=20),dict(kind="position",value=100)])
        self.assertEqual(c.remaining_time(run,100),33)
        self.assertEqual(c.remaining_time(run,101),32)
        run["phase"]="preparing"
        self.assertIsNone(c.remaining_time(run,101))
        run.update(phase="moving",stepStarted=90,stepStartPosition=0,steps=[dict(kind="position",value=100)])
        c.status["positionActual"]=50
        self.assertEqual(c.remaining_time(run,100),11)
        run["state"]="cancelled"
        self.assertIsNone(c.remaining_time(run,100))
        run["state"]="completed"
        self.assertEqual(c.remaining_time(run,100),0)
        c.run=run
        sample=c.recording_sample()
        self.assertEqual((sample["mode"],sample["target"],sample["position"]),("Position",100,50))
        c.run["phase"]="finishing"
        self.assertEqual((c.recording_sample()["mode"],c.recording_sample()["target"]),("Stop",0))

    async def test_imaging_setup_failure_prevents_motion(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Video", imaging={}, steps=[dict(kind="speed", value=100, duration=0.1)]), self.config)
        session = self.imaging_session()
        session.start.side_effect = ValueError("FFmpeg missing")
        self.calls.clear()
        with patch("rcom.controller.RecipeImaging", return_value=session):
            await c._execute("run_recipe", lambda: c.run_recipe(recipe))
        self.assertFalse(any(cmd == "set_velocity" for cmd, _ in self.calls))
        self.assertEqual(c.run["state"], "faulted")
        session.finish.assert_awaited_once_with("failed")

    async def test_stop_reaches_motor_before_waiting_for_video_cleanup(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Video", imaging={}, steps=[dict(kind="speed", value=100, duration=20)]), self.config)
        session = self.imaging_session()
        cleanup, release = asyncio.Event(), asyncio.Event()
        async def finish(outcome):
            cleanup.set()
            await release.wait()
        session.finish.side_effect = finish
        with patch("rcom.controller.RecipeImaging", return_value=session):
            c.operation = asyncio.create_task(c.run_recipe(recipe))
            for _ in range(300):
                if c.device.state["targetVelocity"] == 100:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(c.device.state["targetVelocity"], 100)
            stop = asyncio.create_task(c.stop())
            try:
                await asyncio.wait_for(cleanup.wait(), 2)
                self.assertEqual(c.device.state["targetVelocity"], 0)
                progress = c.snapshot()["run"]["progress"]
                await asyncio.sleep(0.15)
                self.assertEqual(c.snapshot()["run"]["progress"], progress)
            finally:
                release.set()
                await stop
        self.assertEqual(c.run["state"], "cancelled")
        session.finish.assert_awaited_once_with("cancelled")

    async def test_recording_failure_stops_an_active_recipe(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Video", imaging={}, steps=[dict(kind="speed", value=100, duration=20)]), self.config)
        session = self.imaging_session()
        async def fail():
            while c.device.state["targetVelocity"] != 100:
                await asyncio.sleep(0.01)
            raise ValueError("Recording disk full")
        session.watch = fail
        with patch("rcom.controller.RecipeImaging", return_value=session):
            await c._execute("run_recipe", lambda: c.run_recipe(recipe))
        self.assertEqual(c.device.state["targetVelocity"], 0)
        self.assertEqual(c.run["state"], "faulted")
        session.finish.assert_awaited_once_with("failed")

    async def test_recipe_applies_profiles_for_consecutive_steps_and_legacy_defaults(self):
        c = self.controller
        recipe = validate_recipe(dict(name="Profiles", steps=[
            dict(kind="speed", value=10, duration=0.1, acceleration=111, deceleration=222),
            dict(kind="speed", value=-10, duration=0.1, acceleration=333, deceleration=444),
            dict(kind="speed", value=0, duration=0.1),
            dict(kind="position", value=10, acceleration=555, deceleration=666, position_velocity=100),
            dict(kind="position", value=20, acceleration=777, deceleration=888, position_velocity=200),
            dict(kind="position", value=0)]), self.config)
        self.calls.clear()
        profiles = []
        request = c.device.request
        async def capture(cmd, **kwargs):
            result = await request(cmd, **kwargs)
            if cmd in ("set_velocity", "move_abs"):
                profiles.append((cmd, dict(c.device.profile_registers)))
            return result
        with patch.object(c.device, "request", side_effect=capture):
            await c.run_recipe(recipe)
        velocity = [registers for cmd, registers in profiles if cmd == "set_velocity"]
        position = [registers for cmd, registers in profiles if cmd == "move_abs"]
        self.assertEqual([(r["6083"], r["6084"]) for r in velocity],
                         [(111, 222), (333, 444), (self.config.acceleration, self.config.deceleration)])
        self.assertTrue(all(r["6085"] == self.config.quick_stop_deceleration for r in velocity))
        self.assertEqual([(r["6083"], r["6084"], r["6081"]) for r in position],
                         [(555, 666, 100), (777, 888, 200),
                          (self.config.acceleration, self.config.deceleration, self.config.position_velocity)])
        self.assertEqual(sum(cmd == "configure_velocity" for cmd, _ in self.calls), 1)
        self.assertEqual(sum(cmd == "configure_position" for cmd, _ in self.calls), 1)
        self.assertEqual(c.run["state"], "completed")
        self.assertEqual(c.config, self.config)

    async def test_manual_motion_restores_defaults_after_custom_recipe_profiles(self):
        c = self.controller
        for kind in ("speed", "position"):
            with self.subTest(kind=kind):
                step = dict(kind=kind, value=0, duration=0.1, acceleration=123, deceleration=456)
                if kind == "position":
                    step["position_velocity"] = 200
                await c.run_recipe(validate_recipe(dict(name="Custom", steps=[step]), self.config))
                self.calls.clear()
                await (c.speed(0) if kind == "speed" else c.position(0))
                self.assertFalse(any(cmd.startswith("configure_") for cmd, _ in self.calls))
                self.assertEqual(c.device.profile_registers["6083"], self.config.acceleration)
                self.assertEqual(c.device.profile_registers["6084"], self.config.deceleration)
                if kind == "position":
                    self.assertEqual(c.device.profile_registers["6081"], self.config.position_velocity)

    async def test_profiles_are_cached_only_until_changed_or_mode_switched(self):
        c = self.controller
        self.calls.clear()
        await c.speed(0, acceleration=123, deceleration=456)
        await c.speed(0, acceleration=123, deceleration=456)
        await c.position(0, acceleration=123, deceleration=456, position_velocity=200)
        await c.position(0, acceleration=123, deceleration=456, position_velocity=200)
        await c.speed(0, acceleration=123, deceleration=456)
        self.assertEqual([cmd for cmd, _ in self.calls if cmd.startswith("configure_")],
                         ["configure_velocity", "configure_position", "configure_velocity"])

    async def test_manual_dispatch_applies_profiles_and_defaults_without_changing_config(self):
        c = self.controller
        self.calls.clear()
        for action, profile in (
            ("speed", dict(acceleration=123, deceleration=456)),
            ("position", dict(acceleration=789, deceleration=987, position_velocity=200)),
            ("speed", {}), ("position", {}),
        ):
            await c.dispatch(dict(action=action, value=0, **profile))
            await c.operation
            self.assertFalse(c.error)
        velocity = [kw for cmd, kw in self.calls if cmd == "configure_velocity"]
        position = [kw for cmd, kw in self.calls if cmd == "configure_position"]
        self.assertEqual([(kw["acceleration"], kw["deceleration"]) for kw in velocity],
                         [(123, 456), (self.config.acceleration, self.config.deceleration)])
        self.assertEqual([(kw["profileAcceleration"], kw["profileDeceleration"], kw["profileVelocity"]) for kw in position],
                         [(789, 987, 200), (self.config.acceleration, self.config.deceleration, self.config.position_velocity)])
        self.assertTrue(all(kw["quickStopDeceleration"] == self.config.quick_stop_deceleration for kw in velocity))
        self.assertEqual(c.config, self.config)

    async def test_manual_dispatch_rejects_invalid_profiles_before_transmission(self):
        c = self.controller
        self.calls.clear()
        for action in ("speed", "position"):
            fields = ("acceleration", "deceleration", "position_velocity") if action == "position" else ("acceleration", "deceleration")
            for field in fields:
                high = self.config.max_speed if field == "position_velocity" else 2**31-1
                for value in (0, -1, True, None, "100", 1.5, float("nan"), float("inf"), high+1):
                    with self.subTest(action=action, field=field, value=value), self.assertRaises(ValueError):
                        await c.dispatch(dict(action=action, value=0, **{field: value}))
        self.assertEqual(self.calls, [])

    async def test_stop_cancels_recipe_without_later_commands(self):
        c = self.controller
        saved = c.store.save(dict(name="Long",steps=[dict(kind="wait",duration=30),dict(kind="position",value=999)]))
        await c.dispatch(dict(action="run_recipe",recipeId=saved["id"]))
        await asyncio.sleep(0.4)
        await c.stop()
        await asyncio.sleep(0.1)
        self.assertEqual(c.run["state"],"cancelled")
        self.assertFalse(any(cmd=="move_abs" and kw.get("position")==999 for cmd,kw in self.calls))

    async def test_disconnect_requires_explicit_recovery_and_clears_telemetry(self):
        c = self.controller
        c.on_link(False,"Cable removed")
        self.assertFalse(c.ready())
        self.assertEqual(c.status,{})
        with self.assertRaises(DeviceError):
            await c.speed(100)
        c.on_link(True,"Reconnected")
        await c.operation
        self.assertTrue(c.recovery_required)
        self.assertFalse(c.ready())

    async def test_fault_and_invalid_telemetry_block_motion(self):
        c = self.controller
        c.on_status(dict(c.status,fault=True))
        self.assertFalse(c.ready())
        with self.assertRaises(DeviceError):
            c.on_status(dict(enabled="true"))

    async def test_recipe_failure_latches_recovery_and_stops(self):
        c = self.controller
        c.device.state["homed"] = False
        await c.fresh_status()
        await c.dispatch(dict(action="speed",value=100))
        await c.operation
        self.assertTrue(c.recovery_required)
        self.assertTrue(c.error)
        self.assertEqual(c.device.state["targetVelocity"],0)

    async def test_duplicate_operation_is_rejected(self):
        c = self.controller
        c.operation = asyncio.create_task(asyncio.sleep(30))
        with self.assertRaises(DeviceError):
            await c.dispatch(dict(action="enable"))


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_telemetry_timeout_logs_rx_and_pump_diagnostics(self):
        for failure in ("silent", "unreadable", "other_json", "delayed_pump"):
            with self.subTest(failure=failure):
                clock=[100.0]
                instances=[]
                statuses=[]
                failures=[]

                class FakeSerial:
                    def __init__(self, *args, **kwargs):
                        self.rx=bytearray()
                        self.polls=0
                        self.closed=False
                        instances.append(self)

                    def reset_input_buffer(self):
                        self.rx.clear()

                    def close(self):
                        self.closed=True

                    def write(self, data):
                        payload=json.loads(data)
                        if payload["cmd"]=="get_status":
                            self.polls+=1
                            if self.polls==1:
                                self.rx.extend(b'{"type":"status","ok":true}\n')
                            elif failure=="unreadable":
                                self.rx.extend(b'not-json\n')
                            elif failure=="other_json":
                                self.rx.extend(b'{"type":"pong","ok":true}\n')
                        return len(data)

                    def read(self, count):
                        # Advance only the transport's clock, leaving asyncio's
                        # scheduler untouched. Simulate a delayed pump separately.
                        clock[0]+=1.0 if failure=="delayed_pump" else 0.1
                        data=bytes(self.rx[:count])
                        del self.rx[:count]
                        return data

                def link(online, reason):
                    if "telemetry timed out" in reason:
                        failures.append(reason)
                        device._stop=True

                device=SerialDevice("fixture",115200,statuses.append,link)
                with patch.dict("sys.modules",serial=SimpleNamespace(Serial=FakeSerial,SerialException=OSError)), \
                     patch("rcom.protocol.time", SimpleNamespace(monotonic=lambda: clock[0])), \
                     self.assertLogs("rcom.protocol", level="WARNING") as logs:
                    await asyncio.wait_for(device.run(), 3)
                self.assertEqual(len(failures), 1)
                self.assertEqual(len(statuses), 1)
                self.assertTrue(instances[0].closed)
                diagnostic=next(line for line in logs.output if "Serial telemetry timeout" in line)
                fields=dict(item.split("=",1) for item in diagnostic.split() if "=" in item)
                self.assertGreater(float(fields["status_age"].rstrip("s")), 3)
                self.assertGreater(int(fields["polls_since_status"]), 0)
                if failure in ("silent", "delayed_pump"):
                    self.assertEqual(fields["bytes_since_status"], "0")
                    self.assertEqual(fields["json_frames_since_status"], "0")
                elif failure=="unreadable":
                    self.assertGreater(int(fields["bytes_since_status"]), 0)
                    self.assertGreater(int(fields["invalid_frames_since_status"]), 0)
                else:
                    self.assertGreater(int(fields["json_frames_since_status"]), 0)
                    self.assertEqual(fields["invalid_frames_since_status"], "0")
                if failure=="delayed_pump":
                    self.assertGreaterEqual(float(fields["max_pump_gap"].rstrip("s")), 1)

    async def test_serial_pump_correlates_replies_and_reconnects_without_replay(self):
        instances=[]
        links=[]
        statuses=[]
        sent=[]

        class FakeSerial:
            def __init__(self, *args, **kwargs):
                self.rx=bytearray()
                self.fail=False
                self.closed=False
                instances.append(self)

            def reset_input_buffer(self):
                self.rx.clear()

            def close(self):
                self.closed=True

            def write(self, data):
                payload=json.loads(data)
                sent.append(payload)
                response=dict(id=payload["id"],ok=True)
                if payload["cmd"]=="get_status":
                    response.update(type="status",enabled=False,homed=False,fault=False,velocityActual=0)
                self.rx.extend((json.dumps(response)+"\n").encode())
                return len(data)

            def read(self, count):
                if self.fail:
                    raise OSError("Unplugged")
                data=bytes(self.rx[:count])
                del self.rx[:count]
                return data

        device=SerialDevice("fixture",115200,statuses.append,lambda *args: links.append(args))
        async def until(predicate):
            for _ in range(150):
                if predicate():
                    return
                await asyncio.sleep(0.01)
            self.fail("Serial test condition timed out")

        with patch.dict("sys.modules",serial=SimpleNamespace(Serial=FakeSerial,SerialException=OSError)):
            task=asyncio.create_task(device.run())
            try:
                await until(lambda: device.online)
                self.assertTrue(instances[0].dtr)
                reply=await device.request("set_velocity",value=100,timeout=1)
                self.assertTrue(reply["ok"])
                self.assertEqual(reply["id"],1)
                self.assertTrue(statuses)
                instances[0].fail=True
                await until(lambda: instances[0].closed)
                self.assertFalse(device.online)
                await until(lambda: len(instances)>1 and device.online)
                self.assertEqual(sum(p["cmd"]=="set_velocity" for p in sent),1)
                self.assertTrue(any(not online and "Unplugged" in reason for online,reason in links))
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)

    async def test_partial_write_loses_link(self):
        device=SerialDevice("fixture",115200,lambda _:None,lambda *_:None)
        device.online=True
        device.serial=SimpleNamespace(write=lambda _:2,close=lambda:None)
        with self.assertRaisesRegex(DeviceError,"Incomplete serial write"):
            await device.request("move_abs",position=100)
        self.assertFalse(device.online)
        self.assertEqual(device.pending,{})

    async def test_request_failure_reconnects_live_serial_pump_without_replay(self):
        for failure in ("timeout", "partial_write"):
            with self.subTest(failure=failure):
                instances=[]
                sent=[]

                class FakeSerial:
                    def __init__(self, *args, **kwargs):
                        self.rx=bytearray()
                        self.closed=False
                        instances.append(self)

                    def reset_input_buffer(self):
                        self.rx.clear()

                    def close(self):
                        self.closed=True

                    def write(self, data):
                        payload=json.loads(data)
                        sent.append(payload)
                        if payload["cmd"]=="move_abs":
                            # Leave the command unacknowledged, or fail its write.
                            return 2 if failure=="partial_write" else len(data)
                        response=dict(id=payload["id"],ok=True)
                        if payload["cmd"]=="get_status":
                            response.update(type="status",enabled=False,homed=False,fault=False)
                        self.rx.extend((json.dumps(response)+"\n").encode())
                        return len(data)

                    def read(self, count):
                        data=bytes(self.rx[:count])
                        del self.rx[:count]
                        return data

                device=SerialDevice("fixture",115200,lambda _:None,lambda *_:None)
                with patch.dict("sys.modules",serial=SimpleNamespace(Serial=FakeSerial,SerialException=OSError)):
                    task=asyncio.create_task(device.run())
                    async def until(predicate):
                        for _ in range(150):
                            if task.done():
                                task.result()  # Surface a crashed pump instead of waiting.
                                self.fail("Serial pump exited")
                            if predicate():
                                return
                            await asyncio.sleep(0.01)
                        self.fail("Serial reconnect condition timed out")
                    try:
                        await until(lambda: device.online)
                        with self.assertRaises(DeviceError):
                            await device.request("move_abs",position=100,timeout=0.05)
                        self.assertTrue(instances[0].closed)
                        self.assertFalse(device.online)
                        await until(lambda: len(instances)>1 and device.online)
                        self.assertEqual(sum(p["cmd"]=="move_abs" for p in sent),1)
                        self.assertTrue((await device.request("ping",timeout=1))["ok"])
                    finally:
                        task.cancel()
                        await asyncio.gather(task,return_exceptions=True)

    async def test_timeout_is_not_retried_and_loses_link(self):
        changes=[]
        device=SerialDevice("test",115200,lambda _: None,lambda *args: changes.append(args))
        device.online=True
        sent=[]
        device.write=sent.append
        with self.assertRaisesRegex(DeviceError,"will not be retried"):
            await device.request("move_abs",position=100,timeout=0.01)
        self.assertEqual(len(sent),1)
        self.assertFalse(device.online)
        self.assertEqual(device.pending,{})

    async def test_priority_stop_bypasses_ordinary_request_lock(self):
        device=SerialDevice("test",115200,lambda _: None,lambda *_: None)
        device.online=True
        def write(payload):
            future=device.pending[payload["id"]]
            future.set_result(dict(ok=True))
        device.write=write
        async with device.lock:
            await asyncio.wait_for(device.request("stop",priority=True),0.1)


if __name__ == "__main__":
    unittest.main()
