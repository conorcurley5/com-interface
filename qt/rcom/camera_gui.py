"""Qt camera bridge. Pixels never pass through the motion service or JSON."""
from __future__ import annotations

import json
import time

from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtQuick import QQuickImageProvider

from .camera import MAX_FRAME, MAX_MESSAGE, MAX_PREVIEW_DIMENSION, PREVIEW_INTERVAL


class CameraImages(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image)
        import threading
        self.lock = threading.Lock()
        self.image = QImage()

    def set_image(self, image):
        with self.lock:
            self.image = image

    def requestImage(self, ident, size, requested_size):
        with self.lock:
            image = self.image
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image


class CameraBridge(QObject):
    changed = Signal()
    featuresChanged = Signal()
    catalogChanged = Signal()
    frameChanged = Signal()
    message = Signal(str, bool)

    def __init__(self, path, images):
        super().__init__()
        self.path, self.images = path, images
        self.state, self.features, self.pending = {}, [], {}
        self.catalog = dict(devices=[], profiles=[], exports=[])
        self.connected = False
        self.active = False
        self.features_mode = "none"
        self.features_subscribed = None
        self.busy = False
        self.frame_pending = False
        self.frame_requested_at = 0
        self.buffer, self.frame_buffer = bytearray(), bytearray()
        self.header = None
        self.ident = self.sequence = 0
        self.url = ""
        self.last_snapshot = 0
        self.last_frame = 0
        self.display_times = []
        self.display_fps = 0
        self.socket = QLocalSocket(self)
        self.socket.readyRead.connect(self.read)
        self.socket.disconnected.connect(self.disconnected)
        self.socket.errorOccurred.connect(lambda _: self.disconnected() if self.socket.state() == QLocalSocket.UnconnectedState else None)
        self.stream = QLocalSocket(self)
        self.stream.setReadBufferSize(MAX_FRAME+4096)
        self.stream.connected.connect(self.request_frame)
        self.stream.readyRead.connect(self.read_frames)
        self.stream.disconnected.connect(self.clear_frame)
        self.stream.errorOccurred.connect(lambda _: self.clear_frame())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.preview_timer = QTimer(self)
        self.preview_timer.timeout.connect(self.request_frame)
        self.preview_timer.start(round(PREVIEW_INTERVAL*1000))
        self.tick()

    @Property("QVariantMap", notify=changed)
    def stateData(self):
        return dict(self.state, serviceConnected=self.connected, busy=self.busy)

    @Property("QVariantList", notify=featuresChanged)
    def featuresData(self):
        return self.features

    @Property("QVariantList", notify=catalogChanged)
    def devicesData(self):
        return self.catalog["devices"]

    @Property("QVariantList", notify=catalogChanged)
    def profilesData(self):
        return self.catalog["profiles"]

    @Property("QVariantList", notify=catalogChanged)
    def exportsData(self):
        return self.catalog["exports"]

    @Property(str, notify=frameChanged)
    def frameSource(self):
        return self.url

    @Property(float, notify=frameChanged)
    def displayFps(self):
        return self.display_fps

    def clear_frame(self):
        self.frame_buffer.clear()
        self.header = None
        self.frame_pending = False
        self.url = ""
        self.display_fps = 0
        self.display_times = []
        self.images.set_image(QImage())
        self.frameChanged.emit()

    def disconnected(self):
        self.connected = False
        self.features_subscribed = None
        self.state = {}
        self.features = []
        self.catalog = dict(devices=[], profiles=[], exports=[])
        self.buffer.clear()
        if self.pending:
            self.message.emit("Camera service disconnected. Check camera settings before retrying; requests are not replayed.", True)
        self.pending.clear()
        self.busy = False
        self.stream.abort()
        self.clear_frame()
        self.featuresChanged.emit()
        self.catalogChanged.emit()
        self.changed.emit()

    def tick(self):
        # A late GUI timer must not declare failure while a heartbeat is queued.
        if self.socket.bytesAvailable():
            self.read()
        if self.stream.bytesAvailable():
            self.read_frames()
        now = time.monotonic()
        if self.socket.state() == QLocalSocket.ConnectedState and now-self.last_snapshot > 5:
            self.socket.abort()
        if self.socket.state() == QLocalSocket.UnconnectedState:
            self.last_snapshot = now
            self.socket.connectToServer(self.path)
        for ident, started in list(self.pending.items()):
            if now-started > 30:
                self.pending.pop(ident)
                self.message.emit("Camera operation timed out; check its current state before retrying.", True)
        busy = bool(self.pending)
        if busy != self.busy:
            self.busy = busy
            self.changed.emit()
        self.sync_feature_subscription()
        if self.active and self.connected and self.stream.state() == QLocalSocket.UnconnectedState:
            self.stream.connectToServer(self.path+".frames")
        if self.frame_pending and now-self.frame_requested_at > 3:
            self.stream.abort()
        if self.last_frame and now-self.last_frame > 1 and self.display_fps:
            self.display_fps = 0
            self.frameChanged.emit()

    @Slot(bool)
    def setPreviewActive(self, active):
        self.active = active
        if not active:
            self.stream.abort()
            self.clear_frame()

    @Slot(str)
    def setFeaturesMode(self, mode):
        if mode not in ("none", "basic", "advanced"):
            return
        if mode != self.features_mode:
            self.features_mode = mode
            self.features = []
            self.featuresChanged.emit()
        self.sync_feature_subscription()

    def sync_feature_subscription(self):
        if self.connected and not self.busy and self.features_mode != self.features_subscribed:
            if self.command("features_subscribe", json.dumps(dict(enabled=self.features_mode != "none", mode=self.features_mode))):
                self.features_subscribed = self.features_mode

    def request_frame(self):
        if not self.active or self.frame_pending or self.stream.state() != QLocalSocket.ConnectedState:
            return
        if self.stream.write(b"next\n") == 5:
            self.frame_pending = True
            self.frame_requested_at = time.monotonic()

    @Slot(str, str)
    def command(self, action, payload="{}"):
        if not self.connected or self.busy:
            self.message.emit("Camera service is disconnected or busy", True)
            return False
        try:
            fields = json.loads(payload)
            if not isinstance(fields, dict):
                raise ValueError("Invalid camera request")
            self.ident += 1
            data = json.dumps(dict(fields, id=self.ident, action=action), allow_nan=False).encode()+b"\n"
            if self.socket.write(data) != len(data):
                raise ValueError("Could not send camera request")
            self.pending[self.ident] = time.monotonic()
            self.busy = True
            self.changed.emit()
            return True
        except (ValueError, TypeError) as exc:
            self.message.emit(str(exc), True)
            return False

    def read(self):
        self.buffer.extend(bytes(self.socket.readAll()))
        if len(self.buffer) > MAX_MESSAGE:
            self.socket.abort()
            return
        while b"\n" in self.buffer:
            line, _, remainder = self.buffer.partition(b"\n")
            self.buffer = bytearray(remainder)
            try:
                message = json.loads(line)
                if message.get("type") == "snapshot":
                    if message.get("connected") and not self.state.get("connected"):
                        self.features_subscribed = None
                    catalog = {key: message.get(key, []) for key in self.catalog}
                    if catalog != self.catalog:
                        self.catalog = catalog
                        self.catalogChanged.emit()
                    features = message.pop("features", self.features)
                    if message.get("featureMode") != self.features_mode:
                        features = []
                    if features != self.features:
                        self.features = features
                        self.featuresChanged.emit()
                    previous_notice = self.state.get("notice")
                    self.state = message
                    self.connected = True
                    self.last_snapshot = time.monotonic()
                    if message.get("notice") and message["notice"] != previous_notice:
                        self.message.emit(message["notice"], False)
                    self.changed.emit()
                elif message.get("type") == "result":
                    self.pending.pop(message.get("id"), None)
                    self.busy = bool(self.pending)
                    if not message.get("ok"):
                        self.message.emit(message.get("error", "Camera operation failed"), True)
                        # Restore an optimistic toggle/dropdown even if the camera
                        # rejected a change and its feature values stayed identical.
                        self.featuresChanged.emit()
                    self.changed.emit()
            except (ValueError, TypeError, AttributeError):
                self.socket.abort()
                return

    def read_frames(self):
        self.frame_buffer.extend(bytes(self.stream.readAll()))
        if len(self.frame_buffer) > MAX_FRAME*2+8192:
            self.stream.abort()
            return
        while True:
            if self.header is None:
                if b"\n" not in self.frame_buffer:
                    if len(self.frame_buffer) > 4096:
                        self.stream.abort()
                    return
                line, _, rest = self.frame_buffer.partition(b"\n")
                self.frame_buffer = bytearray(rest)
                try:
                    header = json.loads(line)
                    width, height, length = header["width"], header["height"], header["length"]
                    if (any(type(v) is not int for v in (width, height, length)) or
                            not 0 <= width <= MAX_PREVIEW_DIMENSION or not 0 <= height <= MAX_PREVIEW_DIMENSION or length != width*height*3 or length > MAX_FRAME):
                        raise ValueError("Invalid frame")
                    self.header = header
                except (ValueError, KeyError, TypeError):
                    self.stream.abort()
                    return
            length = self.header["length"]
            if len(self.frame_buffer) < length:
                return
            pixels = bytes(self.frame_buffer[:length])
            del self.frame_buffer[:length]
            if length:
                # Own the memory before the receive buffer is reused.
                image = QImage(pixels, self.header["width"], self.header["height"], self.header["width"]*3, QImage.Format_RGB888).copy()
                self.images.set_image(image)
                self.sequence += 1
                self.url = "image://camera/"+str(self.sequence)
                now = time.monotonic()
                self.last_frame = now
                self.display_times = [t for t in self.display_times if t > now-1]+[now]
                self.display_fps = max(0, len(self.display_times)-1)/(now-self.display_times[0]) if len(self.display_times) > 1 else 0
                self.frameChanged.emit()
            elif not self.header.get("unchanged", False):
                self.url = ""
                self.images.set_image(QImage())
                self.display_times = []
                self.display_fps = 0
                self.frameChanged.emit()
            self.header = None
            self.frame_pending = False
