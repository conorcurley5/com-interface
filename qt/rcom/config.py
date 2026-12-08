from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    port: str = "/dev/serial/by-id/CONFIGURE-ESP32-PORT"
    baud: int = 115200
    max_speed: int = 1500
    acceleration: int = 1000
    deceleration: int = 1000
    quick_stop_deceleration: int = 2000
    standstill_tolerance: int = 5
    standstill_settle_ms: int = 1000
    min_position: int = -100000
    max_position: int = 100000
    position_velocity: int = 1000
    position_timeout: int = 60
    # No physical homing method can be inferred from the firmware.
    homing_method: int | None = None
    homing_offset: int = 0
    homing_switch_speed: int = 200
    homing_zero_speed: int = 100
    homing_acceleration: int = 500
    homing_timeout: int = 60

    def __post_init__(self):
        if not isinstance(self.port, str) or not self.port.strip() or len(self.port) > 512 or any(ord(c) < 32 for c in self.port):
            raise ValueError("A serial port is required")
        for name, value in asdict(self).items():
            if name in ("port", "homing_method"):
                continue
            if type(value) is not int:
                raise ValueError(f"{name} must be an integer")
        if not 1 <= self.max_speed <= 32768:
            raise ValueError("max_speed must be 1–32768 (firmware limit)")
        if not 0 <= self.standstill_tolerance <= 100:
            raise ValueError("standstill_tolerance must be 0–100 drive units")
        if not 100 <= self.standstill_settle_ms <= 10000:
            raise ValueError("standstill_settle_ms must be 100–10000 milliseconds")
        if not -(2**31) <= self.min_position < self.max_position < 2**31:
            raise ValueError("Position limits must be ordered signed 32-bit values")
        for name in ("baud", "acceleration", "deceleration", "quick_stop_deceleration",
                     "position_velocity", "position_timeout", "homing_switch_speed",
                     "homing_zero_speed", "homing_acceleration", "homing_timeout"):
            if not 1 <= getattr(self, name) <= (600 if name.endswith("timeout") else 2**31 - 1):
                raise ValueError(f"{name} is outside the supported range")
        if self.position_velocity > self.max_speed:
            raise ValueError("position_velocity must not exceed max_speed")
        if self.homing_method is not None and (
            type(self.homing_method) is not int or not -128 <= self.homing_method <= 127
        ):
            raise ValueError("homing_method must be a signed 8-bit integer")
        if not -(2**31) <= self.homing_offset < 2**31:
            raise ValueError("homing_offset must be a signed 32-bit integer")

    @classmethod
    def load(cls, path: str | None, overrides: Path | None = None) -> Config:
        values = json.loads(Path(path).read_text()) if path else {}
        if overrides and overrides.exists():
            values.update(json.loads(overrides.read_text()))
        return cls(**values)


def save_json(path: Path, values: dict):
    """Replace a settings file atomically; keep the previous file on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(values, handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def default_socket() -> str:
    return os.environ.get("RCOM_SOCKET", f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/rcom-{os.getuid()}.sock")


def default_data() -> Path:
    return Path(os.environ.get("RCOM_DATA", str(Path.home() / ".local/share/rcom")))
