"""Recipe recording lifecycle, camera overrides and playable video output."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from rcom.camera import CameraWorker, SimulatedCamera
from rcom.config import save_json
from rcom.video import VideoRecorder


class Recorder:
    def __init__(self, path, width, height, metadata=None):
        self.path, self.width, self.height = path, width, height
        self.captured = 0
        self.error = ""
        self.offered = []
        self.metadata = dict(metadata or {})
    def update_metadata(self, sample):
        self.metadata = dict(sample)
    def offer(self, **frame):
        self.captured += 1
        self.offered.append(frame)
    def close(self):
        if self.error:
            raise ValueError(self.error)
        self.path.write_bytes(b"video fixture")
        return dict(file=self.path.name, capturedFrames=self.captured, width=self.width, height=self.height)


def wait_for(predicate):
    deadline = time.monotonic()+3
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Recording condition timed out")


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.backend = SimulatedCamera()
        self.worker = CameraWorker(self.directory.name, simulate=True, backend=self.backend)
        self.patch = patch("rcom.camera.VideoRecorder", side_effect=Recorder)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.worker.thread.start()
        self.addCleanup(self.close)
        wait_for(lambda: self.worker.snapshot()["connected"])

    def close(self):
        self.worker.shutdown.set()
        self.worker.thread.join(3)
        self.assertFalse(self.worker.thread.is_alive())

    def command(self, action, **fields):
        return self.worker.submit(dict(action=action, **fields)).result(3)

    def start(self, **fields):
        self.command("start_recording", token="a"*32, recipe=dict(name="Test"), simulated=True, **fields)

    def test_only_recipe_overrides_change_and_previous_acquisition_is_restored(self):
        self.command("stop")
        before = dict(self.backend.values)
        with patch.object(self.backend, "features", side_effect=AssertionError("No full tree discovery")):
            self.start()
            self.assertEqual(self.backend.values, dict(before, TriggerMode="On", ExposureTime=100))
            self.assertTrue(self.worker.snapshot()["acquiring"])
            self.assertTrue(self.worker.snapshot()["recording"]["active"])
            with self.assertRaisesRegex(ValueError, "locked"):
                self.command("set", key="camera:Gain", value=5)
            self.command("finish_recording", token="a"*32, outcome="cancelled")
        self.assertEqual(self.backend.values, before)
        self.assertFalse(self.worker.snapshot()["acquiring"])
        self.assertFalse(self.worker.restore_path.exists())
        path = next(Path(self.directory.name).glob("simulation-files/videos/*.json"))
        self.assertEqual(json.loads(path.read_text())["outcome"], "cancelled")

    def test_video_uses_full_frame_while_preview_stays_small(self):
        self.command("set_preview", width=100, height=100)
        self.start(trigger_mode="Off", exposure_time=250)
        recorder = self.worker.recorder
        wait_for(lambda: bool(recorder.offered))
        frame = recorder.offered[-1]
        self.assertEqual((frame["width"], frame["height"]), (640, 400))
        self.assertEqual(len(frame["pixels"]), 640*400*3)
        self.assertEqual(self.worker.latest()[1]["width"], 100)
        self.command("finish_recording", token="a"*32)
        self.assertTrue(self.worker.snapshot()["acquiring"])
        self.assertEqual(self.backend.values["ExposureTime"], 5000)
        self.assertEqual(self.backend.values["TriggerMode"], "Off")

    def test_recording_telemetry_is_validated_and_owned_by_recipe(self):
        self.start()
        sample = dict(step=1,total=3,mode="Velocity",target=1500,velocity=500,position=-100,observedAt=time.monotonic())
        self.command("recording_metadata", token="a"*32, sample=sample)
        self.assertEqual(self.worker.recorder.metadata, sample)
        with self.assertRaisesRegex(ValueError, "another recipe"):
            self.command("recording_metadata", token="b"*32, sample=sample)
        for changes in (dict(velocity=float("nan")),dict(step=4),dict(mode="bogus"),dict(observedAt=float("inf"))):
            with self.assertRaisesRegex(ValueError, "Invalid recipe telemetry"):
                self.command("recording_metadata", token="a"*32, sample=dict(sample,**changes))
        self.assertEqual(self.worker.recorder.metadata, sample)

    def test_encoder_start_failure_restores_camera_before_rejecting_run(self):
        before = dict(self.backend.values)
        with patch("rcom.camera.VideoRecorder", side_effect=ValueError("Install FFmpeg")):
            with self.assertRaisesRegex(ValueError, "FFmpeg"):
                self.start()
        self.assertEqual(self.backend.values, before)
        self.assertTrue(self.worker.snapshot()["acquiring"])
        self.assertFalse(self.worker.restore_path.exists())
        self.assertFalse(self.worker.snapshot()["recording"]["active"])

    def test_invalid_override_or_simulation_mismatch_does_not_change_camera(self):
        before = dict(self.backend.values)
        with self.assertRaises(ValueError):
            self.start(exposure_time=-1)
        with self.assertRaisesRegex(ValueError, "simulation"):
            self.command("start_recording", token="a"*32, simulated=False)
        self.assertEqual(self.backend.values, before)
        self.assertTrue(self.worker.snapshot()["acquiring"])

    def test_recording_errors_end_video_and_restore_overrides(self):
        self.start(trigger_mode="Off")
        self.worker.recorder.error = "Disk full"
        wait_for(lambda: not self.worker.snapshot()["recording"]["active"] and self.backend.values["ExposureTime"] == 5000)
        self.assertEqual(self.backend.values["ExposureTime"], 5000)
        self.assertTrue(self.worker.snapshot()["connected"])
        self.assertIn("Disk full", self.worker.snapshot()["recording"]["error"])
        self.command("finish_recording", token="a"*32)
        self.assertIn("Disk full", self.worker.snapshot()["recording"]["error"])

    def test_previous_process_override_is_restored_after_reopening_camera(self):
        self.close()
        self.backend.values.update(ExposureTime=100, TriggerMode="On")
        journal = self.worker.restore_path
        save_json(journal, dict(serial="SIMULATED", desired=False,
            values={"camera:ExposureTime": 5000, "camera:TriggerMode": "Off"}))
        self.worker = CameraWorker(self.directory.name, simulate=True, backend=self.backend)
        self.worker.thread.start()
        wait_for(lambda: self.worker.snapshot()["connected"] and not journal.exists())
        self.assertEqual(self.backend.values["ExposureTime"], 5000)
        self.assertEqual(self.backend.values["TriggerMode"], "Off")
        self.assertFalse(self.worker.snapshot()["acquiring"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe are optional")
class VideoTests(unittest.TestCase):
    def test_encoder_writes_playable_full_resolution_video_and_finalizes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"test.mp4"
            recorder = VideoRecorder(path, 64, 40)
            recorder.offer(b"\xff\0\0"*(64*40), 64, 40)
            time.sleep(0.35)
            result = recorder.close()
            self.assertGreater(result["frames"], 1)
            self.assertEqual(result["capturedFrames"], 1)
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                       "-show_format", "-of", "json", str(path)]))
            self.assertEqual((info["streams"][0]["width"], info["streams"][0]["height"]), (64, 40))
            self.assertGreater(float(info["format"]["duration"]), 0.1)
            self.assertFalse(recorder.partial.exists())
            self.assertFalse(recorder.thread.is_alive())

    def test_live_overlay_changes_each_frame_and_saves_matching_telemetry(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"telemetry.mp4"
            recorder = VideoRecorder(path, 1280, 720)
            recorder.offer(b"\0\0\0"*(1280*720), 1280, 720)
            for step in (1, 2):
                recorder.update_metadata(dict(step=step,total=3,mode="Velocity",target=step*500,
                    velocity=step*450,position=step*100,observedAt=time.monotonic()))
                time.sleep(0.25)
            result = recorder.close()
            samples = [json.loads(line) for line in path.with_suffix(".telemetry.jsonl").read_text().splitlines()]
            self.assertEqual(len(samples), result["frames"])
            self.assertEqual([s["frame"] for s in samples], list(range(result["frames"])))
            for step in (1, 2):
                sample = next(s for s in samples if s.get("step")==step)
                self.assertIn(f"Step {step}/3,  Mode: Velocity,  Target: {step*500}", sample["text"])
                self.assertIn(f"Current Velocity: {step*450}", sample["text"])
                self.assertIn(f"Current Position: {step*100}", sample["text"])
            pixels = subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","pipe:1"])
            blue = pixels[((720-3)*1280+3)*3:((720-3)*1280+3)*3+3]
            self.assertTrue(all(abs(value-target)<20 for value,target in zip(blue,(84,88,251))), blue)
            self.assertEqual(pixels[:3], b"\0\0\0")


if __name__ == "__main__":
    unittest.main()
