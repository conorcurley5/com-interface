from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from .config import default_socket
from .camera import camera_socket
from .camera_gui import CameraBridge, CameraImages
from .media_gui import MediaPreview


class Bridge(QObject):
    changed = Signal()
    recipesChanged = Signal()
    eventsChanged = Signal()
    message = Signal(str, bool)
    recipeSaved = Signal("QVariantMap")

    def __init__(self, socket_path):
        super().__init__()
        self.path = socket_path
        self.socket = QLocalSocket(self)
        self.socket.readyRead.connect(self.read)
        self.socket.connected.connect(self.socket_connected)
        self.socket.disconnected.connect(self.disconnected)
        self.socket.errorOccurred.connect(self.socket_error)
        self.buffer = bytearray()
        self.state = {}
        self.recipes = []
        self.events = []
        self.connected = False
        self.next_id = 1
        self.pending = {}
        self.screenshot_files = {}
        self.last_snapshot = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)
        self.tick()

    @Property("QVariantMap", notify=changed)
    def stateData(self):
        return self.state

    @Property(bool, notify=changed)
    def serviceConnected(self):
        return self.connected

    @Property("QVariantList", notify=recipesChanged)
    def recipesData(self):
        return self.recipes

    @Property("QVariantList", notify=eventsChanged)
    def eventsData(self):
        return self.events

    def disconnected(self):
        self.connected = False
        self.state = {}
        self.buffer.clear()
        if self.pending:
            self.message.emit("Service connection lost. Command outcome is unknown; requests will not be replayed.", True)
        self.pending.clear()
        self.changed.emit()

    def socket_connected(self):
        self.last_snapshot = time.monotonic()

    def socket_error(self, _error):
        if self.socket.state() == QLocalSocket.UnconnectedState:
            self.disconnected()

    def tick(self):
        if self.socket.bytesAvailable():
            self.read()
        now = time.monotonic()
        if self.socket.state() == QLocalSocket.ConnectedState and now-self.last_snapshot > 3:
            self.socket.abort()
            self.disconnected()
        if self.socket.state() == QLocalSocket.UnconnectedState:
            self.socket.connectToServer(self.path)
        expired = [key for key, started in self.pending.items() if now-started > 25]
        for key in expired:
            self.pending.pop(key)
            self.message.emit("Service request timed out. Check instrument status before continuing.", True)

    def read(self):
        self.buffer.extend(bytes(self.socket.readAll()))
        if len(self.buffer) > 4*1024*1024:
            self.socket.abort()
            return
        while b"\n" in self.buffer:
            line, _, remainder = self.buffer.partition(b"\n")
            self.buffer = bytearray(remainder)
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "snapshot":
                    self.cleanup_screenshot_cache(msg)
                    if msg.get("recipes", []) != self.recipes:
                        self.recipes = msg.get("recipes", [])
                        self.recipesChanged.emit()
                    if msg.get("events", []) != self.events:
                        self.events = msg.get("events", [])
                        self.eventsChanged.emit()
                    self.state = msg
                    self.connected = True
                    self.last_snapshot = time.monotonic()
                    self.changed.emit()
                elif msg.get("type") == "result":
                    self.pending.pop(msg.get("id"), None)
                    if not msg.get("ok"):
                        self.message.emit(str(msg.get("error", "Request failed")), True)
                    elif msg.get("recipe"):
                        self.recipeSaved.emit(msg["recipe"])
                        self.message.emit("Recipe saved", False)
            except (ValueError, UnicodeError):
                self.message.emit("Invalid control service message", True)

    @Slot(str, str)
    def command(self, action, payload="{}"):
        if not self.connected:
            self.message.emit("Control service is disconnected", True)
            return
        try:
            fields = json.loads(payload)
            if not isinstance(fields, dict):
                raise ValueError("Invalid request")
            ident = self.next_id
            self.next_id += 1
            data = (json.dumps(dict(fields, action=action, id=ident), allow_nan=False)+"\n").encode()
            if self.socket.write(data) != len(data):
                raise ValueError("Could not send request")
            self.pending[ident] = time.monotonic()
        except (ValueError, TypeError) as exc:
            self.message.emit(str(exc), True)


    def cleanup_screenshot_cache(self, snapshot):
        name = snapshot.get("hostSettings", {}).get("storage", {}).get("lastScreenshot")
        staged = self.screenshot_files.pop(name, None)
        if staged:
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass

    @Slot(QObject)
    def captureScreenshot(self, window):
        if not self.serviceConnected:
            self.message.emit("Connect to the control service before saving a screenshot", True)
            return
        try:
            inbox = self.stateData.get("hostSettings", {}).get("storage", {}).get("screenshotInbox")
            if not isinstance(inbox, str) or not Path(inbox).is_absolute():
                raise ValueError("Screenshot storage is unavailable; update the control service")
            directory = Path(inbox)
            directory.mkdir(parents=True, exist_ok=True)
            name = "screenshot-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:12]+".png"
            image = window.grabWindow()
            if image.isNull() or not image.save(str(directory / name), "PNG"):
                raise OSError("Could not capture or save the interface image")
            self.screenshot_files[name] = directory / name
            self.command("storage_screenshot", json.dumps(dict(name=name)))
        except (OSError, ValueError, RuntimeError) as exc:
            self.message.emit("Screenshot failed: "+str(exc), True)


def main():
    parser = argparse.ArgumentParser(description="RCOM Qt Quick touchscreen console")
    parser.add_argument("--socket", default=default_socket())
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--camera-socket", default=camera_socket())
    parser.add_argument("--screenshot", help=argparse.SUPPRESS)
    args, qt_args = parser.parse_known_args()
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([sys.argv[0], *qt_args])
    app.setFont(QFont("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans", 12))
    app.setApplicationName("RCOM")
    app.setOrganizationName("RAPID")
    engine = QQmlApplicationEngine()
    bridge = Bridge(args.socket)
    camera_images = CameraImages()
    camera_bridge = CameraBridge(args.camera_socket, camera_images)
    media_images = CameraImages()
    media_preview = MediaPreview(media_images)
    engine.addImageProvider("camera", camera_images)
    engine.addImageProvider("storageMedia", media_images)
    engine.rootContext().setContextProperty("cameraBackend", camera_bridge)
    engine.rootContext().setContextProperty("backend", bridge)
    engine.rootContext().setContextProperty("storageMediaBackend", media_preview)
    app.aboutToQuit.connect(media_preview.shutdown)
    engine.rootContext().setContextProperty("fullScreen", args.fullscreen)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml/Main.qml")))
    if not engine.rootObjects():
        return 1
    if args.screenshot:
        def capture():
            window = engine.rootObjects()[0]
            if not window.grabWindow().save(args.screenshot):
                print("Screenshot failed", file=sys.stderr)
                app.exit(1)
            else:
                app.quit()
        QTimer.singleShot(1800, capture)
    result = app.exec()
    del engine
    return result


if __name__ == "__main__":
    sys.exit(main())
