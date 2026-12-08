"""Exercise real image/video decoding without a display or physical instrument."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QT_AVAILABLE = importlib.util.find_spec("PySide6") is not None
if QT_AVAILABLE:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QGuiApplication, QImage
    from PySide6.QtTest import QTest
    from rcom.camera_gui import CameraImages
    from rcom.media_gui import MediaPreview

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@unittest.skipUnless(QT_AVAILABLE, "PySide6 is optional")
class MediaPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.png = self.root/"frame #1.png"
        image = QImage(64, 48, QImage.Format_RGB888)
        image.fill(0xff5458fb)
        self.assertTrue(image.save(str(self.png)))
        self.images = CameraImages()
        self.preview = MediaPreview(self.images)
        self.addCleanup(self.dispose)

    def dispose(self):
        self.preview.shutdown()
        self.preview.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def until(self, condition, timeout=5):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            if condition():
                return
            QTest.qWait(20)
        self.fail(f"Preview condition timed out: {self.preview.state}")

    def test_native_image_works_without_ffmpeg_and_closes_cleanly(self):
        with patch("rcom.media_gui.shutil.which", return_value=None):
            self.preview.open(self.png.as_uri(), "image")
        self.assertTrue(self.preview.state["nativeImage"])
        self.assertEqual(self.preview.state["name"], self.png.name)
        self.assertEqual((self.preview.state["width"], self.preview.state["height"]), (64, 48))
        self.assertEqual(self.preview.state["error"], "")
        self.preview.close()
        self.assertFalse(self.preview.state["active"])
        self.assertIsNone(self.preview.process)

    def test_nonlocal_missing_or_linked_media_is_rejected(self):
        link = self.root/"link.png"
        link.symlink_to(self.png)
        for url in ("https://example.com/image.png", link.as_uri(), (self.root/"missing.png").as_uri()):
            with self.subTest(url=url):
                self.preview.open(url, "image")
                self.assertTrue(self.preview.state["error"])
                self.assertIsNone(self.preview.process)

    def test_missing_video_decoder_reports_install_message(self):
        movie = self.root/"movie.mp4"
        movie.write_bytes(b"video")
        with patch("rcom.media_gui.shutil.which", return_value=None):
            self.preview.open(movie.as_uri(), "video")
        self.assertIn("sudo apt install ffmpeg", self.preview.state["error"])
        self.assertFalse(self.preview.state["loading"])

    @unittest.skipUnless(FFMPEG, "FFmpeg is optional")
    def test_tiff_is_converted_without_a_qt_tiff_plugin(self):
        tiff = self.root/"capture.tiff"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.png), "-frames:v", "1", "-threads", "1", str(tiff)], check=True)
        self.preview.open(tiff.as_uri(), "image")
        if self.preview.state["nativeImage"]:
            self.preview.retryImage()
        self.until(lambda: bool(self.preview.state["frameSource"]) or bool(self.preview.state["error"]))
        self.assertEqual(self.preview.state["error"], "")
        self.assertEqual((self.images.image.width(), self.images.image.height()), (64, 48))

    @unittest.skipUnless(FFMPEG, "FFmpeg is optional")
    def test_video_poster_play_pause_seek_replay_and_resource_release(self):
        movie = self.root/"movie with spaces.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10",
            "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "1", str(movie)], check=True)
        self.preview.open(movie.as_uri(), "video")
        self.until(lambda: bool(self.preview.state["frameSource"]) or bool(self.preview.state["error"]))
        self.assertEqual(self.preview.state["error"], "")
        self.assertEqual((self.images.image.width(), self.images.image.height()), (64, 48))
        self.assertAlmostEqual(self.preview.state["duration"], 2, delta=0.1)
        self.assertFalse(self.preview.state["playing"])
        self.preview.togglePlayback()
        self.until(lambda: self.preview.state["position"] > 0.1)
        self.preview.togglePlayback()
        paused = self.preview.state["position"]
        QTest.qWait(200)
        self.assertEqual(self.preview.state["position"], paused)
        previous = self.preview.state["frameSource"]
        self.preview.seek(1)
        self.until(lambda: self.preview.state["frameSource"] != previous)
        self.assertAlmostEqual(self.preview.state["position"], 1, delta=0.1)
        self.preview.togglePlayback()
        self.until(lambda: self.preview.state["ended"])
        self.assertFalse(self.preview.state["playing"])
        self.preview.togglePlayback()
        self.assertEqual(self.preview.state["position"], 0)
        self.preview.close()
        self.assertIsNone(self.preview.process)
        self.assertFalse(self.preview.state["active"])
        self.assertTrue(self.images.image.isNull())

    @unittest.skipUnless(FFMPEG, "FFmpeg is optional")
    def test_corrupt_video_fails_and_next_image_can_still_open(self):
        movie = self.root/"broken.mp4"
        movie.write_bytes(b"not a movie")
        self.preview.open(movie.as_uri(), "video")
        self.until(lambda: bool(self.preview.state["error"]))
        self.assertFalse(self.preview.state["loading"])
        self.preview.open(self.png.as_uri(), "image")
        self.assertEqual(self.preview.state["error"], "")
        self.assertTrue(self.preview.state["nativeImage"])


if __name__ == "__main__":
    unittest.main()
