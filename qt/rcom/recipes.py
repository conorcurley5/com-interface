from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from .config import Config


def number(value, low, high, name, *, integer=False):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{name} must be between {low} and {high}")
    if integer and int(value) != value:
        raise ValueError(f"{name} must be a whole number")
    return int(value) if integer else float(value)


def validate_recipe(data: dict, config: Config) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Recipe must be an object")
    if data.get("version", 1) != 1:
        raise ValueError("Unsupported recipe schema version")
    name = data.get("name", "")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        raise ValueError("Recipe name must contain 1–64 characters")
    steps = data.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError("A recipe must contain 1–100 steps")
    if data.get("id") is not None and not isinstance(data["id"], str):
        raise ValueError("Recipe identifier must be a UUID string")
    result = {"id": str(UUID(data["id"])) if data.get("id") else str(uuid4()),
              "name": name.strip(), "steps": [], "version": 1}
    if "imaging" in data:
        imaging = data["imaging"]
        if not isinstance(imaging, dict) or imaging.get("trigger_mode", "On") not in ("On", "Off"):
            raise ValueError("Imaging trigger mode must be On or Off")
        result["imaging"] = dict(trigger_mode=imaging.get("trigger_mode", "On"),
            exposure_time=number(imaging.get("exposure_time", 100), 0.1, 1000000000, "Exposure time"))
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("Invalid recipe step")
        kind = step.get("kind")
        if kind == "speed":
            result["steps"].append({"kind": kind,
                "value": number(step.get("value"), -config.max_speed, config.max_speed, "Velocity", integer=True),
                "duration": number(step.get("duration"), 0.1, 86400, "Hold duration")})
        elif kind == "position":
            result["steps"].append({"kind": kind,
                "value": number(step.get("value"), config.min_position, config.max_position, "Position", integer=True)})
        elif kind == "wait":
            result["steps"].append({"kind": kind,
                "duration": number(step.get("duration"), 0.1, 86400, "Wait duration")})
        elif kind == "stop":
            result["steps"].append({"kind": kind})
        else:
            raise ValueError("Unsupported recipe step")
        if kind in ("speed", "position"):
            # Missing fields retain the installation defaults for older recipes.
            for key, label in (("acceleration", "Acceleration"), ("deceleration", "Deceleration")):
                if key in step:
                    result["steps"][-1][key] = number(step[key], 1, 2**31 - 1, label, integer=True)
            if kind == "position" and "position_velocity" in step:
                result["steps"][-1]["position_velocity"] = number(
                    step["position_velocity"], 1, config.max_speed, "Positioning velocity", integer=True)
    return result


class RecipeStore:
    def __init__(self, directory: Path, config: Config):
        self.directory, self.config = directory, config
        directory.mkdir(parents=True, exist_ok=True)
        self.warnings: list[str] = []

    def list(self):
        recipes = []
        self.warnings.clear()
        for path in sorted(self.directory.glob("*.json")):
            try:
                data = validate_recipe(json.loads(path.read_text()), self.config)
                if path.stem != data["id"]:
                    raise ValueError("Recipe identifier does not match filename")
                recipes.append(data)
            except (ValueError, TypeError, OSError, KeyError) as exc:
                self.warnings.append(f"{path.name}: {exc}")
        return sorted(recipes, key=lambda r: r["name"].casefold())

    def save(self, data):
        recipe = validate_recipe(data, self.config)
        destination = self.directory / f"{recipe['id']}.json"
        if not destination.exists() and sum(1 for _ in self.directory.glob("*.json")) >= 100:
            raise ValueError("The 100-recipe limit has been reached; delete an unused recipe first")
        fd, temp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(recipe, handle, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, destination)
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return recipe

    def get(self, ident):
        path = self.directory / f"{UUID(ident)}.json"
        return validate_recipe(json.loads(path.read_text()), self.config)

    def delete(self, ident):
        (self.directory / f"{UUID(ident)}.json").unlink()
