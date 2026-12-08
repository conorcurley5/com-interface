import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rcom.notifications import DEFAULTS, NotificationSettings
from rcom.settings import HostSettings


class NotificationSettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "notifications.json"
        self.settings = NotificationSettings(self.path)

    def test_defaults_and_partial_changes_persist_after_restart(self):
        self.assertEqual(self.settings.state, DEFAULTS)
        self.settings.save(dict(showInfo=False, durationMs=4500))
        self.settings.save(dict(pauseOnHover=True))
        reloaded = NotificationSettings(self.path)
        self.assertEqual(reloaded.state, dict(DEFAULTS, showInfo=False, durationMs=4500, pauseOnHover=True))
        self.assertEqual(json.loads(self.path.read_text()), reloaded.state)

    def test_invalid_requests_preserve_disk_and_active_preferences(self):
        self.settings.save(dict(durationMs=3000))
        previous = self.path.read_text()
        for values in (None, [], {}, dict(unknown=True), dict(enabled=1), dict(showErrors="false"),
                       dict(durationMs=True), dict(durationMs=999), dict(durationMs=60001),
                       dict(durationMs=3000.5), dict(showInfo=False, durationMs=0)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.settings.save(values)
            self.assertEqual(self.settings.state, DEFAULTS)
            self.assertEqual(self.path.read_text(), previous)

    def test_failed_write_preserves_active_preferences(self):
        with patch("rcom.notifications.save_json", side_effect=OSError("Read only")):
            with self.assertRaises(OSError):
                self.settings.save(dict(enabled=False))
        self.assertEqual(self.settings.state, DEFAULTS)
        self.assertFalse(self.path.exists())

    def test_invalid_saved_preferences_fall_back_to_defaults(self):
        for text in ("{", "[]", '{"durationMs":0}', '{"showInfo":1}'):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertEqual(NotificationSettings(self.path).state, DEFAULTS)

    def test_host_snapshot_and_save_are_independent_of_firmware_and_network_jobs(self):
        host = HostSettings(self.root)
        host.firmware.state.update(active=True, busy=True, phase="preparing")
        host.busy = True
        self.assertEqual(host.dispatch(dict(action="notifications_save", notifications=dict(showWarnings=False))), dict(accepted=True))
        self.assertFalse(host.snapshot()["notifications"]["showWarnings"])
        self.assertTrue(host.busy)
        self.assertTrue(host.firmware.state["active"])
        self.assertEqual(HostSettings(self.root).snapshot()["notifications"], dict(DEFAULTS, showWarnings=False))
