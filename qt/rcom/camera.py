"""Single-owner camera worker. No Qt dependency and no access to motion control."""
from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import logging
import math
import os
import queue
import re
import struct
import threading
import time
import zlib
from pathlib import Path
from uuid import uuid4

from .config import save_json
from .video import VideoRecorder


def recording_sample(sample):
    fields = {"step", "total", "mode", "target", "velocity", "position", "observedAt"}
    if (not isinstance(sample, dict) or set(sample) != fields
            or type(sample["step"]) is not int or type(sample["total"]) is not int
            or not 0 <= sample["step"] <= sample["total"] <= 100
            or sample["mode"] not in ("Preparing", "Velocity", "Position", "Wait", "Stop")
            or type(sample["observedAt"]) not in (int, float)
            or not math.isfinite(sample["observedAt"]) or not 0 <= sample["observedAt"] <= time.monotonic()+1
            or any(value is not None and (type(value) not in (int, float) or not math.isfinite(value)
                       or not -2**31 <= value < 2**31) for value in (sample["target"], sample["velocity"], sample["position"]))):
        raise ValueError("Invalid recipe telemetry")
    return dict(sample)


PREVIEW_WIDTH, PREVIEW_HEIGHT = 640, 400
MAX_PREVIEW_DIMENSION = 4096
PREVIEW_INTERVAL = 0.1
MAX_FRAME = MAX_PREVIEW_DIMENSION ** 2 * 3
MAX_MESSAGE = 2 * 1024 * 1024
MANAGED = {"AcquisitionStart", "AcquisitionStop", "AcquisitionAbort", "DeviceReset"}
# Fixed Basic controls, with legacy Basler names as fallbacks. Only these nodes
# are inspected; discovering the complete GenICam tree is an explicit action.
BASIC_FEATURES = (
    ("Exposure time", ("ExposureTime", "ExposureTimeAbs")),
    ("Trigger Mode", ("TriggerMode",)),
    ("Width", ("Width",)), ("Height", ("Height",)),
    ("Offset X", ("OffsetX",)), ("Offset Y", ("OffsetY",)),
    ("Reverse X", ("ReverseX",)), ("Reverse Y", ("ReverseY",)),
    ("Gain", ("Gain", "GainRaw")),
    ("Light source", ("LightSourcePreset", "LightSourceSelector")),
    ("Balance white", ("BalanceWhiteAuto",)),
)
LOG = logging.getLogger(__name__)


def basic_features(backend):
    result = []
    for label, names in BASIC_FEATURES:
        feature = next((f for name in names if (f := backend.feature("camera:"+name)) is not None), None)
        if feature is None:
            feature = dict(key="camera:"+names[0], name=names[0], kind="unavailable", value=None,
                           available=False, readable=False, writable=False,
                           description="Not supported by this camera.")
        result.append(dict(feature, label=label, category="Basic"))
    return result


def validate_preview(width, height):
    if any(type(value) is not int or not 1 <= value <= MAX_PREVIEW_DIMENSION for value in (width, height)):
        raise ValueError(f"Preview width and height must be whole numbers from 1 to {MAX_PREVIEW_DIMENSION}")
    return dict(width=width, height=height)


def preview_size(width, height, max_width, max_height):
    scale = min(1, max_width / width, max_height / height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def camera_socket():
    return os.environ.get("RCOM_CAMERA_SOCKET", f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/rcom-camera-{os.getuid()}.sock")


def profile_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", value):
        raise ValueError("Use 1–48 letters, digits, spaces, underscores or hyphens")
    return value


def validate_value(feature, value):
    kind = feature["kind"]
    if kind in ("integer", "float"):
        if kind == "integer" and feature.get("largeInteger") and isinstance(value, str) and re.fullmatch(r"-?\d{1,20}", value):
            value = int(value)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError("Enter a finite number")
        if kind == "integer" and int(value) != value:
            raise ValueError("Enter a whole number")
        minimum, maximum = (int(feature["minimum"]), int(feature["maximum"])) if kind == "integer" else (feature["minimum"], feature["maximum"])
        if not minimum <= value <= maximum:
            raise ValueError("Value is outside the camera's current range")
        step = feature.get("increment", 0)
        if kind == "integer":
            step = int(step)
        valid_step = not step or ((value-minimum) % step == 0 if kind == "integer" else math.isclose((value-minimum)/step, round((value-minimum)/step), abs_tol=1e-6))
        if not valid_step:
            raise ValueError(f"Value must advance from {feature['minimum']} in steps of {step}")
        return int(value) if kind == "integer" else float(value)
    if kind == "boolean" and type(value) is bool:
        return value
    if kind == "enum" and value in feature["choices"]:
        return value
    if kind == "string" and isinstance(value, str) and len(value) <= min(feature.get("maxLength", 1024), 1024):
        return value
    raise ValueError("Invalid value for this camera feature")


def png_bytes(width, height, pixels):
    def chunk(kind, data):
        return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind+data) & 0xffffffff)
    rows = b"".join(b"\0"+pixels[y*width*3:(y+1)*width*3] for y in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 2)) + chunk(b"IEND", b"")


