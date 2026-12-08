"""Camera lifecycle/configuration checks without Qt, pylon or USB hardware."""
import concurrent.futures
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rcom.camera import BASIC_FEATURES, BaslerCamera, CameraWorker, SimulatedCamera, basic_features, preview_size, profile_name, validate_preview, validate_value


class GrabResult:
    def __init__(self):
        self.pixels = bytearray(range(24))
        self.released = False
    def IsValid(self):
        return True
    def GrabSucceeded(self):
        return True
    def GetTimeStamp(self):
        return 123
    def GetBlockID(self):
        return 7
    def Release(self):
        self.released = True
        self.pixels[:] = b"\0"*24


class EmptyGrabResult:
    """pypylon returns an empty smart-pointer wrapper on a polling timeout."""
    def __init__(self):
        self.released = False
    def IsValid(self):
        return False
    def GrabSucceeded(self):
        raise RuntimeError("No grab result data is referenced. Cannot access NULL pointer.")
    def Release(self):
        self.released = True


class SDKImage:
    instances = []
    def __init__(self):
        self.result = None
        self.pixels = b""
        self.released = False
        self.instances.append(self)
    def AttachGrabResultBuffer(self, result):
        self.result = result
    def CopyImage(self, image):
        if not isinstance(image, SDKImage):
            raise TypeError("Wrong argument type for PylonImage_CopyImage")
        self.pixels = bytes(image.result.pixels)
    def Release(self):
        self.released = True
        self.result = None


class RGBArray:
    shape = (2, 4, 3)
    def __init__(self, pixels):
        self.pixels = bytes(pixels)
    def __getitem__(self, key):
        return self
    def copy(self):
        return self
    def tobytes(self):
        return self.pixels


class BaslerGrabTests(unittest.TestCase):
    def setUp(self):
        SDKImage.instances = []
        self.result = GrabResult()
        self.backend = BaslerCamera.__new__(BaslerCamera)
        self.backend.pylon = SimpleNamespace(PylonImage=SDKImage, TimeoutHandling_Return=0)
        self.results = [self.result]
        self.backend.camera = SimpleNamespace(RetrieveResult=lambda *args: self.results.pop(0) if self.results else None,
                                              IsCameraDeviceRemoved=lambda: False)
        self.backend.raw = SDKImage()
        self.backend.pending_result = self.backend.pending_time = None
        def convert(image):
            self.assertIsInstance(image, SDKImage)
            self.assertFalse(image.result.released)
            return SimpleNamespace(GetArray=lambda: RGBArray(image.result.pixels))
        self.backend.converter = SimpleNamespace(Convert=convert)

    def test_grab_attaches_image_before_copy_and_owns_snapshot_pixels(self):
        expected = bytes(self.result.pixels)
        received, frame = self.backend.grab(True)
        self.assertTrue(received)
        self.assertEqual(frame["pixels"], expected)
        self.assertEqual(self.backend.raw.pixels, expected)
        self.assertTrue(self.result.released)
        self.assertTrue(SDKImage.instances[-1].released)
        self.assertFalse(self.backend.raw.released)

    def test_conversion_failure_releases_attached_image_and_grab_result(self):
        def fail(image):
            raise RuntimeError("conversion failed")
        self.backend.converter.Convert = fail
        with self.assertRaisesRegex(RuntimeError, "conversion failed"):
            self.backend.grab(True)
        self.assertTrue(self.result.released)
        self.assertTrue(SDKImage.instances[-1].released)

    def test_deferred_trigger_result_uses_same_image_attachment(self):
        self.assertEqual(self.backend.grab(False), (True, None))
        self.assertFalse(self.result.released)
        empty = EmptyGrabResult()
        self.results.append(empty)
        received, frame = self.backend.grab(True)
        self.assertFalse(received)
        self.assertEqual(frame["timestamp"], 123)
        self.assertTrue(self.result.released)
        self.assertTrue(empty.released)

    def test_empty_sdk_result_is_normal_while_waiting_for_trigger(self):
        empty = EmptyGrabResult()
        self.results[:] = [empty]
        self.assertEqual(self.backend.grab(True), (False, None))
        self.assertTrue(empty.released)
        self.assertIsNone(self.backend.pending_result)
        self.assertEqual(len(SDKImage.instances), 1)

    def test_empty_sdk_result_still_detects_removed_camera(self):
        empty = EmptyGrabResult()
        self.results[:] = [empty]
        self.backend.camera.IsCameraDeviceRemoved = lambda: True
        with self.assertRaisesRegex(RuntimeError, "USB camera disconnected"):
            self.backend.grab(True)
        self.assertTrue(empty.released)

    def test_failed_valid_result_is_still_reported_and_released(self):
        self.result.GrabSucceeded = lambda: False
        self.result.GetErrorDescription = lambda: "USB transfer failed"
        with self.assertRaisesRegex(RuntimeError, "USB transfer failed"):
            self.backend.grab(True)
        self.assertTrue(self.result.released)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is an optional camera dependency")
    def test_preview_uses_custom_dimensions_without_integer_decimation(self):
        import numpy as np
        image = np.arange(20*20*3, dtype=np.uint8).reshape(20, 20, 3)
        self.backend.converter.Convert = lambda attached: SimpleNamespace(GetArray=lambda: image)
        self.backend.preview_width = self.backend.preview_height = 13
        received, frame = self.backend.grab(True)
        self.assertTrue(received)
        self.assertEqual((frame["width"], frame["height"]), (13, 13))
        self.assertEqual((frame["sensorWidth"], frame["sensorHeight"]), (20, 20))
        pixels = np.frombuffer(frame["pixels"], dtype=np.uint8).reshape(13, 13, 3)
        np.testing.assert_array_equal(pixels[-1, -1], image[18, 18])
        self.assertTrue(self.result.released)


