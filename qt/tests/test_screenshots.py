import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rcom.screenshots import import_screenshot, MAX_SCREENSHOT_BYTES, PNG_SIGNATURE


NAME = "screenshot-20261208-160000-0123456789ab.png"


class ScreenshotFilesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.inbox, self.images = self.root/"cache", self.root/"images"
        self.inbox.mkdir()
        self.images.mkdir()
        self.source = self.inbox/NAME
        self.pixels = PNG_SIGNATURE+b"fixture pixels"
        self.source.write_bytes(self.pixels)

    def test_import_saves_private_image_and_keeps_cache_for_console_acknowledgement(self):
        self.assertEqual(import_screenshot(self.inbox, self.images, NAME), NAME)
        self.assertEqual((self.images/NAME).read_bytes(), self.pixels)
        self.assertEqual((self.images/NAME).stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.source.exists())

    def test_existing_images_are_never_overwritten(self):
        (self.images/NAME).write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            import_screenshot(self.inbox, self.images, NAME)
        self.assertEqual((self.images/NAME).read_bytes(), b"existing")
        self.assertTrue(self.source.exists())

    def test_invalid_names_types_and_symlinks_are_rejected(self):
        for name in (None, "../"+NAME, "/tmp/"+NAME, "other.png"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                import_screenshot(self.inbox, self.images, name)
        self.source.unlink()
        self.source.symlink_to(self.root/"outside.png")
        with self.assertRaises(OSError):
            import_screenshot(self.inbox, self.images, NAME)
        self.source.unlink()
        self.source.mkdir()
        with self.assertRaises(ValueError):
            import_screenshot(self.inbox, self.images, NAME)
        self.assertEqual(list(self.images.iterdir()), [])

    def test_invalid_content_oversized_files_and_wrong_owner_are_rejected(self):
        self.source.write_bytes(b"not a PNG")
        with self.assertRaises(ValueError):
            import_screenshot(self.inbox, self.images, NAME)
        with self.source.open("wb") as handle:
            handle.truncate(MAX_SCREENSHOT_BYTES+1)
        with self.assertRaises(ValueError):
            import_screenshot(self.inbox, self.images, NAME)
        self.source.write_bytes(self.pixels)
        with patch("rcom.screenshots.os.getuid", return_value=os.getuid()+1):
            with self.assertRaises(ValueError):
                import_screenshot(self.inbox, self.images, NAME)
        self.assertEqual(list(self.images.iterdir()), [])

    def test_failed_write_removes_partial_image_and_keeps_cached_capture(self):
        with patch("rcom.screenshots.os.fsync", side_effect=OSError("Disk error")):
            with self.assertRaises(OSError):
                import_screenshot(self.inbox, self.images, NAME)
        self.assertEqual(list(self.images.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), self.pixels)
