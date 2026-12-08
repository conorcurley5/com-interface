from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import asdict
from uuid import uuid4

from .config import Config, save_json
from .protocol import DeviceError
from .standstill import Standstill
from .recipes import RecipeStore, number, validate_recipe
from .recipe_imaging import RecipeImaging

LOG = logging.getLogger(__name__)


class Controller:
    """Hardware and recipe logic. Runs without an application or GUI event loop."""

    def __init__(self, config: Config, store: RecipeStore, config_path=None):
        self.config, self.store = config, store
        self.standstill = Standstill(config)
        self.config_path = config_path
        self.velocity_settings_applied = False
        self.position_settings_applied = False
        self.velocity_profile = None
        self.position_profile = None
        self.config_revision = 0
        self.config_error = ""
        self.config_saving = False
        self.recipe_storage_busy = False
        self.maintenance = ""
        self.device = None
        self.audit_sink = None
        self.online = False
        self.status = {}
        self.last_status = 0.0
        self.can_verified = 0.0
        self.error = ""
        self.link_message = "Waiting for controller"
        self.operation: asyncio.Task | None = None
        self.stopping = False
        self.recovery_required = True
        self.run = dict(state="idle", name="", step=0, total=0, elapsed=0, started=0)
        self.events = deque(maxlen=80)
        self.history = deque(maxlen=120)
        self._last_history = 0
        self.recipes = store.list()
        for warning in store.warnings:
            self.event("warning", f"Recipe could not be loaded: {warning}")

    def event(self, level, message):
        message = str(message)[:1000]
        self.events.appendleft(dict(time=time.strftime("%H:%M:%S"), level=level, message=message))
        LOG.log({"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}.get(level, logging.INFO), message)

    def audit(self, kind, message, data):
        if self.audit_sink:
            try:
                self.audit_sink("control", "info", kind, message, data)
            except Exception:
                LOG.warning("Session audit event could not be queued", exc_info=True)

    def on_link(self, online, message):
        changed = self.online != online
        self.online, self.link_message = online, message
        if changed:
            self.event("info" if online else "error", message)
        if online and changed:
            self.recovery_required = True
            self.operation = asyncio.create_task(self._connection_stop())
        if not online:
            self.standstill.reset()
            self.velocity_settings_applied = self.position_settings_applied = False
            self.status = {}
            self.history.clear()
            self.last_status = self.can_verified = 0
            self.recovery_required = True
            if self.operation and not self.operation.done():
                self.operation.cancel()
                if self.run["state"] == "running":
                    self.run["state"] = "interrupted"
            if changed:
                self.error = "Connection lost. Motion state is unknown; use the physical stop if required."

    async def _connection_stop(self):
        # A serial reconnect must never allow a retained setpoint to keep running.
        # Do not enable, home, reset faults or replay motion during reconciliation.
        try:
            await self.device.request("stop", priority=True)
            await self.wait_stopped()
            self.event("info", "Reconnect stop completed. Operator recovery is required.")
        except (DeviceError, OSError) as exc:
            self.error = f"Reconnect stop could not be verified: {exc}. Use the physical stop."
            self.event("error", self.error)
        finally:
            self.recovery_required = True

    def on_status(self, status):
        if not isinstance(status, dict):
            raise DeviceError("Invalid controller telemetry")
        for key in ("enabled", "homed", "fault", "busy", "moving"):
            if key in status and type(status[key]) is not bool:
                raise DeviceError(f"Invalid telemetry field: {key}")
        for key in ("statusword", "velocityActual", "positionActual", "modeDisplay"):
            if key in status and (type(status[key]) not in (int, float) or not -2**31 <= status[key] < 2**31):
                raise DeviceError(f"Invalid telemetry field: {key}")
        self.status = dict(status)
        self.standstill.observe(status.get("velocityActual"), status.get("moving", False))
        now = time.monotonic()
        self.last_status = now
        if now - self._last_history >= 0.5:
            self.history.append(status.get("velocityActual", 0))
            self._last_history = now
        if status.get("fault"):
            if not self.error:
                self.error = "Drive fault detected. Inspect the instrument before resetting."
                self.event("error", self.error)
            self.recovery_required = True
            if self.operation and not self.operation.done():
                self.operation.cancel()
                if self.run["state"] == "running":
                    self.run["state"] = "faulted"
                # Stop is permitted by firmware while another operation is busy.
                asyncio.create_task(self._fault_stop())

    async def _fault_stop(self):
        try:
            await self.stop()
        except DeviceError:
            pass  # stop() has already latched and recorded the failure.

    @property
    def busy(self):
        return self.stopping or bool(self.operation and not self.operation.done())

    def ready(self):
        return (not self.maintenance and self.online and time.monotonic() - self.last_status < 2
            and time.monotonic() - self.can_verified < 3
            and not self.recovery_required and self.status.get("enabled") is True
            and self.status.get("homed") is True and not self.status.get("fault"))

    def snapshot(self):
        run = dict(self.run)
        if run["state"] == "running":
            run["elapsed"] = round(time.monotonic() - run["started"], 1)
        if "completedSteps" in run:
            fraction = run.get("stepProgress", 0)
            if run.get("phase") == "holding":
                fraction = max(0, min(1, (run["elapsed"]-(run["holdStarted"]-run["started"]))/run["holdDuration"]))
            completed = run.get("completedSteps", 0)
            run["stepProgress"] = fraction
            # Reserve 100% for verified final stop and recording finalization.
            run["progress"] = 1 if run["state"] == "completed" else min(0.99, (completed+fraction)/max(1, run["total"]))
            run["remainingSeconds"] = self.remaining_time(run, time.monotonic())
        return dict(type="snapshot", online=self.online, simulated=bool(self.device and self.device.simulated),
            maintenance=self.maintenance,
            standstill=self.standstill.snapshot(),
            ready=bool(self.ready()), busy=self.busy, stopping=self.stopping,
            recoveryRequired=self.recovery_required, linkMessage=self.link_message,
            canVerified=self.online and time.monotonic() - self.can_verified < 3,
            status=self.status, error=self.error, run=run, recipes=self.recipes,
            events=list(self.events), history=list(self.history), config=asdict(self.config),
            configWritable=self.config_path is not None, configRevision=self.config_revision,
            configSaving=self.config_saving, configError=self.config_error)

    def remaining_time(self, run, now):
        if run["state"] == "completed":
            return 0
        if run["state"] != "running" or run.get("phase") in ("preparing", "finishing", "stopping"):
            return None
        steps = run.get("steps", [])
        index = run.get("step", 0)-1
        if not 0 <= index < len(steps) or "stepStarted" not in run:
            return None
        current = steps[index]
        timings = {kind: list(values) for kind, values in run.get("motionTimings", {}).items()}
        position_remaining = None
        if run.get("phase") == "holding":
            timings.setdefault(current["kind"], []).append(max(0,run["holdStarted"]-run["stepStarted"]))
        elif current["kind"] == "position":
            start = run.get("stepStartPosition")
            actual = self.status.get("positionActual")
            if start is not None and actual is not None and current["value"] != start:
                fraction = min(1, max(0,(actual-start)/(current["value"]-start)))
                if fraction > 0.02:
                    duration = (now-run["stepStarted"])/fraction
                    position_remaining = max(0,duration*(1-fraction))
                    timings.setdefault("position", []).append(duration)
        measured = [value for values in timings.values() for value in values]
        if not measured:
            return None
        fallback = sum(measured)/len(measured)
        def motion(kind):
            values = timings.get(kind, [])
            return sum(values)/len(values) if values else fallback
        remaining = self.config.standstill_settle_ms/1000
        for step in steps[index+1:]:
            remaining += step.get("duration", 0)+motion(step["kind"])
        if run.get("phase") == "holding":
            remaining += max(0,run["holdDuration"]-(now-run["holdStarted"]))
        else:
            remaining += current.get("duration",0)
            remaining += position_remaining if position_remaining is not None else max(0,motion(current["kind"])-(now-run["stepStarted"]))
        return round(max(0,remaining),1)

    async def verify_can(self):
        result = await self.device.request("sdo_read", index="6041", sub=0, type="u16", timeout=5)
        word = result.get("value")
        if type(word) is not int or not 0 <= word <= 0xffff:
            raise DeviceError("Invalid drive statusword response")
        self.can_verified = time.monotonic()
        self.status.update(statusword=word, fault=bool(word & 8), enabled=(word & 0x6f) == 0x27)
        if word & 8:
            raise DeviceError("Drive fault is active")

    async def monitor(self):
        while True:
            if self.online and not self.maintenance and not self.busy and not self.status.get("busy"):
                try:
                    await self.verify_can()
                except (DeviceError, OSError) as exc:
                    self.can_verified = 0
                    if not self.recovery_required:
                        self.error = f"Drive communication failed: {exc}"
                        self.recovery_required = True
                        self.event("error", self.error)
                        try:
                            await self.stop()
                        except DeviceError:
                            pass
            await asyncio.sleep(0.75)

    async def ensure_ready(self):
        if self.recovery_required or not self.online:
            raise DeviceError("Recover the controller connection before requesting motion")
        await self.verify_can()
        if not self.ready():
            raise DeviceError("Enable and home the drive before requesting motion")

    async def fresh_status(self):
        result = await self.device.request("get_status", timeout=3)
        self.on_status(result.get("status", result))

    async def profile_active(self, mode, configured):
        """Use acknowledged setup; missing optional telemetry is not a reset."""
        applied = self.velocity_settings_applied if mode == 3 else self.position_settings_applied
        if not applied:
            return False
        if self.status.get("modeDisplay", mode) != mode or self.status.get(configured) is False:
            # A queued telemetry packet can predate the configuration reply.
            # Confirm a reported mode/configuration loss before acting on it.
            await self.fresh_status()
        return self.status.get("modeDisplay", mode) == mode and self.status.get(configured) is not False

    async def update_profile(self, previous, profile, registers):
        """Change only ramp/profile registers, without disabling the drive or PDOs."""
        self.velocity_settings_applied = self.position_settings_applied = False
        for old, value, index in zip(previous, profile, registers):
            if old != value:
                await self.device.request("sdo_write", index=index, sub=0, type="u32", value=value)

    async def configure_velocity(self, acceleration=None, deceleration=None, *, continuation=False):
        c = self.config
        acceleration = number(c.acceleration if acceleration is None else acceleration, 1, 2**31-1, "Acceleration", integer=True)
        deceleration = number(c.deceleration if deceleration is None else deceleration, 1, 2**31-1, "Deceleration", integer=True)
        profile = (c.max_speed, acceleration, deceleration, c.quick_stop_deceleration)
        active = await self.profile_active(3, "velocityConfigured")
        if continuation and not active:
            raise DeviceError("Velocity mode/configuration was lost during the recipe; recover before continuing")
        if active and self.velocity_profile and (self.velocity_profile[0], self.velocity_profile[3]) == (profile[0], profile[3]):
            if self.velocity_profile != profile:
                await self.update_profile(self.velocity_profile[1:3], profile[1:3], ("6083", "6084"))
                self.velocity_profile = profile
                self.velocity_settings_applied = True
        else:
            if continuation:
                raise DeviceError("Velocity limits changed during the recipe; recover before continuing")
            if self.position_settings_applied or self.status.get("modeDisplay") == 1:
                await self.device.request("stop", priority=True)
                await self.wait_stopped()
            # Modes share drive profile registers; invalidate before writing, including on failure.
            self.velocity_settings_applied = self.position_settings_applied = False
            await self.device.request("configure_velocity", maxVelocity=c.max_speed,
                acceleration=acceleration, deceleration=deceleration,
                quickStopDeceleration=c.quick_stop_deceleration)
            await self.fresh_status()
            self.velocity_profile = profile
            self.velocity_settings_applied = True

    async def wait_stopped(self):
        # Read actual speed; a stop acknowledgment is not proof of zero motion.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            await self.fresh_status()
            await self.read_velocity()
            if self.standstill.snapshot()["settled"] and not self.status.get("busy"):
                return
            await asyncio.sleep(0.1)
        raise DeviceError("Zero velocity could not be verified")

    async def read_velocity(self):
        # Read 0x606C directly: a cached PDO sample cannot prove standstill.
        response = await self.device.request("sdo_read", index="606C", sub=0, type="i32", timeout=5)
        value = response.get("value")
        if type(value) is not int or not -2**31 <= value < 2**31:
            raise DeviceError("Invalid actual velocity response")
        self.status["velocityActual"] = value
        self.standstill.observe(value, self.status.get("moving", False))
        return value

    async def speed(self, value, *, acceleration=None, deceleration=None, continuation=False):
        value = number(value, -self.config.max_speed, self.config.max_speed, "Velocity", integer=True)
        await self.ensure_ready()
        await self.configure_velocity(acceleration, deceleration, continuation=continuation)
        await self.device.request("set_velocity", value=value)

    async def position(self, value, *, acceleration=None, deceleration=None, position_velocity=None, continuation=False):
        c = self.config
        value = number(value, c.min_position, c.max_position, "Position", integer=True)
        acceleration = number(c.acceleration if acceleration is None else acceleration, 1, 2**31-1, "Acceleration", integer=True)
        deceleration = number(c.deceleration if deceleration is None else deceleration, 1, 2**31-1, "Deceleration", integer=True)
        position_velocity = number(c.position_velocity if position_velocity is None else position_velocity, 1, c.max_speed, "Positioning velocity", integer=True)
        profile = (position_velocity, acceleration, deceleration)
        await self.ensure_ready()
        active = await self.profile_active(1, "positionConfigured")
        if continuation and (not active or self.position_profile is None):
            raise DeviceError("Position mode/configuration was lost during the recipe; recover before continuing")
        if active and self.position_profile:
            if self.position_profile != profile:
                await self.update_profile(self.position_profile, profile, ("6081", "6083", "6084"))
                self.position_profile = profile
                self.position_settings_applied = True
        else:
            await self.device.request("stop", priority=True)
            await self.wait_stopped()
            self.velocity_settings_applied = self.position_settings_applied = False
            await self.device.request("configure_position", profileVelocity=position_velocity,
                profileAcceleration=acceleration, profileDeceleration=deceleration, endVelocity=0,
                motionProfileType=0)
            self.position_profile = profile
            self.position_settings_applied = True
            await self.fresh_status()
        await self.device.request("move_abs", position=value)
        # move_abs acknowledges the setpoint, not arrival at the target.
        await self.device.request("wait_target", timeoutMs=c.position_timeout*1000,
                                  timeout=c.position_timeout+5)
        await self.fresh_status()

    async def recover(self):
        if not self.online:
            raise DeviceError("Controller is disconnected")
        await self.device.request("stop", priority=True)
        await self.wait_stopped()
        await self.verify_can()
        self.recovery_required = False
        self.error = ""
        self.event("info", "Connection recovered; zero velocity verified")

    async def enable(self):
        if self.recovery_required:
            raise DeviceError("Recover the connection first")
        await self.verify_can()
        await self.device.request("enable")
        await self.fresh_status()

    async def home(self):
        c = self.config
        if self.recovery_required or not self.status.get("enabled"):
            raise DeviceError("Recover the connection and enable the drive first")
        if c.homing_method is None:
            raise DeviceError("Set a verified homing method in the installation configuration first")
        await self.device.request("stop", priority=True)
        await self.wait_stopped()
        await self.device.request("configure_homing", method=c.homing_method, offset=c.homing_offset,
            searchSwitch=c.homing_switch_speed, searchZero=c.homing_zero_speed,
            accel=c.homing_acceleration, timeoutMs=c.homing_timeout*1000)
        await self.device.request("home", timeoutMs=c.homing_timeout*1000, timeout=c.homing_timeout+5)
        await self.fresh_status()

    async def reset_fault(self):
        if not self.online:
            raise DeviceError("Controller is disconnected")
        # Firmware fault_reset also enables the drive. Never silently issue it.
        await self.device.request("fault_reset")
        await self.fresh_status()
        self.recovery_required = True
        self.error = "Fault reset requested. Recover the connection before motion."

    async def run_recipe(self, recipe):
        await self.ensure_ready()
        self.run = dict(state="running", name=recipe["name"], step=0,
                        recipeId=recipe["id"], runId=uuid4().hex, steps=[dict(step) for step in recipe["steps"]],
                        imaging=recipe.get("imaging"), total=len(recipe["steps"]), elapsed=0,
                        started=time.monotonic(), completedSteps=0, stepProgress=0, progress=0,
                        phase="preparing", recording={}, motionTimings={})
        self.event("info", f"Recipe started: {recipe['name']}")
        self.audit("recipe", "Recipe definition and effective settings", dict(recipe=recipe,config=asdict(self.config),runId=self.run["runId"]))
        session = RecipeImaging() if "imaging" in recipe else None
        if session:
            session.metadata_source = self.recording_sample
        motion = watcher = None
        outcome = "failed"
        try:
            await self.device.request("stop", priority=True)
            await self.wait_stopped()
            if session:
                await session.start(recipe, bool(self.device.simulated))
                motion = asyncio.create_task(self._run_recipe_steps(recipe))
                watcher = asyncio.create_task(session.watch())
                done, _ = await asyncio.wait((motion, watcher), return_when=asyncio.FIRST_COMPLETED)
                if watcher in done:
                    await watcher
                await motion
            else:
                await self._run_recipe_steps(recipe)
            outcome = "completed"
        except BaseException as exc:
            outcome = "cancelled" if isinstance(exc, asyncio.CancelledError) else "failed"
            self.run["elapsed"] = round(time.monotonic()-self.run["started"], 1)
            current = self.snapshot()["run"]
            self.run.update(stepProgress=current.get("stepProgress", 0), phase="stopping")
            if motion:
                if not motion.done():
                    motion.cancel()
                await asyncio.gather(motion, return_exceptions=True)
            # Issue the motion stop before waiting for a video encoder or camera
            # settings restoration, including cancellation during camera setup.
            try:
                await self.device.request("stop", priority=True)
            except (DeviceError, OSError):
                pass
            raise
        finally:
            if watcher:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            if session:
                try:
                    recording = await session.finish(outcome)
                    if isinstance(recording, dict):
                        self.run["recording"] = recording
                except Exception as exc:
                    self.event("error", "Recipe imaging cleanup failed: "+str(exc))
                    if outcome == "completed":
                        raise
            self.run["elapsed"] = round(time.monotonic()-self.run["started"], 1)
        self.run["state"] = "completed"
        self.run.update(progress=1, phase="completed")
        self.event("info", f"Recipe completed: {recipe['name']}")

    def recording_sample(self):
        steps = self.run.get("steps", [])
        index = self.run.get("step", 0)-1
        step = steps[index] if 0 <= index < len(steps) else {}
        mode = {"speed": "Velocity", "position": "Position", "wait": "Wait", "stop": "Stop"}.get(step.get("kind"), "Preparing")
        target = step.get("value") if mode in ("Velocity", "Position") else 0 if mode in ("Wait", "Stop") else None
        if self.run.get("phase") in ("finishing", "stopping"):
            mode, target = "Stop", 0
        return dict(step=self.run.get("step", 0), total=self.run.get("total", 0), mode=mode, target=target,
                    velocity=self.status.get("velocityActual"), position=self.status.get("positionActual"),
                    observedAt=self.last_status)

    async def _run_recipe_steps(self, recipe):
        for index, step in enumerate(recipe["steps"]):
            self.run["step"] = index + 1
            self.audit("step", "Recipe step started", dict(runId=self.run.get("runId"),step=index+1,total=len(recipe["steps"]),parameters=step))
            self.run.update(stepProgress=0, completedSteps=index, phase="moving", stepStarted=time.monotonic(),
                            stepStartPosition=self.status.get("positionActual"))
            kind = step["kind"]
            if kind == "speed":
                await self.speed(step["value"], acceleration=step.get("acceleration"), deceleration=step.get("deceleration"),
                                 continuation=index>0 and recipe["steps"][index-1]["kind"] == "speed")
                # Duration is a hold after measured target speed is attained.
                deadline = time.monotonic() + 60
                while True:
                    await self.verify_can()
                    await self.fresh_status()
                    actual = await self.read_velocity()
                    if abs(actual-step["value"]) <= max(1, abs(step["value"])*0.02):
                        break
                    if time.monotonic() > deadline:
                        raise DeviceError("Target velocity was not reached within 60 seconds")
                    await asyncio.sleep(0.1)
                await self.hold_step(step["duration"])
            elif kind == "position":
                await self.position(step["value"], acceleration=step.get("acceleration"),
                                    deceleration=step.get("deceleration"), position_velocity=step.get("position_velocity"),
                                    continuation=index>0 and recipe["steps"][index-1]["kind"] == "position")
            elif kind == "stop":
                await self.device.request("stop", priority=True)
                await self.wait_stopped()
            elif kind == "wait":
                await self.device.request("stop", priority=True)
                await self.wait_stopped()
                await self.hold_step(step["duration"])
            elapsed = time.monotonic()-self.run["stepStarted"]
            self.run["motionTimings"].setdefault(kind, []).append(max(0,elapsed-step.get("duration",0)))
            self.run.update(completedSteps=index+1, stepProgress=0, phase="between_steps")
        self.run["phase"] = "finishing"
        await self.device.request("stop", priority=True)
        await self.wait_stopped()

    async def hold_step(self, duration):
        self.run.update(phase="holding", holdStarted=time.monotonic(), holdDuration=duration)
        await self.hold(duration)
        self.run.update(phase="moving", stepProgress=1)

    async def hold(self, duration):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            await self.verify_can()
            await self.fresh_status()
            if not self.ready():
                raise DeviceError("Instrument readiness was lost during recipe")
            await asyncio.sleep(min(0.5, max(0, deadline-time.monotonic())))

    async def stop(self):
        if self.stopping:
            return
        self.stopping = True
        self.recovery_required = True
        task = self.operation
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.run["state"] == "running":
                self.run["elapsed"] = round(time.monotonic()-self.run["started"], 1)
                self.run["state"] = "cancelled"
        try:
            await self.device.request("stop", priority=True)
            await self.wait_stopped()
            await self.verify_can()
            self.recovery_required = False
            self.event("info", "Controlled stop completed; zero velocity verified")
        except (DeviceError, OSError) as exc:
            self.error = f"Stop could not be verified: {exc}. Use the physical stop."
            self.event("error", self.error)
            raise DeviceError(self.error) from exc
        finally:
            self.stopping = False

    async def _execute(self, action, work):
        try:
            await work()
            label = "Velocity" if action == "speed" else action.replace("_", " ").capitalize()
            self.event("info", f"{label} completed")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.error = str(exc)
            self.event("error", self.error)
            self.recovery_required = True
            if self.run["state"] == "running":
                self.run["state"] = "faulted"
            try:
                await self.device.request("stop", priority=True)
            except (DeviceError, OSError):
                pass

    async def dispatch(self, message):
        action = message.get("action")
        if self.maintenance and action != "stop":
            raise DeviceError("Shutdown is in progress" if self.maintenance=="shutdown" else "Finish the firmware update before controlling the instrument")
        if action == "stop" and getattr(self.device, "suspended", False):
            raise DeviceError("Serial is paused for firmware programming; use the physical stop if required")
        if self.recipe_storage_busy and action in ("save_recipe", "delete_recipe", "save_config", "run_recipe"):
            raise DeviceError("Wait for the recipe file transfer to finish")
        if action == "stop":
            await self.stop()
            return {}
        if action == "save_config":
            if self.busy or self.status.get("busy"):
                raise DeviceError("Stop motion and wait for the current operation before changing instrument settings")
            if self.config_path is None:
                raise ValueError("Instrument settings storage is unavailable")
            values = message.get("config")
            if not isinstance(values, dict) or set(values) != set(asdict(self.config)):
                raise ValueError("Submit all instrument configuration fields")
            candidate = Config(**values)
            for recipe in self.recipes:
                try:
                    validate_recipe(recipe, candidate)
                except ValueError as exc:
                    raise ValueError(f"Saved recipe '{recipe['name']}' exceeds the new limits: {exc}") from exc
            self.config_saving = True
            self.config_error = ""
            async def save_configuration():
                try:
                    if self.online:
                        await self.fresh_status()
                        await self.read_velocity()
                        if self.status.get("busy") or not self.standstill.snapshot()["settled"]:
                            raise DeviceError("Stop motion before changing instrument settings")
                    save_json(self.config_path, asdict(candidate))
                    serial_changed = (candidate.port, candidate.baud) != (self.config.port, self.config.baud)
                    self.config = self.store.config = candidate
                    self.standstill.configure(candidate)
                    self.velocity_settings_applied = self.position_settings_applied = False
                    self.recovery_required = True
                    self.config_revision += 1
                    if serial_changed and not self.device.simulated:
                        self.device.reconfigure(candidate.port, candidate.baud)
                    self.event("info", "Instrument settings saved. Recover the connection before motion.")
                except asyncio.CancelledError:
                    self.config_error = "Instrument settings save cancelled"
                    raise
                except Exception as exc:
                    self.config_error = str(exc)
                    self.event("error", f"Instrument settings were not saved: {exc}")
                finally:
                    self.config_saving = False
            self.operation = asyncio.create_task(save_configuration())
            self.operation.add_done_callback(lambda task: setattr(self, "config_saving", False) if self.operation is task else None)
            return dict(accepted=True)
        if action == "save_recipe":
            if self.busy:
                raise DeviceError("Wait for the current operation before editing recipes")
            recipe = self.store.save(message.get("recipe"))
            self.recipes = self.store.list()
            self.event("info", f"Recipe saved: {recipe['name']}")
            return dict(recipe=recipe)
        if action == "delete_recipe":
            if self.busy:
                raise DeviceError("Wait for the current operation before editing recipes")
            self.store.delete(message.get("recipeId"))
            self.recipes = self.store.list()
            return {}
        if self.busy or self.status.get("busy"):
            raise DeviceError("An instrument operation is already in progress")
        if action == "speed":
            value = number(message.get("value"), -self.config.max_speed, self.config.max_speed, "Velocity", integer=True)
            acceleration = number(message.get("acceleration", self.config.acceleration), 1, 2**31-1, "Acceleration", integer=True)
            deceleration = number(message.get("deceleration", self.config.deceleration), 1, 2**31-1, "Deceleration", integer=True)
            work = lambda: self.speed(value, acceleration=acceleration, deceleration=deceleration)
        elif action == "position":
            value = number(message.get("value"), self.config.min_position, self.config.max_position, "Position", integer=True)
            acceleration = number(message.get("acceleration", self.config.acceleration), 1, 2**31-1, "Acceleration", integer=True)
            deceleration = number(message.get("deceleration", self.config.deceleration), 1, 2**31-1, "Deceleration", integer=True)
            position_velocity = number(message.get("position_velocity", self.config.position_velocity), 1, self.config.max_speed, "Positioning velocity", integer=True)
            work = lambda: self.position(value, acceleration=acceleration, deceleration=deceleration, position_velocity=position_velocity)
        elif action == "run_recipe":
            recipe = self.store.get(message.get("recipeId"))
            work = lambda: self.run_recipe(recipe)
        elif action == "recover":
            work = self.recover
        elif action == "enable":
            work = self.enable
        elif action == "home":
            work = self.home
        elif action == "reset_fault":
            work = self.reset_fault
        elif action == "read_errors":
            async def work():
                result = await self.device.request("get_errors")
                self.event("info", f"Cached fault memory: {result.get('faults', [])}")
        else:
            raise ValueError("Unknown console action")
        self.operation = asyncio.create_task(self._execute(action, work))
        return dict(accepted=True)