class BaslerFeatureTests(unittest.TestCase):
    def setUp(self):
        self.backend = BaslerCamera.__new__(BaslerCamera)
        self.backend.genicam = SimpleNamespace(intfIInteger=1, intfIFloat=2, intfIBoolean=3,
            intfIEnumeration=4, intfIString=5, intfICommand=6,
            IsImplemented=lambda n: True, IsReadable=lambda n: True,
            IsWritable=lambda n: True, IsAvailable=lambda n: True)
        info = SimpleNamespace(GetPrincipalInterfaceType=lambda: 2, GetDisplayName=lambda: "Exposure time",
                               GetToolTip=lambda: "Exposure duration")
        self.node = SimpleNamespace(GetNode=lambda: info, GetValue=lambda: 5000.0,
                                    GetMin=lambda: 10.0, GetMax=lambda: 1000000.0,
                                    GetInc=lambda: 0, GetUnit=lambda: "µs")
        self.reads = []
        def lookup(name):
            self.reads.append(name)
            return self.node if name == "ExposureTime" else None
        def other_map():
            self.fail("A named camera parameter must not inspect other maps")
        self.backend.camera = SimpleNamespace(GetNodeMap=lambda: SimpleNamespace(GetNode=lookup),
            GetTLNodeMap=other_map, GetStreamGrabberNodeMap=other_map, GetInstantCameraNodeMap=other_map)

    def test_direct_node_read_never_visits_root_or_other_maps(self):
        feature = self.backend.feature("camera:ExposureTime")
        self.assertEqual(self.reads, ["ExposureTime"])
        self.assertEqual(feature["value"], 5000.0)
        self.assertEqual(feature["maximum"], 1000000.0)
        self.assertEqual(feature["unit"], "µs")
        self.assertIsNone(self.backend.feature("camera:Missing"))

    def test_invalid_numeric_metadata_is_unavailable_and_json_safe(self):
        self.node.GetMax = lambda: float("inf")
        feature = self.backend.feature("camera:ExposureTime")
        self.assertFalse(feature["available"])
        self.assertIsNone(feature["value"])
        json.dumps(feature, allow_nan=False)


def wait_for(predicate, timeout=3):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Camera condition timed out")


