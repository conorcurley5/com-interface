"""Persisted preferences for notification popups; history remains available."""
from __future__ import annotations

import json
from pathlib import Path

from .config import save_json


DEFAULTS = dict(enabled=True, showInfo=True, showWarnings=True, showErrors=True,
                durationMs=3000, showProgress=True, pauseOnHover=False)


class NotificationSettings:
    def __init__(self, path: Path):
        self.path = path
        self.state = dict(DEFAULTS)
        try:
            self.state.update(self.validate(json.loads(path.read_text())))
        except (OSError, ValueError):
            pass

    @staticmethod
    def validate(values):
        if not isinstance(values, dict) or not values or set(values) - DEFAULTS.keys():
            raise ValueError("Invalid notification settings")
        for key, value in values.items():
            if key == "durationMs":
                if type(value) is not int or not 1000 <= value <= 60000:
                    raise ValueError("Notification duration must be between 1 and 60 seconds")
            elif type(value) is not bool:
                raise ValueError("Notification options must be true or false")
        return values

    def save(self, values):
        candidate = dict(self.state, **self.validate(values))
        save_json(self.path, candidate)
        self.state = candidate
