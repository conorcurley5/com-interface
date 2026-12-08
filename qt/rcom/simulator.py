from __future__ import annotations

import asyncio
import time

from .protocol import DeviceError


class SimulatedDevice:
    """Explicit opt-in simulator with the same command names as CommandManager."""

    simulated = True

    def __init__(self, on_status, on_link):
        self.on_status, self.on_link = on_status, on_link
        self.online = False
        self.state = dict(statusword=0x40, controlword=0, modeDisplay=0, fault=False,
            enabled=False, homed=False, busy=False, moving=False, targetReached=True,
            positionActual=0, targetPosition=0, velocityActual=0, targetVelocity=0,
            torqueActual=0, targetTorque=0, homingConfigured=False,
            positionConfigured=False, velocityConfigured=False, maxVelocity=0)
        self.goal = None
        self.profile_registers = {}

    async def run(self):
        self.online = True
        self.on_link(True, "Simulator connected")
        previous = time.monotonic()
        try:
            while True:
                now = time.monotonic()
                dt, previous = now - previous, now
                s = self.state
                target = s["targetVelocity"]
                s["velocityActual"] += max(-1000*dt, min(1000*dt, target-s["velocityActual"]))
                if self.goal is not None:
                    delta = self.goal - s["positionActual"]
                    s["positionActual"] += max(-1000*dt, min(1000*dt, delta))
                    if abs(delta) < 1:
                        s.update(positionActual=self.goal, targetReached=True)
                        self.goal = None
                else:
                    s["positionActual"] += s["velocityActual"] * dt
                s["moving"] = self.goal is not None or abs(s["velocityActual"]) > 1
                self.on_status(dict(s))
                await asyncio.sleep(0.1)
        finally:
            self.online = False
            self.on_link(False, "Simulator stopped")

    async def request(self, cmd, *, timeout=35, priority=False, **params):
        if not self.online:
            raise DeviceError("Simulator offline")
        s = self.state
        if cmd == "get_status":
            return dict(s, ok=True, type="status")
        if cmd == "sdo_read":
            index=str(params.get("index", "6041")).upper()
            value=s["velocityActual"] if index=="606C" else s["positionActual"] if index=="6064" else s["modeDisplay"] if index=="6061" else self.profile_registers[index] if index in self.profile_registers else s["statusword"]
            return dict(ok=True, value=int(value))
        if cmd == "get_errors":
            return dict(ok=True, cached=True, faults=[0, 0, 0, 0])
        if cmd in ("enable", "fault_reset"):
            s.update(enabled=True, fault=False, statusword=0x27)
        elif cmd == "configure_homing":
            s["homingConfigured"] = True
        elif cmd == "home":
            if not s["homingConfigured"]:
                raise DeviceError("homing_not_configured")
            await asyncio.sleep(0.25)
            s.update(homed=True, enabled=True, positionActual=0, statusword=0x1427, modeDisplay=6,
                     velocityConfigured=False, positionConfigured=False)
        elif cmd == "configure_velocity":
            # The real firmware disables/reconfigures the drive and clears the
            # PDO target. Model that interruption so recipe regressions catch it.
            s.update(velocityConfigured=True, positionConfigured=False, maxVelocity=params["maxVelocity"], modeDisplay=3, targetVelocity=0)
            self.goal = None
            self.profile_registers.update({"6080": params["maxVelocity"], "6083": params["acceleration"],
                                           "6084": params["deceleration"], "6085": params["quickStopDeceleration"]})
        elif cmd == "configure_position":
            s.update(positionConfigured=True, velocityConfigured=False, modeDisplay=1, targetVelocity=0)
            self.goal = None
            self.profile_registers.update({"6081": params["profileVelocity"], "6083": params["profileAcceleration"],
                                           "6084": params["profileDeceleration"]})
        elif cmd == "sdo_write":
            index = str(params["index"]).upper()
            if index not in ("6081", "6083", "6084") or params.get("sub") != 0 or params.get("type") != "u32":
                raise DeviceError("unsupported_profile_register")
            self.profile_registers[index] = params["value"]
        elif cmd == "set_velocity":
            s["targetVelocity"] = params["value"]
        elif cmd == "move_abs":
            self.goal = params["position"]
            s.update(targetPosition=self.goal, targetReached=False)
        elif cmd == "wait_target":
            started = time.monotonic()
            while self.goal is not None:
                if time.monotonic() - started > params.get("timeoutMs", 10000)/1000:
                    raise DeviceError("target_timeout")
                await asyncio.sleep(0.05)
        elif cmd in ("stop", "stop_velocity", "stop_position"):
            self.goal = None
            s.update(targetVelocity=0, targetReached=True)
        else:
            raise DeviceError("unknown_command")
        self.on_status(dict(s))
        return dict(ok=True, cmd=cmd)