class ValidationTests(unittest.TestCase):
    def test_basic_controls_use_named_nodes_with_aliases_and_unsupported_rows(self):
        backend = SimulatedCamera()
        lookup = backend.feature
        def feature(key):
            if key == "camera:ExposureTime":
                return None
            if key == "camera:ExposureTimeAbs":
                return dict(lookup("camera:ExposureTime"), key=key, name="ExposureTimeAbs")
            if key == "camera:ReverseY":
                return None
            return lookup(key)
        with patch.object(backend, "features", side_effect=AssertionError("Full tree must not be read")), \
                patch.object(backend, "feature", side_effect=feature) as read:
            features = basic_features(backend)
        self.assertEqual([f["label"] for f in features], [label for label, _ in BASIC_FEATURES])
        self.assertEqual(features[0]["key"], "camera:ExposureTimeAbs")
        self.assertEqual(features[7]["kind"], "unavailable")
        self.assertFalse(features[7]["available"])
        self.assertEqual(read.call_count, 12)

    def test_preview_bounds_preserve_aspect_ratio_without_upscaling(self):
        for source, bounds, expected in (
                ((2048, 2048), (1280, 1280), (1280, 1280)),
                ((2048, 2048), (640, 400), (400, 400)),
                ((1920, 1080), (1000, 1000), (1000, 562)),
                ((1080, 1920), (1000, 1000), (562, 1000)),
                ((640, 400), (4096, 4096), (640, 400)),
                ((2048, 2048), (1, 1), (1, 1))):
            with self.subTest(source=source, bounds=bounds):
                self.assertEqual(preview_size(*source, *bounds), expected)
        self.assertEqual(validate_preview(1234, 987), dict(width=1234, height=987))
        for value in (0, -1, 4097, True, 12.5, "640", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_preview(value, 400)
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_preview(640, value)

    def test_numeric_range_increment_and_types(self):
        feature = dict(kind="integer", minimum=16, maximum=640, increment=2)
        self.assertEqual(validate_value(feature, 32), 32)
        for value in (True, "32", 33, 641, 0, float("nan"), float("inf"), 32.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_value(feature, value)

    def test_enum_boolean_and_string_constraints(self):
        self.assertEqual(validate_value(dict(kind="enum", choices=["Off", "On"]), "On"), "On")
        self.assertEqual(validate_value(dict(kind="string", maxLength=3), ""), "")
        self.assertIs(validate_value(dict(kind="boolean"), False), False)
        for feature, value in ((dict(kind="enum", choices=["On"]), "Bad"),
                               (dict(kind="string", maxLength=3), "long"),
                               (dict(kind="boolean"), 1)):
            with self.assertRaises(ValueError):
                validate_value(feature, value)

    def test_large_integers_remain_exact_and_enforce_steps(self):
        feature = dict(kind="integer", minimum="0", maximum=str(2**64-1), increment="2", largeInteger=True)
        self.assertEqual(validate_value(feature, str(2**63+2)), 2**63+2)
        with self.assertRaises(ValueError):
            validate_value(feature, str(2**63+1))

    def test_profile_names_cannot_escape_storage(self):
        self.assertEqual(profile_name("Lab 1 - Strobe"), "Lab 1 - Strobe")
        for name in ("", "../camera", "a/b", ".hidden", "a\nb", "a"*49, None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                profile_name(name)


class LockingCamera(SimulatedCamera):
    running = False
    def start(self):
        self.running = True
    def stop(self):
        self.running = False
    def feature(self, key):
        feature = super().feature(key)
        if feature and feature["name"] == "Width":
            feature["writable"] = not self.running
        return feature


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.backend = LockingCamera()
        self.worker = CameraWorker(self.directory, simulate=True, backend=self.backend)
        self.worker.thread.start()
        self.addCleanup(self.stop)
        wait_for(lambda: self.worker.snapshot()["connected"])
        self.command("request_parameters")

    def stop(self):
        self.worker.shutdown.set()
        self.worker.thread.join(3)
        self.assertFalse(self.worker.thread.is_alive())

    def command(self, action, **values):
        return self.worker.submit(dict(action=action, **values)).result(3)

    def feature(self, name):
        return next(f for f in self.worker.snapshot()["features"] if f["name"] == name)

    def test_connects_reads_images_and_owns_frame_memory(self):
        wait_for(lambda: self.worker.latest()[1] is not None)
        state = self.worker.snapshot()
        self.assertTrue(state["simulated"])
        self.assertEqual(state["serial"], "SIMULATED")
        sequence, frame = self.worker.latest()
        self.assertEqual(len(frame["pixels"]), frame["width"]*frame["height"]*3)
        state["features"].clear()
        self.assertTrue(self.worker.snapshot()["features"])

    def test_basic_reads_and_writes_never_discover_full_tree(self):
        with patch.object(self.backend, "features", side_effect=AssertionError("Unexpected full tree read")):
            self.command("feature_mode", mode="none")
            self.command("stop")
            self.command("start")
            self.command("feature_mode", mode="basic")
            self.assertEqual(len(self.worker.snapshot()["features"]), 11)
            self.command("set", key="camera:ExposureTime", value=1234)
            self.command("set", key="camera:Width", value=320, restart=True)
            self.command("refresh")
            self.assertEqual(self.feature("ExposureTime")["value"], 1234)
            self.assertEqual(self.feature("Width")["value"], 320)
            self.assertTrue(self.worker.snapshot()["acquiring"])
            self.command("save_profile", name="Basic settings")
            self.command("feature_mode", mode="advanced")
            self.assertFalse(self.worker.snapshot()["parametersRequested"])
            self.assertEqual(self.worker.snapshot()["features"], [])
            self.command("refresh")
            self.assertEqual(self.worker.snapshot()["features"], [])

    def test_advanced_discovery_requires_request_and_resets_on_reconnect(self):
        self.command("feature_mode", mode="basic")
        self.command("set", key="camera:Gain", value=2)
        with patch.object(self.backend, "features", wraps=self.backend.features) as discover:
            self.command("feature_mode", mode="advanced")
            self.assertFalse(self.worker.snapshot()["features"])
            discover.assert_not_called()
            self.command("request_parameters")
            discover.assert_called_once()
            self.assertTrue(self.worker.snapshot()["parametersRequested"])
            self.assertTrue(any(f["name"] == "DeviceUserID" for f in self.worker.snapshot()["features"]))
            self.command("stop")
            discover.reset_mock()
            self.command("reconnect")
            wait_for(lambda: self.worker.snapshot()["connected"], timeout=4)
            self.command("feature_mode", mode="advanced")
            discover.assert_not_called()
            self.assertFalse(self.worker.snapshot()["parametersRequested"])
            self.assertFalse(self.worker.snapshot()["features"])

    def test_read_only_setting_requires_explicit_acquisition_restart(self):
        self.assertFalse(self.feature("Width")["writable"])
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.command("set", key="camera:Width", value=320)
        self.command("set", key="camera:Width", value=320, restart=True)
        self.assertEqual(self.feature("Width")["value"], 320)
        self.assertTrue(self.worker.snapshot()["acquiring"])
        self.assertFalse(self.feature("Width")["writable"])

    def test_validation_failure_still_restores_acquisition_after_restart(self):
        with self.assertRaisesRegex(ValueError, "steps"):
            self.command("set", key="camera:Width", value=321, restart=True)
        self.assertTrue(self.worker.snapshot()["acquiring"])
        self.assertEqual(self.feature("Width")["value"], 640)

    def test_commands_cannot_be_invoked_as_value_writes(self):
        self.command("set", key="camera:TriggerMode", value="On")
        with self.assertRaisesRegex(ValueError, "Execute"):
            self.command("set", key="camera:TriggerSoftware", value=True)
        with self.assertRaisesRegex(ValueError, "not a command"):
            self.command("execute", key="camera:Gain")

    def test_external_trigger_wait_is_not_a_disconnect(self):
        self.worker.preview_requested = True
        self.command("set", key="camera:TriggerSource", value="Line1")
        self.command("set", key="camera:TriggerMode", value="On")
        self.command("refresh")
        self.assertTrue(self.worker.snapshot()["connected"])
        self.assertTrue(self.worker.snapshot()["acquiring"])
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.command("execute", key="camera:TriggerSoftware")
        self.command("set", key="camera:TriggerSource", value="Software")
        before = self.worker.latest()[0]
        self.command("execute", key="camera:TriggerSoftware")
        wait_for(lambda: self.worker.latest()[0] > before)

    def test_sdk_trigger_wait_keeps_connection_and_trigger_mode(self):
        sdk = BaslerCamera.__new__(BaslerCamera)
        sdk.pylon = SimpleNamespace(TimeoutHandling_Return=0)
        sdk.pending_result = sdk.pending_time = None
        def timeout(*args):
            time.sleep(0.02)
            return EmptyGrabResult()
        sdk.camera = SimpleNamespace(RetrieveResult=timeout, IsCameraDeviceRemoved=lambda: False)
        with patch.object(self.backend, "grab", side_effect=sdk.grab), \
                patch.object(self.backend, "close", wraps=self.backend.close) as close:
            self.command("set", key="camera:TriggerMode", value="On", restart=True)
            wait_for(lambda: self.worker.snapshot()["status"] == "Waiting for image / trigger")
            self.command("refresh")
            state = self.worker.snapshot()
            self.assertTrue(state["connected"])
            self.assertTrue(state["acquiring"])
            self.assertEqual(state["error"], "")
            self.assertEqual(self.feature("TriggerMode")["value"], "On")
            close.assert_not_called()
        self.worker.preview_requested = True
        before = self.worker.latest()[0]
        self.command("execute", key="camera:TriggerSoftware")
        wait_for(lambda: self.worker.latest()[0] > before)

    def test_profiles_export_import_load_and_camera_identity(self):
        self.command("set", key="camera:ExposureTime", value=1234)
        self.command("save_profile", name="Lab")
        self.command("startup_profile", name="Lab")
        self.command("export_profile", name="Lab")
        export = self.directory / "diagnostics/camera-profiles/Lab.json"
        self.assertTrue(export.exists())
        self.command("set", key="camera:ExposureTime", value=5678)
        self.command("import_profile", name="Lab")
        self.command("load_profile", name="Lab")
        self.assertEqual(self.feature("ExposureTime")["value"], 1234)
        self.assertTrue(self.worker.snapshot()["acquiring"])
        self.assertEqual(self.worker.snapshot()["profiles"], [dict(name="Lab", startup=True)])
        wrong = json.loads(export.read_text())
        wrong["serial"] = "OTHER"
        export.write_text(json.dumps(wrong))
        with self.assertRaisesRegex(ValueError, "different camera"):
            self.command("import_profile", name="Lab")

    def test_partial_profile_failure_leaves_acquisition_stopped_with_readback(self):
        self.command("save_profile", name="Bad")
        path = self.worker.profile_dir / "Bad.pfs"
        values = json.loads(path.read_text())
        values.update(ExposureTime=123, Width=3000)
        path.write_text(json.dumps(values))
        with self.assertRaises(ValueError):
            self.command("load_profile", name="Bad")
        self.assertFalse(self.worker.snapshot()["acquiring"])
        self.assertEqual(self.feature("ExposureTime")["value"], 123)

    def test_snapshot_and_metadata_are_isolated_from_real_images(self):
        wait_for(lambda: self.worker.latest()[1] is not None)
        self.command("snapshot")
        images = list((self.directory / "simulation-images").glob("*.png"))
        self.assertEqual(len(images), 1)
        self.assertTrue(images[0].read_bytes().startswith(b"\x89PNG"))
        metadata = json.loads(images[0].with_suffix(".json").read_text())
        self.assertTrue(metadata["simulated"])
        self.assertIn("timestamp", metadata)
        self.assertFalse((self.directory / "images").exists())

    def test_invalid_startup_profile_keeps_camera_connected_for_repair(self):
        self.command("save_profile", name="Broken startup")
        self.command("startup_profile", name="Broken startup")
        (self.worker.profile_dir / "Broken startup.pfs").write_text('{"Width": 999999}')
        self.stop()
        self.worker = CameraWorker(self.directory, simulate=True, backend=LockingCamera())
        self.worker.thread.start()
        wait_for(lambda: bool(self.worker.snapshot()["error"]))
        self.assertTrue(self.worker.snapshot()["connected"])
        self.assertFalse(self.worker.snapshot()["acquiring"])
        self.command("clear_startup")
        self.command("start")
        self.assertTrue(self.worker.snapshot()["acquiring"])

    def test_reconnect_clears_old_frame_and_preserves_selection(self):
        self.command("stop")
        self.command("reconnect")
        self.assertIsNone(self.worker.latest()[1])
        self.assertIsNone(self.worker.snapshot()["frameAge"])
        self.assertEqual(self.worker.snapshot()["serial"], "SIMULATED")
        with self.assertRaisesRegex(ValueError, "available"):
            self.command("select", serial="OTHER")

    def test_cancelled_queued_command_is_not_executed(self):
        future = concurrent.futures.Future()
        future.cancel()
        self.worker.commands.put((dict(action="set", key="camera:Gain", value=123), future))
        self.command("refresh")
        self.assertEqual(self.feature("Gain")["value"], 0)
        self.assertTrue(self.worker.thread.is_alive())

    def test_settings_failure_does_not_disconnect_or_stop_capture(self):
        self.worker.preview_requested = True
        with patch.object(self.backend, "features", side_effect=RuntimeError("metadata read failed")):
            with self.assertRaisesRegex(ValueError, "metadata read failed"):
                self.command("refresh")
            self.assertTrue(self.worker.snapshot()["connected"])
            self.assertTrue(self.worker.snapshot()["acquiring"])
            before = self.worker.latest()[0]
            wait_for(lambda: self.worker.latest()[0] > before)

    def test_background_capture_does_not_poll_settings_or_convert_hidden_preview(self):
        wait_for(lambda: self.worker.latest()[1] is not None)
        before = self.worker.latest()[0]
        with patch.object(self.backend, "features", wraps=self.backend.features) as features:
            # Cover the former two-second full-tree polling interval.
            self.worker.shutdown.wait(2.2)
            self.assertEqual(features.call_count, 0)
        self.assertEqual(self.worker.latest()[0], before)
        self.worker.preview_requested = True
        wait_for(lambda: self.worker.latest()[0] > before)

    def test_preview_changes_live_and_keeps_sensor_and_snapshot_resolution(self):
        self.worker.preview_requested = True
        with patch.object(self.backend, "stop", wraps=self.backend.stop) as stop:
            self.command("set_preview", width=333, height=333)
            wait_for(lambda: self.worker.latest()[1]["width"] == 333)
            stop.assert_not_called()
        frame = self.worker.latest()[1]
        self.assertEqual((frame["width"], frame["height"]), (333, 208))
        self.assertEqual((frame["sensorWidth"], frame["sensorHeight"]), (640, 400))
        self.assertEqual(len(frame["pixels"]), 333*208*3)
        self.command("snapshot")
        image = next((self.directory / "simulation-images").glob("*.png"))
        import struct
        self.assertEqual(struct.unpack("!II", image.read_bytes()[16:24]), (640, 400))
        self.assertTrue(self.worker.snapshot()["acquiring"])

    def test_preview_settings_survive_service_restart(self):
        self.command("set_preview", width=1234, height=987)
        self.stop()
        self.worker = CameraWorker(self.directory, simulate=True, backend=LockingCamera())
        self.worker.thread.start()
        wait_for(lambda: self.worker.snapshot()["connected"])
        self.assertEqual(self.worker.snapshot()["previewWidth"], 1234)
        self.assertEqual(self.worker.snapshot()["previewHeight"], 987)
        self.assertEqual((self.worker.backend.preview_width, self.worker.backend.preview_height), (1234, 987))

    def test_invalid_preview_does_not_replace_saved_settings(self):
        self.command("set_preview", width=1024, height=1024)
        with self.assertRaisesRegex(ValueError, "whole numbers"):
            self.command("set_preview", width=0, height=99999)
        self.assertEqual(self.worker.snapshot()["previewWidth"], 1024)
        self.assertEqual(json.loads(self.worker.settings_path.read_text())["preview"], dict(width=1024, height=1024))

    def test_preview_can_be_saved_without_connected_camera(self):
        self.command("stop")
        self.command("reconnect")
        self.assertFalse(self.worker.snapshot()["connected"])
        self.command("set_preview", width=1920, height=1080)
        self.assertEqual(self.worker.snapshot()["previewWidth"], 1920)

    def test_heartbeat_snapshot_excludes_large_settings_tree(self):
        self.worker.update(features=[dict(name=str(i), description="x"*1000) for i in range(1000)])
        snapshot = self.worker.snapshot(include_features=False)
        self.assertNotIn("features", snapshot)
        self.assertLess(len(json.dumps(snapshot)), 8192)


class MissingSDKTests(unittest.TestCase):
    def test_missing_sdk_publishes_status_without_killing_service(self):
        with tempfile.TemporaryDirectory() as directory, patch("rcom.camera.BaslerCamera", side_effect=ImportError("pypylon")):
            worker = CameraWorker(directory)
            worker.thread.start()
            try:
                wait_for(lambda: "unavailable" in worker.snapshot()["status"])
                self.assertFalse(worker.snapshot()["connected"])
                self.assertTrue(worker.thread.is_alive())
                worker.submit(dict(action="feature_mode", mode="none")).result(2)
                worker.submit(dict(action="feature_mode", mode="basic")).result(2)
                self.assertEqual(worker.snapshot()["features"], [])
                worker.submit(dict(action="set_preview", width=1280, height=1280)).result(2)
                self.assertEqual(worker.snapshot()["previewWidth"], 1280)
                with self.assertRaisesRegex(ValueError, "not installed"):
                    worker.submit(dict(action="start")).result(2)
            finally:
                worker.shutdown.set()
                worker.thread.join(2)


if __name__ == "__main__":
    unittest.main()
