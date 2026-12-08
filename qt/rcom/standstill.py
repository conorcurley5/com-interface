"""One tolerance and continuous settling policy for reported standstill."""
from __future__ import annotations

import math
import time


IDLE_RUN_STATES = {"idle", "completed", "cancelled", "interrupted", "faulted"}
FRESH_SECONDS = 2


def numeric_speed(value):
    return type(value) in (int, float) and math.isfinite(value)


class Standstill:
    def __init__(self, config, clock=None):
        self.clock = clock or time.monotonic
        self.config = config
        self.reset()

    def reset(self):
        self.last_sample = self.since = None
        self.samples = 0
        self.within = False

    def configure(self, config):
        if (config.standstill_tolerance, config.standstill_settle_ms) != (
                self.config.standstill_tolerance, self.config.standstill_settle_ms):
            self.reset()
        self.config = config

    def observe(self, velocity, moving=False):
        now = self.clock()
        if self.last_sample is not None and now - self.last_sample > FRESH_SECONDS:
            self.reset()
        if not numeric_speed(velocity):
            self.reset()
            return
        self.last_sample = now
        self.within = not moving and abs(velocity) <= self.config.standstill_tolerance
        if not self.within:
            self.since, self.samples = None, 0
        else:
            if self.since is None:
                self.since = now
            self.samples += 1

    def snapshot(self):
        now = self.clock()
        known = self.last_sample is not None and now - self.last_sample <= FRESH_SECONDS
        return dict(tolerance=self.config.standstill_tolerance, settleMs=self.config.standstill_settle_ms,
                    known=known, withinTolerance=known and self.within,
                    settled=known and self.within and self.samples >= 2 and self.since is not None
                    and now - self.since >= self.config.standstill_settle_ms / 1000)


def require_update_idle(snapshot):
    status = snapshot["status"]
    if (snapshot["busy"] or snapshot["stopping"] or status.get("busy") or status.get("moving")
            or snapshot["run"]["state"] not in IDLE_RUN_STATES):
        raise ValueError("Stop the instrument and recipe before updating")
    velocity = status.get("velocityActual")
    config = snapshot.get("config", {})
    if numeric_speed(velocity):
        if abs(velocity) > config.get("standstill_tolerance", 5):
            raise ValueError("Stop the instrument and recipe before updating")
        if "standstill" in snapshot and not snapshot["standstill"].get("settled", False):
            raise ValueError("Wait for the reported speed to settle within the standstill tolerance before updating")
    # Preserve the existing disconnected/uncommissioned update path. Missing
    # telemetry is not a standstill measurement; no settled state is fabricated.