class BaslerCamera:
    preview_width, preview_height = PREVIEW_WIDTH, PREVIEW_HEIGHT
    record_full_resolution = False

    def __init__(self):
        from pypylon import genicam, pylon
        self.pylon, self.genicam = pylon, genicam
        self.factory = pylon.TlFactory.GetInstance()
        self.camera = None
        self.raw = None
        self.pending_result = None
        self.pending_time = None

    def devices(self):
        return [dict(serial=d.GetSerialNumber(), model=d.GetModelName())
                for d in self.factory.EnumerateDevices() if d.GetDeviceClass() == "BaslerUsb"]

    def open(self, serial):
        for device in self.factory.EnumerateDevices():
            if device.GetSerialNumber() == serial and device.GetDeviceClass() == "BaslerUsb":
                self.camera = self.pylon.InstantCamera(self.factory.CreateDevice(device))
                self.camera.Open()
                self.converter = self.pylon.ImageFormatConverter()
                self.converter.OutputPixelFormat = self.pylon.PixelType_RGB8packed
                self.converter.OutputBitAlignment = self.pylon.OutputBitAlignment_MsbAligned
                self.raw = self.pylon.PylonImage()
                return
        raise RuntimeError("Selected USB camera is unavailable")

    def close(self):
        if self.pending_result is not None:
            self.pending_result.Release()
            self.pending_result = None
        if self.raw is not None:
            self.raw.Release()
            self.raw = None
        if self.camera is not None:
            try:
                self.camera.Close()
            finally:
                self.camera = None

    def start(self):
        if not self.camera.IsGrabbing():
            self.camera.StartGrabbing(self.pylon.GrabStrategy_LatestImageOnly)

    def stop(self):
        if self.pending_result is not None:
            self.pending_result.Release()
            self.pending_result = None
        if self.camera.IsGrabbing():
            self.camera.StopGrabbing()

    def maps(self):
        return {"camera": self.camera.GetNodeMap(), "transport": self.camera.GetTLNodeMap(),
                "stream": self.camera.GetStreamGrabberNodeMap(), "acquisition": self.camera.GetInstantCameraNodeMap()}

    def reset(self):
        node = self.camera.GetNodeMap().GetNode("DeviceReset")
        if not self.genicam.IsWritable(node):
            raise ValueError("Hardware reset is unavailable on this camera")
        node.Execute()

    def feature(self, key, category="", node=None):
        """Read one named node without traversing any categories or other maps."""
        scope, name = key.split(":", 1)
        if node is None:
            getters = {"camera": self.camera.GetNodeMap, "transport": self.camera.GetTLNodeMap,
                       "stream": self.camera.GetStreamGrabberNodeMap,
                       "acquisition": self.camera.GetInstantCameraNodeMap}
            if scope not in getters:
                return None
            node = getters[scope]().GetNode(name)
        g = self.genicam
        kinds = {g.intfIInteger: "integer", g.intfIFloat: "float", g.intfIBoolean: "boolean",
                 g.intfIEnumeration: "enum", g.intfIString: "string", g.intfICommand: "command"}
        if node is None or not g.IsImplemented(node):
            return None
        info = node.GetNode()
        kind = kinds.get(info.GetPrincipalInterfaceType())
        if kind is None:
            return None
        readable, writable = g.IsReadable(node), g.IsWritable(node)
        item = dict(key=key, name=name, label=info.GetDisplayName() or name,
                    category=category, kind=kind, readable=readable, writable=writable,
                    available=g.IsAvailable(node), description=info.GetToolTip() or "", value=None)
        try:
            if kind != "command" and readable:
                item["value"] = node.ToString() if kind == "enum" else node.GetValue()
            if kind in ("integer", "float") and g.IsAvailable(node):
                item.update(minimum=node.GetMin(), maximum=node.GetMax(), unit=node.GetUnit() or "")
                try:
                    item["increment"] = node.GetInc()
                except Exception:
                    item["increment"] = 0
            if kind == "enum":
                item["choices"] = [entry.GetSymbolic() for entry in node.GetEntries() if g.IsAvailable(entry)]
            if kind == "string":
                item["maxLength"] = node.GetMaxLength()
            if name in MANAGED:
                item.update(writable=False, description="Use the camera connection and acquisition controls.")
            if kind == "integer" and any(abs(item.get(key) or 0) > 9007199254740991 for key in ("minimum", "maximum", "value")):
                # Preserve 64-bit values exactly across JSON, QVariant and QML.
                item["largeInteger"] = True
                for field in ("value", "minimum", "maximum", "increment"):
                    if item.get(field) is not None:
                        item[field] = str(item[field])
            json.dumps(item, allow_nan=False)
        except Exception:
            # Keep fixed controls visible even when an auto function locks a node.
            item = {field: item[field] for field in ("key", "name", "label", "category", "kind", "description")}
            item.update(value=None, readable=False, writable=False, available=False)
        return item

    def features(self):
        features = []
        for scope, nodemap in self.maps().items():
            seen = set()
            def visit(node, category, depth=0):
                info = node.GetNode()
                name = info.GetName()
                if name in seen or depth > 20:
                    return
                seen.add(name)
                if info.GetPrincipalInterfaceType() == self.genicam.intfICategory:
                    for child in node.GetFeatures():
                        visit(child, category if name == "Root" else category + "/" + info.GetDisplayName(), depth+1)
                    return
                item = self.feature(scope+":"+name, category, node)
                if item is not None:
                    features.append(item)
            root = nodemap.GetNode("Root")
            if root is not None:
                visit(root, scope.title())
        return features

    def set_feature(self, key, value=None, execute=False):
        scope, name = key.split(":", 1)
        if name in MANAGED:
            raise ValueError("Use the camera acquisition controls")
        node = self.maps()[scope].GetNode(name)
        if node is None or not self.genicam.IsWritable(node):
            raise ValueError("This feature is currently read-only or unavailable")
        if execute:
            node.Execute()
        elif node.GetNode().GetPrincipalInterfaceType() == self.genicam.intfIEnumeration:
            node.FromString(value)
        else:
            node.SetValue(value)

    def grab(self, publish):
        result = self.camera.RetrieveResult(50, self.pylon.TimeoutHandling_Return)
        # A polling timeout returns a GrabResult wrapper with no referenced data,
        # not necessarily None. Accessing GrabSucceeded on it throws and would
        # make the worker reconnect (resetting trigger configuration).
        received = result is not None and result.IsValid()
        if received:
            if not result.GrabSucceeded():
                error = result.GetErrorDescription()
                result.Release()
                raise RuntimeError(error)
            if self.pending_result is not None:
                self.pending_result.Release()
            self.pending_result = result
            self.pending_time = (time.monotonic(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        else:
            if result is not None:
                result.Release()
            if self.camera.IsCameraDeviceRemoved():
                raise RuntimeError("USB camera disconnected")
        if not publish or self.pending_result is None:
            return received, None
        # Keep one SDK result until the display deadline. A single trigger arriving
        # between display ticks must still be published even if no later frame comes.
        result, self.pending_result = self.pending_result, None
        attached = None
        try:
            # The Python GrabResult wrapper is not an IImage argument for
            # CopyImage. Attach it through the explicit SDK overload, then copy
            # the PylonImage so retained snapshots do not hold a grab-pool buffer.
            attached = self.pylon.PylonImage()
            attached.AttachGrabResultBuffer(result)
            self.raw.CopyImage(attached)
            converted = self.converter.Convert(attached)
            image = converted.GetArray()
            height, width = image.shape[:2]
            target_width, target_height = preview_size(width, height, self.preview_width, self.preview_height)
            if (target_width, target_height) == (width, height):
                preview = image
            else:
                import numpy as np
                # Sample the requested size exactly instead of rounding down
                # to an integer decimation step (e.g. 2048 -> 1024 for 1280).
                rows = np.arange(target_height) * height // target_height
                columns = np.arange(target_width) * width // target_width
                preview = image[rows[:, None], columns]
            recording = dict(pixels=image.tobytes(), width=width, height=height) if self.record_full_resolution else None
            return received, dict(width=preview.shape[1], height=preview.shape[0], pixels=preview.tobytes(), _recording=recording,
                                  sensorWidth=width, sensorHeight=height, timestamp=int(result.GetTimeStamp()),
                                  blockId=int(result.GetBlockID()), _received_at=self.pending_time[0], capturedAt=self.pending_time[1])
        finally:
            try:
                if attached is not None:
                    attached.Release()
            finally:
                result.Release()

    def save(self, path):
        self.pylon.FeaturePersistence.Save(str(path), self.camera.GetNodeMap())

    def load(self, path):
        self.pylon.FeaturePersistence.Load(str(path), self.camera.GetNodeMap(), True)

    def snapshot(self, path):
        if self.raw is None or not self.raw.IsValid():
            raise ValueError("No acquired image is available")
        path = path.with_suffix(".tiff")
        self.raw.Save(self.pylon.ImageFileFormat_Tiff, str(path))
        return path


class SimulatedCamera:
    """Explicit camera simulation for development without the vendor runtime."""
    preview_width, preview_height = PREVIEW_WIDTH, PREVIEW_HEIGHT
    record_full_resolution = False

    def __init__(self):
        self.opened = False
        self.triggered = False
        self.last = None
        self.next_frame = 0
        self.pending_frame = None
        self.values = {"ExposureTime": 5000.0, "ExposureAuto": "Off", "Gain": 0.0, "GainAuto": "Off",
                       "Width": 640, "Height": 400, "TriggerSelector": "FrameStart", "TriggerMode": "Off",
                       "OffsetX": 0, "OffsetY": 0, "ReverseX": False, "ReverseY": False,
                       "LightSourcePreset": "Daylight5000K", "BalanceWhiteAuto": "Off",
                       "TriggerSource": "Software", "AcquisitionFrameRate": 20.0, "DeviceUserID": "RCOM simulator"}
    def devices(self):
        return [dict(serial="SIMULATED", model="Simulated camera")]
    def open(self, serial):
        if serial != "SIMULATED":
            raise ValueError("Simulated camera not found")
        self.opened = True
    def close(self):
        self.opened = False
        self.last = None
        self.pending_frame = None
    def start(self):
        pass
    def stop(self):
        pass
    def feature(self, key):
        name = key.split(":", 1)[1]
        if key == "camera:TriggerSoftware":
            return dict(key=key, name=name, label="Software trigger", kind="command", category="Camera/Trigger",
                        readable=False, writable=self.values["TriggerMode"] == "On" and self.values["TriggerSource"] == "Software",
                        available=True, value=None)
        if not key.startswith("camera:") or name not in self.values:
            return None
        value = self.values[name]
        choices = {"ExposureAuto": ["Off", "Once", "Continuous"], "GainAuto": ["Off", "Once", "Continuous"],
                   "BalanceWhiteAuto": ["Off", "Once", "Continuous"], "LightSourcePreset": ["Daylight5000K", "Tungsten2800K"],
                   "TriggerMode": ["Off", "On"], "TriggerSelector": ["FrameStart"], "TriggerSource": ["Software", "Line1"]}
        kind = "enum" if name in choices else "boolean" if type(value) is bool else "integer" if type(value) is int else "string" if isinstance(value, str) else "float"
        return dict(key=key, name=name, label=name, kind=kind, value=value,
                    category="Camera/"+("Trigger" if name.startswith("Trigger") else "Image"),
                    readable=True, available=True, writable=True, choices=choices.get(name, []),
                    minimum=16 if name in ("Width", "Height") else 0.1 if name == "AcquisitionFrameRate" else 0,
                    maximum=640 if name == "Width" else 400 if name == "Height" else 1000000,
                    increment=2 if kind == "integer" else 0, unit="µs" if name == "ExposureTime" else "",
                    description="Simulated camera feature", maxLength=64)
    def features(self):
        return [self.feature("camera:"+name) for name in [*self.values, "TriggerSoftware"]]
    def set_feature(self, key, value=None, execute=False):
        name = key.split(":", 1)[1]
        if execute:
            self.triggered = True
        else:
            self.values[name] = value
    def grab(self, publish):
        time.sleep(0.02)
        now = time.monotonic()
        received = ((self.values["TriggerMode"] == "On" and self.triggered) or
                    (self.values["TriggerMode"] == "Off" and now >= self.next_frame))
        if received:
            self.triggered = False
            self.next_frame = now+1/min(30, self.values["AcquisitionFrameRate"])
            width, height = self.values["Width"], self.values["Height"]
            offset = int(now*40) % 256
            row = bytes(v for x in range(width) for v in ((x+offset) % 256, (x*2+offset) % 256, 90))
            self.pending_frame = dict(width=width, height=height, pixels=row*height, sensorWidth=width,
                                      sensorHeight=height, timestamp=time.monotonic_ns(), blockId=offset,
                                      _received_at=now, capturedAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        if publish and self.pending_frame:
            self.last, self.pending_frame = self.pending_frame, None
            width, height = self.last["width"], self.last["height"]
            target_width, target_height = preview_size(width, height, self.preview_width, self.preview_height)
            # Simulation repeats one row; retain the original for snapshots.
            row = b"".join(self.last["pixels"][x*width//target_width*3:x*width//target_width*3+3]
                           for x in range(target_width))
            recording = dict(pixels=self.last["pixels"], width=width, height=height) if self.record_full_resolution else None
            return received, dict(self.last, width=target_width, height=target_height, pixels=row*target_height, _recording=recording)
        return received, None
    def save(self, path):
        save_json(path, self.values)
    def load(self, path):
        values = json.loads(path.read_text())
        for feature in self.features():
            if feature["name"] in values:
                self.set_feature(feature["key"], validate_value(feature, values[feature["name"]]))
    def snapshot(self, path):
        if not self.last:
            raise ValueError("No acquired image is available")
        path = path.with_suffix(".png")
        path.write_bytes(png_bytes(self.last["width"], self.last["height"], self.last["pixels"]))
        return path


class CameraWorker:
    def __init__(self, data, simulate=False, backend=None):
        self.data = Path(data)
        self.directory = self.data / ("simulation-camera" if simulate else "camera")
        self.directory.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.directory / "settings.json"
        self.settings = json.loads(self.settings_path.read_text()) if self.settings_path.exists() else {}
        try:
            preview = validate_preview(**self.settings.get("preview", dict(width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT)))
        except (ValueError, TypeError):
            preview = dict(width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT)
        self.profile_dir = self.profile_directory(self.settings.get("serial", ""))
        self.backend = backend
        self.simulate = simulate
        self.lock = threading.Lock()
        self.commands = queue.Queue(maxsize=32)
        self.shutdown = threading.Event()
        self.thread = threading.Thread(target=self.run, name="camera-owner", daemon=True)
        self.state = dict(type="snapshot", connected=False, simulated=simulate, serial=self.settings.get("serial", ""),
                          model="", devices=[], acquiring=False, desired=True, status="Starting camera service…",
                          error="", notice="", fps=0, frames=0, frameAge=None, features=[], featureRevision=0,
                          featureMode="none", parametersRequested=False, profiles=[], exports=[],
                          recording=dict(active=False, error=""),
                          previewWidth=preview["width"], previewHeight=preview["height"], previewMaxDimension=MAX_PREVIEW_DIMENSION)
        self.frame = None
        self.sequence = 0
        self.last_frame_time = None
        self.last_metadata = {}
        self.preview_requested = False
        self.feature_mode = "none"
        self.advanced_features = None
        self.recorder = None
        self.recording_token = ""
        self.recording_metadata = {}
        self.restore_path = self.directory / "recording-restore.json"
        self.recording_original = json.loads(self.restore_path.read_text()) if self.restore_path.exists() else None

    def restore_recording_settings(self):
        original = self.recording_original
        if not original or not self.state["connected"] or original["serial"] != self.state["serial"]:
            return
        self.backend.stop()
        self.update(acquiring=False)
        for key, value in original["values"].items():
            feature = self.backend.feature(key)
            if not feature:
                raise ValueError(f"Cannot restore camera parameter {key}")
            if feature["value"] != value:
                self.backend.set_feature(key, validate_value(feature, value))
        self.update(desired=original["desired"])
        if original["desired"]:
            self.backend.start()
            self.update(acquiring=True)
        self.restore_path.unlink(missing_ok=True)
        self.recording_original = None

    def start_recording(self, message):
        if self.recorder or self.recording_original:
            raise ValueError("A camera recording or settings restoration is already active")
        if message.get("simulated") is not self.simulate:
            raise ValueError("Recipe and camera must use the same simulation mode")
        token = message.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
            raise ValueError("Invalid recipe recording session")
        sample = recording_sample(message["sample"]) if message.get("sample") is not None else None
        exposure = next((f for name in ("ExposureTime", "ExposureTimeAbs")
                         if (f := self.backend.feature("camera:"+name)) is not None), None)
        trigger = self.backend.feature("camera:TriggerMode")
        if not exposure or not trigger or not exposure["readable"] or not trigger["readable"]:
            raise ValueError("This camera does not expose readable exposure and trigger controls")
        desired = self.state["desired"]
        original = dict(serial=self.state["serial"], desired=desired,
                        values={exposure["key"]: exposure["value"], trigger["key"]: trigger["value"]})
        self.backend.stop()
        self.update(acquiring=False)
        try:
            overrides = {exposure["key"]: message.get("exposure_time", 100),
                         trigger["key"]: message.get("trigger_mode", "On")}
            for key, value in overrides.items():
                feature = self.backend.feature(key)
                if not feature or not feature["available"] or not feature["writable"]:
                    raise ValueError("Recipe imaging requires writable exposure and trigger controls; check camera auto settings")
                validate_value(feature, value)
            width, height = (self.backend.feature("camera:"+name) for name in ("Width", "Height"))
            if not width or not height or not width["readable"] or not height["readable"]:
                raise ValueError("Cannot read the camera's recording dimensions")
            directory = self.data / "simulation-files/videos" if self.simulate else self.data / "videos"
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / (time.strftime("recipe-%Y%m%d-%H%M%S-")+uuid4().hex[:8]+".mp4")
            save_json(self.restore_path, original)
            self.recording_original = original
            self.recorder = VideoRecorder(path, width["value"], height["value"], metadata=sample)
            self.recording_token = token
            self.recording_metadata = dict(recipe=message.get("recipe"), serial=self.state["serial"],
                model=self.state["model"], simulated=self.simulate, overrides=overrides,
                original=original, startedAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            for key, value in overrides.items():
                self.backend.set_feature(key, value)
            self.backend.record_full_resolution = True
            self.backend.start()
            self.update(acquiring=True, recording=dict(active=True, file=path.name, error="", capturedFrames=0))
            self.refresh()
        except BaseException:
            if self.recorder:
                try:
                    self.finish_recording("failed")
                except Exception:
                    LOG.exception("Could not finish failed recipe recording")
            elif self.recording_original:
                self.restore_recording_settings()
            elif desired:
                self.backend.start()
                self.update(acquiring=True)
            raise

    def finish_recording(self, outcome):
        recorder, self.recorder = self.recorder, None
        self.recording_token = ""
        if recorder is None and self.recording_original is None:
            return
        # Publish loss of recording before potentially slow encoder finalization,
        # so the control service can stop motion immediately on acquisition errors.
        self.update(recording=dict(self.state["recording"], active=False,
                                   error=recorder.error if recorder else self.state["recording"].get("error", "")))
        if self.backend:
            self.backend.record_full_resolution = False
        error = ""
        summary = {}
        try:
            if recorder:
                summary = recorder.close()
                summary["url"] = recorder.path.resolve().as_uri()
                save_json(recorder.path.with_suffix(".json"), dict(self.recording_metadata, **summary, outcome=outcome))
        except Exception as exc:
            error = str(exc)
        try:
            self.restore_recording_settings()
        except Exception as exc:
            error = (error+"; " if error else "")+"Camera settings restoration failed: "+str(exc)
        self.update(recording=dict(active=False, **summary, error=error),
                    notice="Video saved: "+summary["file"] if summary else "")
        if error:
            raise ValueError(error)

    def profile_directory(self, serial):
        path = self.directory / "profiles" / hashlib.sha256(serial.encode()).hexdigest()[:16]
        path.mkdir(parents=True, exist_ok=True)
        return path

    def snapshot(self, include_features=True):
        with self.lock:
            state = copy.deepcopy({key: value for key, value in self.state.items()
                                   if include_features or key != "features"})
            state["frameAge"] = round(time.monotonic()-self.last_frame_time, 1) if self.last_frame_time else None
            return state

    def latest(self):
        with self.lock:
            return self.sequence, self.frame

    def update(self, **fields):
        with self.lock:
            if "features" in fields and fields["features"] != self.state["features"]:
                self.state["featureRevision"] += 1
            self.state.update(fields)

    def submit(self, message):
        future = concurrent.futures.Future()
        if self.shutdown.is_set():
            future.set_exception(RuntimeError("Camera service is stopping"))
        else:
            try:
                self.commands.put_nowait((message, future))
            except queue.Full:
                future.set_exception(ValueError("Camera is busy; retry shortly"))
        return future

    def refresh(self, features=True):
        profiles = []
        for path in sorted(self.profile_dir.glob("*.json")):
            try:
                entry = json.loads(path.read_text())
                if entry.get("serial") == self.state["serial"]:
                    profiles.append(dict(name=path.stem, startup=self.settings.get("startup", {}).get(self.state["serial"]) == path.stem))
            except (OSError, ValueError):
                pass
        export_dir = self.data / "diagnostics/camera-profiles"
        exports = [p.stem for p in sorted(export_dir.glob("*.json"))][:100] if export_dir.exists() else []
        self.update(profiles=profiles, exports=exports)
        if features:
            if not self.state["connected"]:
                self.update(features=[])
            elif self.feature_mode == "basic":
                self.update(features=basic_features(self.backend))
            elif self.feature_mode == "advanced" and self.advanced_features is not None:
                self.advanced_features = self.backend.features()
                self.update(features=self.advanced_features)

    def disconnect(self):
        try:
            if self.recorder:
                try:
                    self.finish_recording("interrupted")
                except Exception as exc:
                    self.update(error=str(exc))
            if self.backend:
                self.backend.close()
        except Exception as exc:
            self.update(error=f"Camera close failed: {exc}")
        finally:
            with self.lock:
                self.frame = None
                self.sequence += 1
                self.last_frame_time = None
                self.last_metadata = {}
            self.advanced_features = None
            self.update(connected=False, acquiring=False, features=[], parametersRequested=False, fps=0)

    def dispatch(self, message):
        action = message.get("action")
        self.update(error="", notice="")
        if action == "recording_metadata":
            if not self.recorder or message.get("token") != self.recording_token:
                raise ValueError("This recording belongs to another recipe")
            sample = message.get("sample")
            sample = recording_sample(sample)
            self.recorder.update_metadata(sample)
            return
        if action == "finish_recording":
            if self.recorder and message.get("token") != self.recording_token:
                raise ValueError("This recording belongs to another recipe")
            self.finish_recording(message.get("outcome", "completed"))
            self.refresh()
            return dict(recording=dict(self.state["recording"]))
        if self.recorder and action not in ("feature_mode", "refresh", "request_parameters", "set_preview", "snapshot"):
            raise ValueError("Camera settings are locked while recipe imaging is active")
        if action == "start_recording":
            if not self.state["connected"]:
                raise ValueError("Connect a camera before running a recipe with Imaging")
            self.start_recording(message)
            return
        if action == "feature_mode":
            mode = message.get("mode")
            if mode not in ("none", "basic", "advanced"):
                raise ValueError("Invalid camera feature mode")
            self.feature_mode = mode
            self.update(features=self.advanced_features or [] if mode == "advanced" else [], featureMode=mode)
            self.refresh(features=mode == "basic")
            return
        if action == "request_parameters":
            if not self.state["connected"]:
                raise ValueError("Camera is disconnected")
            features = self.backend.features()
            self.advanced_features = features
            self.feature_mode = "advanced"
            self.update(features=features, featureMode="advanced", parametersRequested=True)
            return
        if action == "set_preview":
            preview = validate_preview(message.get("width"), message.get("height"))
            settings = dict(self.settings, preview=preview)
            save_json(self.settings_path, settings)
            self.settings = settings
            if self.backend is not None:
                self.backend.preview_width, self.backend.preview_height = preview["width"], preview["height"]
            self.update(previewWidth=preview["width"], previewHeight=preview["height"], notice="Preview resolution saved; applies to the next image")
            return
        if action == "refresh":
            self.refresh()
            return
        if action == "select":
            serial = message.get("serial")
            if serial not in [d["serial"] for d in self.state["devices"]]:
                raise ValueError("Select an available camera")
            self.disconnect()
            self.settings["serial"] = serial
            self.profile_dir = self.profile_directory(serial)
            save_json(self.settings_path, self.settings)
            self.update(serial=serial, status="Connecting…")
            return
        if action == "reconnect":
            self.disconnect()
            return
        if action == "clear_startup":
            self.settings.setdefault("startup", {}).pop(self.state["serial"], None)
            save_json(self.settings_path, self.settings)
            self.refresh()
            return
        if not self.state["connected"]:
            raise ValueError("Camera is disconnected")
        if self.feature_mode != "advanced" and action in ("set", "execute", "start", "stop", "load_profile"):
            self.advanced_features = None
            self.update(parametersRequested=False)
        if action == "reset":
            self.backend.stop()
            self.update(acquiring=False)
            self.backend.reset()
            self.disconnect()
            self.update(status="Camera reset requested; reconnecting…")
            return
        if action in ("start", "stop"):
            if action == "start":
                self.backend.start()
            else:
                self.backend.stop()
            self.update(desired=action == "start", acquiring=action == "start", status="Waiting for image" if action == "start" else "Acquisition stopped")
        elif action in ("set", "execute"):
            # Refresh before validating: selectors/auto functions alter permissions and ranges.
            key = message.get("key")
            if not isinstance(key, str) or ":" not in key:
                raise ValueError("Invalid camera feature key")
            feature = self.backend.feature(key)
            if not feature or not feature["available"]:
                raise ValueError("Camera feature is unavailable")
            restart = bool(message.get("restart", False))
            running = self.state["acquiring"]
            if restart and running:
                self.backend.stop()
                self.update(acquiring=False)
            try:
                feature = self.backend.feature(key)
                if not feature or not feature["available"] or not feature["writable"]:
                    raise ValueError("Feature is read-only; it may require acquisition to stop")
                if action == "execute" and feature["kind"] != "command":
                    raise ValueError("This feature is not a command")
                if action == "set" and feature["kind"] == "command":
                    raise ValueError("Use Execute for command features")
                value = validate_value(feature, message.get("value")) if action == "set" else None
                self.backend.set_feature(feature["key"], value, action == "execute")
            finally:
                if restart and running:
                    self.backend.start()
                    self.update(acquiring=True)
        elif action == "snapshot":
            if not self.last_frame_time:
                raise ValueError("Wait for an image before saving a snapshot")
            directory = self.data / ("simulation-images" if self.simulate else "images")
            directory.mkdir(parents=True, exist_ok=True)
            name = time.strftime("capture-%Y%m%d-%H%M%S-") + str(time.time_ns() % 1000000000)
            path = self.backend.snapshot(directory / name)
            save_json(path.with_suffix(".json"), dict(self.last_metadata, serial=self.state["serial"], model=self.state["model"],
                                                     simulated=self.simulate, frameAge=time.monotonic()-self.last_frame_time))
            self.update(notice=f"Image saved: {path.name}")
        elif action in ("save_profile", "load_profile", "startup_profile", "export_profile", "import_profile"):
            name = profile_name(message.get("name"))
            path = self.profile_dir / (name+".pfs")
            manifest = self.profile_dir / (name+".json")
            if action == "save_profile":
                if not manifest.exists() and len(list(self.profile_dir.glob("*.json"))) >= 100:
                    raise ValueError("At most 100 camera profiles can be saved")
                temporary = path.with_suffix(".tmp")
                try:
                    self.backend.save(temporary)
                    with temporary.open("rb") as handle:
                        os.fsync(handle.fileno())
                    os.replace(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
                save_json(manifest, dict(serial=self.state["serial"], model=self.state["model"], simulated=self.simulate))
            elif action == "import_profile":
                directory = self.data / "diagnostics/camera-profiles"
                source = directory / (name+".json")
                if source.stat().st_size > MAX_MESSAGE:
                    raise ValueError("Profile file is too large")
                payload = json.loads(source.read_text())
                if payload.get("serial") != self.state["serial"] or payload.get("model") != self.state["model"] or payload.get("simulated") != self.simulate:
                    raise ValueError("Profile belongs to a different camera or simulation mode")
                contents = payload.get("features")
                if not isinstance(contents, str) or len(contents) > MAX_MESSAGE:
                    raise ValueError("Invalid profile data")
                temporary = path.with_suffix(".tmp")
                temporary.write_text(contents)
                os.replace(temporary, path)
                save_json(manifest, {key: payload[key] for key in ("serial", "model", "simulated")})
            else:
                info = json.loads(manifest.read_text())
                if info.get("serial") != self.state["serial"] or info.get("model") != self.state["model"] or info.get("simulated") != self.simulate:
                    raise ValueError("Profile belongs to a different camera")
                if action == "load_profile":
                    running = self.state["acquiring"]
                    self.backend.stop()
                    self.update(acquiring=False, status="Acquisition stopped; loading profile")
                    # If loading fails, remain stopped with read-back of the resulting state.
                    self.backend.load(path)
                    if running:
                        self.backend.start()
                        self.update(acquiring=True)
                elif action == "startup_profile":
                    self.settings.setdefault("startup", {})[self.state["serial"]] = name
                    save_json(self.settings_path, self.settings)
                elif action == "export_profile":
                    directory = self.data / "diagnostics/camera-profiles"
                    save_json(directory / (name+".json"), dict(info, features=path.read_text()))
            self.update(notice=f"Profile {action.replace('_profile', '').replace('_', ' ')}: {name}")
        else:
            raise ValueError("Unknown camera action")
        self.refresh()

    def run(self):
        discover_at = last_publish = 0
        last_received = 0
        fps_at, fps_count = time.monotonic(), 0
        try:
            try:
                self.backend = self.backend or (SimulatedCamera() if self.simulate else BaslerCamera())
                self.backend.preview_width, self.backend.preview_height = self.state["previewWidth"], self.state["previewHeight"]
            except (ImportError, OSError) as exc:
                self.update(status="Camera SDK is unavailable", error=f"Install the camera extra in the camera service environment; see Camera setup. {exc}")
            while not self.shutdown.is_set():
                now = time.monotonic()
                try:
                    message, future = self.commands.get_nowait()
                except queue.Empty:
                    message = future = None
                if future is not None and future.set_running_or_notify_cancel():
                    try:
                        if self.backend is None and message.get("action") not in ("set_preview", "feature_mode"):
                            raise ValueError("Camera SDK is not installed")
                        future.set_result(self.dispatch(message) or {})
                    except Exception as exc:
                        LOG.warning("Camera request %s failed: %s", message.get("action"), exc)
                        self.update(error=str(exc))
                        # A metadata/read-back error must not close the USB camera.
                        if message.get("action") not in ("refresh", "request_parameters", "feature_mode"):
                            try:
                                self.refresh()
                            except Exception:
                                pass
                        future.set_exception(ValueError(str(exc)))
                if self.backend is None:
                    self.shutdown.wait(0.1)
                    continue
                if not self.state["connected"] and now >= discover_at:
                    discover_at = now+3
                    try:
                        devices = self.backend.devices()
                        self.update(devices=devices)
                        serial = self.state["serial"]
                        if not serial and len(devices) == 1:
                            serial = devices[0]["serial"]
                            self.settings["serial"] = serial
                            self.profile_dir = self.profile_directory(serial)
                            save_json(self.settings_path, self.settings)
                            self.update(serial=serial)
                        if not self.state["connected"]:
                            matches = [d for d in devices if d["serial"] == serial]
                            if matches:
                                self.backend.open(serial)
                                self.update(connected=True, model=matches[0]["model"], status="Connected", error="")
                                self.restore_recording_settings()
                                startup = self.settings.get("startup", {}).get(serial)
                                if startup:
                                    try:
                                        self.dispatch(dict(action="load_profile", name=startup))
                                    except Exception as exc:
                                        self.update(desired=False, acquiring=False, status="Startup profile failed; acquisition stopped", error=str(exc))
                                if self.state["desired"]:
                                    self.backend.start()
                                    self.update(acquiring=True)
                                # Do not walk every GenICam node during acquisition.
                                # Feature discovery is requested by the settings UI.
                                self.refresh(features=self.feature_mode == "basic")
                            else:
                                self.update(status="Selected camera is unavailable" if serial else "Connect a Basler USB camera" if not devices else "Select a camera in Settings")
                    except Exception as exc:
                        LOG.warning("Camera connection failed: %s", exc, exc_info=True)
                        self.update(error=str(exc), status="Camera connection failed")
                        self.disconnect()
                if self.state["connected"]:
                    try:
                        if self.recorder and self.recorder.error:
                            try:
                                self.finish_recording("failed")
                            except ValueError as exc:
                                self.update(error=str(exc))
                        if self.state["acquiring"]:
                            publish = (self.preview_requested or self.recorder is not None or self.frame is None) and now-last_publish >= PREVIEW_INTERVAL
                            received, frame = self.backend.grab(publish)
                            if received:
                                fps_count += 1
                                last_received = time.monotonic()
                                self.update(status="Acquiring")
                            if frame:
                                recording = frame.pop("_recording", None)
                                if self.recorder and recording:
                                    self.recorder.offer(**recording)
                                    self.update(recording=dict(self.state["recording"], capturedFrames=self.recorder.captured))
                                last_publish = now
                                with self.lock:
                                    self.sequence += 1
                                    self.frame = frame
                                    self.last_frame_time = frame.pop("_received_at", time.monotonic())
                                    self.last_metadata = {k: v for k, v in frame.items() if k != "pixels"}
                                    self.state["frames"] += 1
                                self.update(status="Acquiring")
                            elif not received and (not last_received or now-last_received > 1):
                                self.update(status="Waiting for image / trigger")
                        else:
                            self.shutdown.wait(0.03)
                        if now-fps_at >= 1:
                            self.update(fps=round(fps_count/(now-fps_at), 1))
                            fps_at, fps_count = now, 0
                    except Exception as exc:
                        LOG.warning("Camera acquisition failed: %s", exc, exc_info=True)
                        self.update(error=str(exc), status="Camera disconnected; retrying…")
                        self.disconnect()
                else:
                    self.shutdown.wait(0.05)
        finally:
            self.disconnect()
            while not self.commands.empty():
                _, future = self.commands.get_nowait()
                if not future.done():
                    future.set_exception(RuntimeError("Camera service stopped"))
