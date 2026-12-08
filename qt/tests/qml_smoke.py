"""Exercise real QML controls with a deterministic local service fixture.

No serial connection, socket listener, display server or physical motion required.
Screenshots are temporary inspection output, not shipped application assets.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import sys
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QPointF, Property, QUrl, Signal, Slot, Qt, qInstallMessageHandler
from PySide6.QtGui import QFont, QGuiApplication, QImage
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from rcom.config import Config
from rcom.gui import Bridge
from rcom.screenshots import import_screenshot
from rcom.notifications import DEFAULTS as NOTIFICATION_DEFAULTS, NotificationSettings
from rcom.recipes import validate_recipe
from rcom.camera import SimulatedCamera, basic_features
from rcom.camera_gui import CameraBridge, CameraImages
from rcom.media_gui import MediaPreview


class Fixture(QObject):
    changed = Signal()
    message = Signal(str, bool)
    recipeSaved = Signal("QVariantMap")

    def __init__(self):
        super().__init__()
        self.connected = True
        self.screenshot_files = {}
        self.actions = []
        self.remote_commit = "def456"+"0"*34
        self.media_files = tempfile.TemporaryDirectory(prefix="rcom-media-fixture-")
        self.preview_png = Path(self.media_files.name)/"capture.png"
        sample = QImage(800,600,QImage.Format_RGB888)
        sample.fill(0xff5458fb)
        assert sample.save(str(self.preview_png))
        self.preview_mp4 = Path(self.media_files.name)/"recording.mp4"
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=size=320x240:rate=10","-t","2","-c:v","libx264","-pix_fmt","yuv420p","-threads","1",str(self.preview_mp4)],check=True)
        recipe = validate_recipe(dict(name="Separation cycle", steps=[
            dict(kind="speed",value=1200,duration=30),dict(kind="wait",duration=5),
            dict(kind="position",value=10000),dict(kind="stop")]), Config())
        self.data = dict(online=True, ready=True, busy=False, simulated=True, canVerified=True,
            recoveryRequired=False,error="",config=asdict(Config()),
            standstill=dict(tolerance=5,settleMs=1000,known=True,withinTolerance=True,settled=True),
            status=dict(enabled=True,homed=True,fault=False,statusword=0x427,modeDisplay=3,
                        velocityActual=0,positionActual=10000),
            run=dict(state="idle",name="",step=0,total=0,elapsed=0),recipes=[recipe],
            configWritable=True,configRevision=0,configSaving=False,configError="",
            hostSettings=dict(busy=False,error="",notice="",notifications=dict(NOTIFICATION_DEFAULTS),
                power=dict(available=True,busy=False,requested=False,phase="idle",error=""),
                sessions=dict(available=True,busy=False,error="",journalStatus="Capturing service and kernel journal entries",currentId="boot-current",selectedId="boot-current",modules=["control","camera","console","update","kernel","system"],usedBytes=123456,
                    current=dict(id="boot-current",startedAt="2026-12-08T09:00:00Z",lastSeenAt="2026-12-08T13:00:00Z",state="active"),
                    history=[dict(id="boot-old",startedAt="2026-12-07T09:00:00Z",lastSeenAt="2026-12-07T16:00:00Z",endedAt="2026-12-07T16:00:00Z",state="completed")],entries=[],hasMore=False,olderBefore=0),
                firmware=dict(available=True,reason="",phase="idle",active=False,busy=False,serialPaused=False,ports=[],log="",error="",message="Ready to download firmware",repository="https://github.com/conorcurley5/rcom-device.git",branch="main",environment="esp32-s3-devkitc-1",commit="",uploadedCommit=""),
                updates=dict(available=True,busy=False,phase="idle",repository="https://github.com/conorcurley5/com-interface.git",branch="main",installedCommit="abc123456789",message="Ready to update",error="",reason="",checking=False,latestCommit="",comparison="unchecked",checkedAt="",checkError=""),
                serial=dict(busy=False,reason="",ports=[dict(path="/dev/serial/by-id/usb-ESP32-controller",device="/dev/ttyACM0",description="ESP32 controller",label="ESP32 controller · /dev/ttyACM0",aliases=["/dev/ttyACM0","/dev/serial/by-id/usb-ESP32-controller"])]),
                network=dict(available=True,reason="",interfaces=["wlan0"],
                interface="wlan0",enabled=True,address="192.168.1.42/24",connection="RCOM lab",
                networks=[dict(ssid="Lab Wi-Fi",bssid="AA:BB:CC:DD:EE:01",strength=84,security="WPA2",active=False),
                          dict(ssid="RCOM lab",bssid="AA:BB:CC:DD:EE:02",strength=62,security="WPA2",active=True)]),
                display=dict(idleDimSeconds=0,reason="",backlights=[dict(id="test",name="Touchscreen",kind="backlight",brightness=80,writable=True)]),
                storage=dict(root="/var/lib/rcom",category="recipes",device="/dev/sda1",available=True,busy=False,error="",notice="",reason="",
                    capacity=dict(total=64000000000,free=42000000000),progress=dict(done=0,total=0,files=0,count=0,name=""),
                    volumes=[dict(device="/dev/sda1",uuid="test-usb",label="Lab USB",filesystem="exfat",mounted=True,mount="/media/rcom/Lab USB",readonly=False,reason="")],
                    local=dict(path="/var/lib/rcom/recipes",relative="",truncated=False,entries=[dict(name="recipe.json",directory=False,size=780)]),
                    usb=dict(path="/media/rcom/Lab USB",relative="",truncated=False,writable=True,entries=[self.media_entry("imported.png")]))),
            history=[0]*20+[i*30 for i in range(40)]+[1200]*30+[1200-i*40 for i in range(30)],
            events=[dict(time="10:42:00",level="info",message="Connection recovered; zero velocity verified"),
                    dict(time="10:41:50",level="info",message="Simulator connected")])

        self.screenshot_images = Path(self.media_files.name)/"images"
        self.screenshot_images.mkdir()
        self.data["hostSettings"]["storage"].update(screenshotInbox=str(Path(self.media_files.name)/"screenshot-cache"),lastScreenshot="")

    @Slot(QObject)
    def captureScreenshot(self, window):
        Bridge.captureScreenshot(self, window)

    def media_entry(self, name):
        video=name.endswith(".mp4")
        return dict(name=name,directory=False,size=2400000,previewKind="video" if video else "image",
                    previewUrl=(self.preview_mp4 if video else self.preview_png).as_uri())

    @Property("QVariantMap", notify=changed)
    def stateData(self):
        return self.data

    @Property(bool, notify=changed)
    def serviceConnected(self):
        return self.connected

    @Property("QVariantList", notify=changed)
    def recipesData(self):
        return self.data.get("recipes", [])

    @Property("QVariantList", notify=changed)
    def eventsData(self):
        return self.data.get("events", [])

    @Slot(str,str)
    def command(self, action, payload):
        fields=json.loads(payload)
        if action=="session_event":
            return
        self.actions.append((action,fields))
        if action=="storage_screenshot":
            storage=self.data["hostSettings"]["storage"]
            import_screenshot(storage["screenshotInbox"],self.screenshot_images,fields["name"])
            storage["lastScreenshot"]=fields["name"]
            Bridge.cleanup_screenshot_cache(self,self.data)
            self.changed.emit()
        elif action=="sessions_query":
            sessions=self.data["hostSettings"]["sessions"]
            sessions.update(selectedId=fields.get("sessionId") or "boot-current",entries=[dict(id=10,time="2026-12-08T12:00:00Z",module=fields.get("module") if fields.get("module")!="all" else "control",level=fields.get("level") if fields.get("level")!="all" else "info",kind="journal",message="Service log fixture",details='{"test":true}')])
            self.changed.emit()
        elif action=="software_update_check":
            updates=self.data["hostSettings"]["updates"]
            installed=updates["installedCommit"]
            updates.update(latestCommit=self.remote_commit,checking=False,checkError="",checkedAt="2026-12-08T12:00:00+00:00",
                comparison="installed_unknown" if not installed else "up_to_date" if installed==self.remote_commit else "update_available")
            self.changed.emit()
        elif action=="save_recipe":
            recipe=validate_recipe(fields["recipe"],Config())
            self.data["recipes"].append(recipe)
            self.recipeSaved.emit(recipe)
            self.changed.emit()
        elif action=="save_config":
            assert set(fields["config"]) == set(asdict(Config())), fields["config"]
            Config(**fields["config"])
            self.data["config"]=fields["config"]
            self.data["configRevision"]+=1
            self.changed.emit()
        elif action=="notifications_save":
            self.data["hostSettings"]["notifications"].update(NotificationSettings.validate(fields["notifications"]))
            self.changed.emit()
        elif action=="display_save":
            if "idleDimSeconds" in fields["display"]:
                self.data["hostSettings"]["display"]["idleDimSeconds"]=fields["display"]["idleDimSeconds"]
            self.changed.emit()
        elif action=="storage_browse":
            storage=self.data["hostSettings"]["storage"]
            if fields["side"]=="local":
                storage["category"]=fields.get("category",storage["category"])
                storage["local"].update(relative=fields["path"],path="/var/lib/rcom/"+storage["category"]+("/"+fields["path"] if fields["path"] else ""),
                    entries=[self.media_entry("recording.mp4" if storage["category"]=="videos" else "capture.png")] if fields["path"] else [dict(name="Run 1",directory=True,size=0),self.media_entry("recording.mp4" if storage["category"]=="videos" else "capture.png")])
            self.changed.emit()
        elif action in ("storage_mount","storage_unmount"):
            storage=self.data["hostSettings"]["storage"]
            storage["volumes"][0]["mounted"]=action=="storage_mount"
            storage["usb"]["path"]="/media/rcom/Lab USB" if action=="storage_mount" else ""
            storage["usb"]["entries"]=[self.media_entry("imported.png")] if action=="storage_mount" else []
            self.changed.emit()


class CameraFixture(QObject):
    changed = Signal()
    featuresChanged = Signal()
    frameChanged = Signal()
    message = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.camera = SimulatedCamera()
        self.actions = []
        self.preview = False
        self.preview_changes = []
        self.source = "image://camera/fixture"
        self.preview_width, self.preview_height = 640, 400
        self.feature_mode = "none"
        self.parameters_requested = False
        self.feature_modes = []

    @Property("QVariantMap", notify=changed)
    def stateData(self):
        return dict(serviceConnected=True, connected=True, acquiring=True, simulated=True, busy=False,
                    status="Acquiring", model="Simulated camera", serial="SIMULATED", fps=20, frameAge=0.1,
                    devices=self.camera.devices(), profiles=[dict(name="Lab", startup=True)], exports=["Lab"],
                    previewWidth=self.preview_width, previewHeight=self.preview_height, previewMaxDimension=4096,
                    featureMode=self.feature_mode, parametersRequested=self.parameters_requested)

    @Property("QVariantList", notify=featuresChanged)
    def featuresData(self):
        if self.feature_mode == "basic":
            return basic_features(self.camera)
        return self.camera.features() if self.feature_mode == "advanced" and self.parameters_requested else []

    @Property("QVariantList", notify=changed)
    def devicesData(self):
        return self.camera.devices()

    @Property("QVariantList", notify=changed)
    def profilesData(self):
        return [dict(name="Lab", startup=True)]

    @Property("QVariantList", notify=changed)
    def exportsData(self):
        return ["Lab"]

    @Property(str, notify=frameChanged)
    def frameSource(self):
        return self.source

    @Property(float, notify=frameChanged)
    def displayFps(self):
        return 20.0

    @Slot(bool)
    def setPreviewActive(self, value):
        self.preview = value
        self.preview_changes.append(value)

    @Slot(str)
    def setFeaturesMode(self, value):
        self.feature_mode = value
        self.feature_modes.append(value)
        self.changed.emit()
        self.featuresChanged.emit()

    @Slot(str, str)
    def command(self, action, payload):
        fields = json.loads(payload)
        self.actions.append((action, fields))
        if action == "set_preview":
            self.preview_width, self.preview_height = fields["width"], fields["height"]
            self.changed.emit()
        elif action == "request_parameters":
            self.parameters_requested = True
            self.changed.emit()
            self.featuresChanged.emit()


warnings=[]


class DelayedCameraImages(CameraImages):
    delay = 0
    def requestImage(self, ident, size, requested_size):
        if self.delay:
            time.sleep(self.delay)
        return super().requestImage(ident, size, requested_size)


def handler(kind,context,message):
    warnings.append(message)
    print(message,file=sys.stderr)


def main():
    qInstallMessageHandler(handler)
    QQuickStyle.setStyle("Basic")
    app=QGuiApplication(sys.argv)
    app.setFont(QFont("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans",12))
    # Feed the real GUI frame decoder a larger, fragmented RGB preview.
    bridge=CameraBridge("/tmp/rcom-qml-unused.sock",CameraImages())
    bridge.timer.stop()
    bridge.preview_timer.stop()
    bridge.socket.abort()
    bridge.stream.abort()
    payload=json.dumps(dict(width=1024,height=1024,length=1024*1024*3)).encode()+b"\n"+b"rgb"*(1024*1024)
    aborted=[]
    chunks=[payload[:1000],payload[1000:]]
    bridge.stream=SimpleNamespace(readAll=lambda: chunks.pop(0),abort=lambda: aborted.append(True))
    bridge.read_frames()
    assert not bridge.url and not aborted
    bridge.read_frames()
    assert bridge.images.image.width()==1024 and bridge.images.image.height()==1024
    assert bridge.url and not aborted
    chunks.append(b'{"width":4097,"height":1,"length":12291}\n')
    bridge.read_frames()
    assert aborted
    bridge.deleteLater()
    engine=QQmlApplicationEngine()
    backend=Fixture()
    camera=CameraFixture()
    images=DelayedCameraImages()
    media_images=DelayedCameraImages()
    media=MediaPreview(media_images)
    # A 4:3 source on a wider display exposes letterboxing/cropping errors.
    frame=QImage(640,480,QImage.Format_RGB888)
    frame.fill(Qt.red)
    images.set_image(frame)
    engine.addImageProvider("camera",images)
    engine.addImageProvider("storageMedia",media_images)
    engine.rootContext().setContextProperty("storageMediaBackend",media)
    engine.rootContext().setContextProperty("cameraBackend",camera)
    engine.rootContext().setContextProperty("backend",backend)
    engine.rootContext().setContextProperty("fullScreen",False)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parents[1]/"rcom/qml/Main.qml")))
    assert engine.rootObjects(), "QML did not load"
    window=engine.rootObjects()[0]
    QTest.qWait(200)

    def control(name):
        result=window.findChild(QObject,name)
        if result is None:
            items=[window.contentItem()]
            while items:
                item=items.pop()
                if item.objectName()==name:
                    result=item
                    break
                items.extend(item.childItems())
        assert result is not None, name
        return result

    def click(name):
        item=control(name)
        assert item.property("enabled"), f"{name} disabled"
        assert item.property("visible"), f"{name} hidden"
        ancestor=item.parentItem()
        while ancestor:
            if ancestor.metaObject().indexOfProperty("contentY")>=0:
                y=item.mapToItem(ancestor,QPointF(item.width()/2,item.height()/2)).y()
                if y>ancestor.height()-10:
                    ancestor.setProperty("contentY",min(ancestor.property("contentHeight")-ancestor.height(),ancestor.property("contentY")+y-ancestor.height()+item.height()))
                elif y<10:
                    ancestor.setProperty("contentY",max(0,ancestor.property("contentY")+y-item.height()))
                QTest.qWait(30)
            ancestor=ancestor.parentItem()
        point=item.mapToScene(QPointF(item.width()/2,item.height()/2)).toPoint()
        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,point)
        QTest.qWait(60)

    def screenshot(name):
        QTest.qWait(80)
        assert window.grabWindow().save(f"/tmp/rcom-{name}.png")

    screenshot("control-ready")
    assert camera.preview, "Control should open directly on the camera preview"
    manual_panel=control("manualControlPanel")
    camera_panel=control("cameraControlPanel")
    panel_width=manual_panel.width()+camera_panel.width()
    assert abs(manual_panel.width()/panel_width-0.3)<0.01
    assert manual_panel.parentItem() is camera_panel.parentItem()
    assert control("controlPanelDivider").width()==1
    assert abs(camera_panel.x()-manual_panel.x()-manual_panel.width()-1)<1
    for removed in ("instrumentViewButton", "cameraViewButton", "cameraFullscreenButton", "cameraAcquireButton"):
        assert window.findChild(QObject,removed) is None, removed
    click("cameraSnapshotButton")
    assert camera.actions[-1][0]=="snapshot"
    preview_changes=len(camera.preview_changes)
    preview=control("cameraPreviewImage")
    normal_width=preview.width()
    normal_height=preview.height()
    click("cameraEnlargeButton")
    assert control("controlPage").property("cameraExpanded")
    assert control("stopButton").property("visible")
    assert not control("forwardButton").property("visible")
    assert preview.width()>normal_width and preview.height()>normal_height
    for _ in range(100):
        if preview.property("paintedWidth")>0:
            break
        QTest.qWait(20)
    assert preview.property("paintedWidth")>0, f"Camera image not ready: {preview.property('source')}"
    assert preview.property("paintedWidth")<=preview.width()+1
    assert preview.property("paintedHeight")<=preview.height()+1
    assert abs(preview.property("paintedWidth")/preview.property("paintedHeight")-4/3)<0.01
    assert camera.preview and len(camera.preview_changes)==preview_changes
    # Keep the red frame on screen while a deliberately slow green replacement loads.
    images.delay=0.3
    replacement=QImage(640,480,QImage.Format_RGB888)
    replacement.fill(Qt.green)
    images.set_image(replacement)
    camera.source="image://camera/replacement"
    camera.frameChanged.emit()
    QTest.qWait(40)
    sample=preview.mapToScene(QPointF(preview.width()/2,preview.height()/2)).toPoint()
    assert window.grabWindow().pixelColor(sample).red()>200, "Preview cleared during asynchronous frame loading"
    for _ in range(100):
        QTest.qWait(20)
        time.sleep(0.01)  # Let the Python image provider run on Qt's loader thread.
        if window.grabWindow().pixelColor(sample).green()>100:
            break
    assert window.grabWindow().pixelColor(sample).green()>100, "Replacement frame did not appear"
    images.delay=0
    screenshot("camera-expanded")
    click("cameraSnapshotButton")
    assert camera.actions[-1][0]=="snapshot"
    click("cameraReduceButton")
    assert not control("controlPage").property("cameraExpanded")
    assert control("forwardButton").property("visible")
    assert camera.preview and len(camera.preview_changes)==preview_changes
    window.resize(1024,600)
    QTest.qWait(100)
    assert abs(manual_panel.width()/(manual_panel.width()+camera_panel.width())-0.3)<0.01
    for name in ("reverseButton", "forwardButton", "manualSpeedModeButton", "manualPositionModeButton"):
        assert not control(name).property("contentItem").property("truncated"), f"{name} clips its label"
    click("manualPositionModeButton")
    assert control("manualPositionSpeedField").property("visible")
    position_button=control("manualPositionButton")
    assert position_button.mapToScene(QPointF(0,position_button.height())).y()<600
    screenshot("control-position-compact")
    click("manualSpeedModeButton")
    click("cameraEnlargeButton")
    assert control("stopButton").property("visible")
    assert not manual_panel.property("visible")
    screenshot("camera-expanded-compact")
    click("cameraReduceButton")
    assert camera.preview and len(camera.preview_changes)==preview_changes
    click("nav1")
    assert not camera.preview
    click("nav0")
    assert camera.preview
    window.resize(1280,800)
    QTest.qWait(100)
    if "--camera-only" in sys.argv:
        assert not warnings, f"QML warnings: {warnings}"
        print("Camera Qt checks passed: default preview, 30/70 panel split, enlarge/reduce, retained frames, aspect fit, snapshot, stop access and page visibility at both display sizes")
        del engine
        return 0
    assert window.property("toastDuration")==3000
    backend.message.emit("Test notification",True)
    QTest.qWait(30)
    assert window.property("unreadNotifications")==1
    assert control("notificationToast").property("visible")
    assert control("notificationToastText").property("text")=="Test notification"
    progress=control("notificationToastProgress")
    assert progress.property("visible")
    initial_progress=progress.property("value")
    QTest.qWait(150)
    assert 0<progress.property("value")<initial_progress
    screenshot("notification-toast")
    QTest.qWait(3000)
    assert not control("notificationToast").property("visible")
    assert window.property("unreadNotifications")==1
    backend.message.emit("First queued notification",False)
    backend.message.emit("Second queued notification",False)
    QTest.qWait(30)
    assert control("notificationToastText").property("text")=="First queued notification"
    click("dismissToastButton")
    assert control("notificationToastText").property("text")=="Second queued notification"
    click("viewToastButton")
    assert control("notificationCenter").property("visible")
    assert window.property("unreadNotifications")==0
    assert not control("notificationToast").property("visible")
    screenshot("notifications")
    before_stop=len(backend.actions)
    click("stopButton")
    assert len(backend.actions)==before_stop+1
    assert backend.actions[-1][0]=="stop"
    assert not control("notificationCenter").property("visible")
    def saved_notifications():
        value=window.property("notifications")
        return value.toVariant() if hasattr(value,"toVariant") else value
    assert any(item["message"]=="Test notification" for item in saved_notifications())
    backend.data.update(error="Test drive fault",recoveryRequired=True,ready=False)
    backend.changed.emit()
    QTest.qWait(30)
    assert control("notificationToastText").property("text")=="Test drive fault"
    assert "Test drive fault" not in control("controlSummary").property("text")
    count=len(saved_notifications())
    backend.changed.emit()
    QTest.qWait(30)
    assert len(saved_notifications())==count, "Repeated snapshots must not repeat notifications"
    click("dismissToastButton")
    assert not control("resetFaultButton").property("visible")
    backend.data["status"]["fault"]=True
    backend.changed.emit()
    QTest.qWait(30)
    reset=control("resetFaultButton")
    assert reset.property("visible") and reset.property("enabled")
    window.resize(1024,600)
    QTest.qWait(30)
    assert not reset.property("contentItem").property("truncated")
    assert reset.mapToScene(QPointF(0,0)).x()>=0
    stop=control("stopButton")
    assert stop.mapToScene(QPointF(stop.width(),0)).x()<=window.width()
    backend.data["busy"]=True
    backend.changed.emit()
    QTest.qWait(30)
    assert not reset.property("enabled")
    backend.data["busy"]=False
    backend.changed.emit()
    QTest.qWait(30)
    before_reset=len(backend.actions)
    click("resetFaultButton")
    assert len(backend.actions)==before_reset, "Fault reset must wait for confirmation"
    assert control("confirmationApplyButton").property("text")=="Reset & enable"
    click("confirmationApplyButton")
    assert backend.actions[-1]==("reset_fault",{})
    backend.data["status"]["fault"]=False
    window.resize(1280,800)
    backend.data.update(error="",recoveryRequired=False,ready=True)
    backend.data["events"].insert(0,dict(time="10:43:00",level="info",message="New instrument activity"))
    backend.changed.emit()
    QTest.qWait(30)
    assert control("notificationToastText").property("text")=="New instrument activity"
    click("dismissToastButton")
    QTest.qWait(1100)
    assert not window.property("dimmed"), "Never dim must remain disabled after a touch"
    click("manualTargetField")
    assert control("numberPad").property("visible")
    assert control("overlayStopButton").property("visible")
    click("numberKey7")
    click("numberKey5")
    click("numberKey0")
    screenshot("keypad")
    click("numberApplyButton")
    assert window.property("speedValue")==750
    assert not control("overlayStopButton").property("visible")
    click("manualTargetField")
    click("overlayStopButton")
    assert backend.actions[-1][0]=="stop"
    assert not control("numberPad").property("visible")
    click("forwardButton")
    assert backend.actions[-1]==("speed",dict(value=750,acceleration=1000,deceleration=1000))
    click("reverseButton")
    assert backend.actions[-1]==("speed",dict(value=-750,acceleration=1000,deceleration=1000))

    def manual_number(field, value):
        click(field)
        for digit in str(value):
            click("numberKey"+digit)
        click("numberApplyButton")

    manual_number("manualAccelerationField",1234)
    manual_number("manualDecelerationField",2345)
    click("forwardButton")
    assert backend.actions[-1]==("speed",dict(value=750,acceleration=1234,deceleration=2345))
    click("reverseButton")
    assert backend.actions[-1]==("speed",dict(value=-750,acceleration=1234,deceleration=2345))
    backend.changed.emit()  # Telemetry updates must not discard edits.
    QTest.qWait(30)
    assert control("manualAccelerationField").property("value")=="1234"
    click("manualPositionModeButton")
    assert control("manualAccelerationField").property("value")=="1000"
    assert control("manualDecelerationField").property("value")=="1000"
    assert control("manualPositionSpeedField").property("value")=="1000"
    manual_number("manualAccelerationField",3456)
    manual_number("manualDecelerationField",4567)
    manual_number("manualPositionSpeedField",650)
    click("manualPositionButton")
    assert backend.actions[-1]==("position",dict(value=0,acceleration=3456,deceleration=4567,position_velocity=650))
    screenshot("control-position")
    click("manualSpeedModeButton")
    assert control("manualAccelerationField").property("value")=="1234"
    assert control("manualDecelerationField").property("value")=="2345"
    backend.data["config"].update(acceleration=2600,deceleration=2700,position_velocity=800)
    backend.changed.emit()
    QTest.qWait(30)
    assert control("manualAccelerationField").property("value")=="2600"
    assert control("manualDecelerationField").property("value")=="2700"
    click("manualPositionModeButton")
    assert control("manualPositionSpeedField").property("value")=="800"
    backend.data["config"].update(acceleration=1000,deceleration=1000,position_velocity=1000)
    backend.changed.emit()
    click("manualSpeedModeButton")
    backend.data["busy"]=True
    backend.changed.emit()
    QTest.qWait(50)
    assert not control("forwardButton").property("enabled")
    assert control("stopButton").property("enabled")
    click("stopButton")
    assert backend.actions[-1][0]=="stop"
    backend.data["busy"]=False
    backend.changed.emit()
    click("nav1")
    assert window.property("page")==1
    assert not control("stopButton").property("visible")
    assert not control("overlayStopButton").property("visible")
    screenshot("recipes")
    click("newRecipeButton")
    editor=control("recipeEditor")
    assert editor.property("visible")
    assert editor.width()==window.width() and editor.height()==window.height()
    QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,QPointF(47,60).toPoint())
    QTest.qWait(20)
    assert window.property("page")==1 and editor.property("visible"), "Editor must block underlying navigation"
    screenshot("recipe-editor")
    click("recipeNameField")
    assert control("nameKeyboard").property("visible")
    control("nameKeyboard").setProperty("value","Touch recipe")
    screenshot("keyboard")
    click("nameDoneButton")
    assert editor.property("recipeName")=="Touch recipe"
    def recipe_number(field, value):
        click(field)
        assert control("numberPad").property("visible"), field
        for digit in str(value):
            click("numberKey"+digit)
        click("numberApplyButton")
        assert control(field).property("value")==str(value), field

    def add_recipe_step(kind):
        click("addRecipeStepButton")
        screenshot("recipe-add-step-menu")
        click("addRecipeStep_"+kind)

    click("recipeOptionsButton")
    screenshot("recipe-options-menu")
    click("recipeImagingOption")
    assert control("recipeImagingPanel").property("visible")
    assert control("recipeImagingTriggerMode").property("currentText")=="On"
    assert control("recipeImagingExposure").property("value")=="100"
    click("recipeImagingTriggerMode")
    screenshot("recipe-trigger-dropdown")
    click("recipeImagingTriggerModeOption1")
    assert control("recipeImagingTriggerMode").property("currentText")=="Off"
    click("recipeImagingTriggerMode")
    click("recipeImagingTriggerModeOption0")
    assert control("recipeImagingTriggerMode").property("currentText")=="On"
    recipe_number("recipeImagingExposure", 200)
    divider=control("recipeEditorImagingDivider")
    assert control("recipeEditorStep0").mapToScene(QPointF(0,0)).y()-divider.mapToScene(QPointF(0,0)).y()>=17
    screenshot("recipe-editor-imaging")
    recipe_number("recipeStep_acceleration0", 321)
    recipe_number("recipeStep_deceleration0", 654)
    add_recipe_step("position")
    recipe_number("recipeStep_position_velocity1", 450)
    recipe_number("recipeStep_acceleration1", 1111)
    recipe_number("recipeStep_deceleration1", 2222)
    screenshot("recipe-editor-profiles")
    click("saveRecipeButton")
    assert backend.actions[-1][0]=="save_recipe"
    assert backend.actions[-1][1]["recipe"]["imaging"]==dict(trigger_mode="On",exposure_time=200)
    saved_steps=backend.actions[-1][1]["recipe"]["steps"]
    assert saved_steps[0]==dict(kind="speed",value=500,duration=10,acceleration=321,deceleration=654)
    assert saved_steps[1]==dict(kind="position",value=0,position_velocity=450,acceleration=1111,deceleration=2222)
    assert not editor.property("visible")
    assert control("recipeDetailsImaging").property("visible")
    assert "Trigger On" in control("recipeDetailsImagingText").property("text")
    assert "200" in control("recipeDetailsImagingText").property("text")
    divider=control("recipeDetailsImagingDivider")
    assert control("recipeDetailsStep0").mapToScene(QPointF(0,0)).y()-divider.mapToScene(QPointF(0,0)).y()>=17
    screenshot("recipe-details-imaging")
    saved_id=backend.data["recipes"][-1]["id"]
    click("savedRecipe_"+backend.data["recipes"][0]["id"])
    assert not control("recipeDetailsImaging").property("visible")
    click("savedRecipe_"+saved_id)
    assert control("recipeDetailsImaging").property("visible")
    click("editRecipeButton")
    assert editor.property("visible")
    assert editor.width()==window.width() and editor.height()==window.height()
    assert control("recipeImagingPanel").property("visible")
    assert control("recipeImagingExposure").property("value")=="200"
    click("removeRecipeImaging")
    assert not control("recipeImagingPanel").property("visible")
    click("cancelRecipeButton")
    click("newRecipeButton")
    assert not control("overlayStopButton").property("visible")
    assert not control("recipeImagingPanel").property("visible")
    click("cancelRecipeButton")
    assert not editor.property("visible")
    click("runRecipeButton")
    click("confirmationApplyButton")
    assert backend.actions[-1]==("run_recipe",dict(recipeId=saved_id))
    saved_run=backend.data["run"]
    saved_status=dict(backend.data["status"])
    run_recipe=backend.data["recipes"][-1]
    backend.data.update(busy=True,run=dict(state="running",runId="ui-run-1",recipeId=saved_id,
        name=run_recipe["name"],steps=run_recipe["steps"],imaging=run_recipe["imaging"],step=1,total=2,
        completedSteps=0,phase="holding",elapsed=5,progress=0.25,remainingSeconds=25,recording={}))
    backend.data["status"].update(velocityActual=500,positionActual=1234)
    backend.changed.emit()
    QTest.qWait(100)
    assert window.property("page")==4
    assert camera.preview
    assert control("recipeRunActiveTitle").property("text")=="Hold velocity"
    assert control("recipeRunUpcomingSteps").property("count")==1
    assert control("recipeRunProgressLabel").property("text")=="25%"
    assert control("recipeRunRemaining").property("text")=="≈ 00:25 remaining"
    assert "500" in control("recipeRunActualVelocity").property("text")
    assert "234" in control("recipeRunActualPosition").property("text")
    left,right=control("recipeRunStepsPanel"),control("recipeRunCameraPanel")
    assert abs(left.width()-right.width())<=1, (left.width(),right.width())
    screenshot("recipe-running")
    window.resize(1024,600)
    QTest.qWait(100)
    assert abs(left.width()-right.width())<=1, (left.width(),right.width())
    assert control("recipeRunStopButton").mapToScene(QPointF(0,0)).y()>=0
    assert control("recipeRunProgress").mapToScene(QPointF(0,10)).y()<600
    screenshot("recipe-running-compact")
    backend.data["run"].update(step=2,completedSteps=1,phase="moving",progress=0.5)
    backend.changed.emit()
    QTest.qWait(30)
    assert control("recipeRunActiveTitle").property("text")=="Move to position"
    assert control("recipeRunUpcomingSteps").property("count")==0
    click("nav3")
    assert not camera.preview
    click("nav1")
    assert window.property("page")==4 and camera.preview
    click("recipeRunStopButton")
    assert backend.actions[-1][0]=="stop"
    backend.data["run"].update(state="cancelled")
    backend.data["busy"]=False
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("recipeVideoDialog").property("visible")
    assert "cancelled" in control("recipeRunStatus").property("text")
    backend.data["run"].update(runId="ui-run-2",state="completed",phase="completed",progress=1,
        completedSteps=2,recording=dict(url=backend.preview_mp4.as_uri(),error=""))
    backend.changed.emit()
    QTest.qWait(100)
    assert control("recipeVideoDialog").property("visible")
    assert control("recipeVideoPreview").property("radius")==15
    assert window.property("mediaPreviewOpen")
    assert not control("overlayStopButton").property("visible")
    if backend.preview_mp4.exists():
        for _ in range(150):
            if not media.state["loading"]:
                break
            QTest.qWait(20)
        assert not media.state["error"], media.state
        preview=control("recipeVideoImage")
        red=QImage(320,240,QImage.Format_RGB888); red.fill(Qt.red)
        media.publish(red)
        sample=preview.mapToScene(QPointF(preview.width()/2,preview.height()/2)).toPoint()
        for _ in range(100):
            QTest.qWait(20)
            if window.grabWindow().pixelColor(sample).red()>200:
                break
        assert window.grabWindow().pixelColor(sample).red()>200
        media_images.delay=0.3
        green=QImage(320,240,QImage.Format_RGB888); green.fill(Qt.green)
        media.publish(green)
        QTest.qWait(40)
        assert window.grabWindow().pixelColor(sample).red()>200, "Video flashed black while the next frame loaded"
        for _ in range(100):
            QTest.qWait(20)
            time.sleep(0.01)
            if window.grabWindow().pixelColor(sample).green()>100:
                break
        assert window.grabWindow().pixelColor(sample).green()>100
        media_images.delay=0
        click("recipeVideoPlayPause")
        assert media.state["playing"]
        click("recipeVideoPlayPause")
        assert not media.state["playing"]
    screenshot("recipe-completed-video-compact")
    window.resize(1280,800)
    QTest.qWait(100)
    screenshot("recipe-completed-video")
    click("recipeVideoClose")
    assert not window.property("mediaPreviewOpen") and not media.state["active"]
    backend.changed.emit()
    QTest.qWait(50)
    assert not control("recipeVideoDialog").property("visible"), "Completion should only open once per run"
    # Runs without imaging finish without opening a stale recording.
    backend.data["run"].update(runId="ui-run-3",imaging=None,recording={})
    backend.changed.emit()
    QTest.qWait(50)
    assert not control("recipeVideoDialog").property("visible")
    backend.data.update(run=saved_run,status=saved_status)
    backend.changed.emit()
    window.setProperty("page",1)
    click("nav3")
    assert not control("stopButton").property("visible")
    screenshot("settings-instrument")
    click("serialRefreshButton")
    assert backend.actions[-1][0]=="serial_refresh"
    click("serialPortChoice")
    backend.data["hostSettings"]["serial"]["busy"]=True
    backend.changed.emit()
    QTest.qWait(30)
    click("serialPortOption1")
    backend.data["hostSettings"]["serial"]["busy"]=False
    backend.changed.emit()
    assert control("serialPortChoice").property("currentIndex")==0
    screenshot("settings-serial-port")
    click("settingsSection_drive")
    click("settingsItem_velocity")
    assert control("settingsPageTitle").property("text")=="Velocity"
    assert not control("settingsItem_connection").property("visible")
    assert control("configSaveButton").property("text")=="Save drive"
    assert control("configField_standstill_tolerance").property("value")=="5"
    assert control("configField_standstill_settle_ms").property("value")=="1000"
    click("configField_max_speed")
    assert not control("overlayStopButton").property("visible")
    click("numberKey1")
    click("numberKey4")
    click("numberKey0")
    click("numberKey0")
    click("numberApplyButton")
    assert control("configSaveButton").property("enabled")
    backend.data["status"]["velocityActual"]=500
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("configSaveButton").property("enabled")
    assert "Stop the motor" in control("configSaveHint").property("text")
    assert "500" in control("configSaveHint").property("text")
    backend.data["status"]["velocityActual"]=0
    backend.data["stopping"]=True
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("configSaveButton").property("enabled")
    assert "zero velocity" in control("configSaveHint").property("text")
    backend.data["stopping"]=False
    backend.data["status"]["busy"]=True
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("configSaveButton").property("enabled")
    assert "operation to finish" in control("configSaveHint").property("text")
    backend.data["status"]["busy"]=False
    backend.data["configWritable"]=False
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("configSaveButton").property("enabled")
    assert "storage is unavailable" in control("configSaveHint").property("text")
    backend.data["configWritable"]=True
    backend.changed.emit()
    QTest.qWait(30)
    assert control("configSaveButton").property("enabled")
    assert control("configField_max_speed").property("value")=="1400"
    screenshot("settings-drive-velocity")
    click("settingsItem_position")
    assert control("configField_min_position").property("visible")
    click("settingsItem_homing")
    assert control("configField_homing_method").property("visible")
    click("settingsSection_instrument")
    click("settingsItem_connection")
    assert control("serialPortChoice").property("currentIndex")==0
    click("configSaveButton")
    click("confirmationApplyButton")
    assert backend.actions[-1][0]=="save_config"
    assert backend.actions[-1][1]["config"]["max_speed"]==1400
    assert backend.actions[-1][1]["config"]["port"]=="/dev/serial/by-id/usb-ESP32-controller"
    assert backend.actions[-1][1]["config"]["homing_method"] is None
    backend.data["hostSettings"]["serial"]["ports"]=[]
    backend.data["hostSettings"]["serial"]["reason"]="No serial ports detected. Connect the controller and refresh."
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("serialPortChoice").property("enabled")
    assert backend.data["config"]["port"]=="/dev/serial/by-id/usb-ESP32-controller"
    click("settingsSection_camera")
    click("settingsItem_camera_frontend")
    assert control("settingsPageTitle").property("text")=="Frontend"
    assert camera.feature_mode=="none"
    recipe_number("cameraPreviewWidth", 1280)
    recipe_number("cameraPreviewHeight", 1280)
    click("cameraPreviewApply")
    assert camera.actions[-1]==("set_preview",dict(width=1280,height=1280))
    assert not control("cameraPreviewApply").property("enabled")
    recipe_number("cameraPreviewWidth", 999)
    click("cameraPreviewDiscard")
    assert control("cameraPreviewWidth").property("value")=="1280"
    screenshot("settings-camera-preview")
    click("settingsSection_instrument")
    click("settingsItem_notifications")
    assert control("settingsPageTitle").property("text")=="Notifications"
    assert control("notificationDurationField").property("value")=="3"
    click("notificationsButton")
    click("closeNotificationsButton")
    click("notificationSetting_showInfo")
    assert backend.actions[-1]==("notifications_save",dict(notifications=dict(showInfo=False)))
    backend.message.emit("Filtered information",False)
    QTest.qWait(40)
    assert not control("notificationToast").property("visible")
    assert any(item["message"]=="Filtered information" for item in saved_notifications())
    backend.message.emit("Error popup remains enabled",True)
    QTest.qWait(40)
    assert control("notificationToastText").property("text")=="Error popup remains enabled"
    click("notificationSetting_enabled")
    assert not control("notificationToast").property("visible")
    backend.message.emit("Disabled popup kept in history",True)
    QTest.qWait(40)
    assert not control("notificationToast").property("visible")
    assert any(item["message"]=="Disabled popup kept in history" for item in saved_notifications())
    click("notificationSetting_enabled")
    assert not control("notificationToast").property("visible")
    click("notificationSetting_showInfo")
    recipe_number("notificationDurationField",1)
    assert window.property("toastDuration")==1000
    click("notificationSetting_pauseOnHover")
    click("notificationTestButton")
    toast_text=control("notificationToastText")
    QTest.mouseMove(window,toast_text.mapToScene(QPointF(toast_text.width()/2,toast_text.height()/2)).toPoint())
    QTest.qWait(60)
    remaining=window.property("toastRemainingMs")
    QTest.qWait(250)
    assert abs(window.property("toastRemainingMs")-remaining)<50, "Hover must pause the countdown"
    screenshot("notification-settings-hover")
    QTest.mouseMove(window,QPointF(10,10).toPoint())
    QTest.qWait(1100)
    assert not control("notificationToast").property("visible")
    click("notificationDefaultsButton")
    assert window.property("toastDuration")==3000
    assert backend.data["hostSettings"]["notifications"]==NOTIFICATION_DEFAULTS
    screenshot("settings-notifications")
    click("settingsItem_software")
    assert control("settingsPageTitle").property("text")=="Software update"
    QTest.qWait(250)
    assert backend.actions[-1]==("software_update_check",{})
    assert control("softwareUpdateComparison").property("text")=="Update available"
    assert backend.remote_commit[:12] in control("softwareUpdateLatestCommit").property("text")
    screenshot("software-update-available")
    updates=backend.data["hostSettings"]["updates"]
    previous_installed=updates["installedCommit"]
    updates["installedCommit"]=backend.remote_commit
    backend.changed.emit()
    click("softwareUpdateRefreshButton")
    assert control("softwareUpdateComparison").property("text")=="Up to date"
    screenshot("software-update-current")
    updates["installedCommit"]=""
    backend.changed.emit()
    click("softwareUpdateRefreshButton")
    assert control("softwareUpdateComparison").property("text")=="Installed version unknown"
    updates["installedCommit"]=previous_installed
    backend.data["status"]["velocityActual"]=100
    backend.changed.emit()
    click("softwareUpdateRefreshButton")
    assert backend.actions[-1]==("software_update_check",{})
    assert not control("softwareUpdateButton").property("enabled")
    for speed in (-3, 3):
        backend.data["status"]["velocityActual"]=speed
        backend.changed.emit()
        QTest.qWait(30)
        assert control("softwareUpdateButton").property("enabled")
        assert not control("softwareUpdateMotionHint").property("visible")
    backend.data["standstill"]["settled"]=False
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("softwareUpdateButton").property("enabled")
    assert "Waiting for velocity" in control("softwareUpdateMotionHint").property("text")
    backend.data["standstill"]["settled"]=True
    backend.data["status"]["velocityActual"]=0
    backend.changed.emit()
    QTest.qWait(30)
    before_update=len(backend.actions)
    click("softwareUpdateButton")
    assert len(backend.actions)==before_update, "Update must wait for confirmation"
    assert control("confirmationApplyButton").property("text")=="Install update"
    click("confirmationApplyButton")
    assert backend.actions[-1]==("software_update",{})
    backend.data["status"]["velocityActual"]=100
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("softwareUpdateButton").property("enabled")
    backend.data["status"]["velocityActual"]=0
    backend.data["hostSettings"]["updates"].update(busy=True,phase="running",message="Downloading latest source from GitHub…")
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("softwareUpdateButton").property("enabled")
    assert not window.property("ready")
    screenshot("settings-software-update")
    backend.data["hostSettings"]["updates"].update(busy=False,phase="completed",message="Update installed; RCOM restarted successfully.")
    backend.changed.emit()
    QTest.qWait(30)
    click("softwareUpdateRefreshButton")
    assert backend.actions[-1]==("software_update_check",{})
    click("settingsItem_firmware")
    assert control("settingsPageTitle").property("text")=="Module firmware"
    before_prepare=len(backend.actions)
    click("firmwarePrepareButton")
    assert len(backend.actions)==before_prepare
    click("confirmationApplyButton")
    assert backend.actions[-1]==("firmware_prepare",dict(physicalStopped=True))
    firmware=backend.data["hostSettings"]["firmware"]
    firmware.update(active=True,busy=True,serialPaused=False,phase="preparing")
    backend.changed.emit()
    QTest.qWait(30)
    click("firmwareCancelButton")
    assert backend.actions[-1]==("firmware_cancel",{})
    firmware.update(phase="cancelling")
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("firmwareCancelButton").property("enabled")
    firmware.update(active=True,busy=False,serialPaused=True,phase="bootloader",commit="a"*40,message="Firmware ready. Put the RCOM module into bootloader mode.")
    backend.changed.emit()
    QTest.qWait(30)
    assert not window.property("ready")
    assert not control("stopButton").property("enabled")
    assert "Release RST first" in control("firmwareBootInstructions").property("text")
    assert not control("firmwareFlashButton").property("enabled")
    assert not control("firmwareCancelButton").property("visible")
    screenshot("settings-firmware-bootloader")
    click("firmwarePortsButton")
    assert backend.actions[-1]==("firmware_ports",{})
    firmware["ports"]=[dict(id="module-1",device="/dev/ttyACM0",label="ESP32-S3 · /dev/ttyACM0")]
    backend.changed.emit()
    QTest.qWait(30)
    assert control("firmwarePortChoice").property("currentIndex")==-1
    click("firmwarePortChoice")
    click("firmwarePortOption0")
    before_flash=len(backend.actions)
    click("firmwareFlashButton")
    assert len(backend.actions)==before_flash
    click("confirmationApplyButton")
    assert backend.actions[-1]==("firmware_flash",dict(portId="module-1"))
    firmware.update(phase="flashing",busy=True,message="Flashing firmware…")
    backend.changed.emit()
    QTest.qWait(30)
    assert not control("firmwareExitButton").property("enabled")
    firmware.update(phase="reset",busy=False,ports=[],message="Firmware upload succeeded.")
    backend.changed.emit()
    QTest.qWait(30)
    click("firmwareReconnectButton")
    assert backend.actions[-1]==("firmware_reconnect",{})
    firmware.update(active=False,phase="completed",serialPaused=False,message="Firmware uploaded and module reconnected. Recover the connection before motion.")
    backend.changed.emit()
    QTest.qWait(30)
    click("settingsSection_network")
    screenshot("settings-network")
    click("wifiScanButton")
    assert backend.actions[-1]==("network_scan",dict(interface="wlan0"))
    click("wifiNetwork_0")
    click("wifiPasswordField")
    keyboard=control("settingsKeyboard")
    assert keyboard.property("visible")
    keyboard.setProperty("value"," spaced secret! ")
    click("settingsTextDoneButton")
    assert keyboard.property("value")==""
    # Rescanning can replace the strongest BSSID without losing the selected SSID.
    backend.data["hostSettings"]["network"]["networks"][0].update(bssid="AA:BB:CC:DD:EE:09",strength=96)
    backend.changed.emit()
    QTest.qWait(30)
    click("wifiConnectButton")
    assert backend.actions[-1]==("network_connect",dict(interface="wlan0",bssid="AA:BB:CC:DD:EE:09",password=" spaced secret! "))
    click("wifiDisconnectButton")
    assert backend.actions[-1][0]=="network_disconnect"
    click("settingsItem_network_status")
    assert control("settingsPageTitle").property("text")=="Connection status"
    click("networkStatusRefreshButton")
    assert backend.actions[-1][0]=="settings_refresh"
    screenshot("settings-network-status")
    click("settingsSection_display")
    screenshot("settings-display")
    control("displayBrightness0").setProperty("value",65)
    click("displayApply0")
    assert backend.actions[-1]==("display_save",dict(display=dict(id="test",brightness=65)))
    click("settingsItem_idle")
    click("displayDim60")
    assert backend.actions[-1]==("display_save",dict(display=dict(idleDimSeconds=60)))
    window.setProperty("dimmed",True)
    QTest.qWait(30)
    assert not control("overlayStopButton").property("visible")
    click("idleWakeArea")
    assert not window.property("dimmed")
    click("nav0")
    window.setProperty("dimmed",True)
    QTest.qWait(30)
    assert control("overlayStopButton").property("visible")
    before_stop=len(backend.actions)
    click("overlayStopButton")
    assert len(backend.actions)==before_stop+1
    assert backend.actions[-1][0]=="stop"
    assert not window.property("dimmed")
    click("nav3")
    click("settingsSection_sessions")
    assert control("settingsPageTitle").property("text")=="Current"
    assert control("sessionEntries").property("count")==1
    click("sessionModuleFilter")
    click("sessionModuleFilterOption2")
    assert backend.actions[-1][1]["module"]=="camera"
    click("sessionLevelFilter")
    click("sessionLevelFilterOption3")
    assert backend.actions[-1][1]["level"]=="error"
    screenshot("settings-sessions-current")
    click("sessionExportButton")
    assert backend.actions[-1]==("sessions_export",dict(sessionId="boot-current",device="/dev/sda1",uuid="test-usb"))
    click("settingsItem_history")
    assert control("sessionHistoryList").property("count")==1
    assert control("sessionHistoryPane").width()==190
    assert control("sessionUsbChoice").property("currentText")=="Lab USB"
    assert backend.actions[-1][1]["sessionId"]=="boot-old"
    click("sessionExportButton")
    assert backend.actions[-1][1]["sessionId"]=="boot-old"
    screenshot("settings-sessions-history")
    click("settingsItem_health")
    assert control("activityHealthPanel").property("visible")
    assert not control("activityEventsPanel").property("visible")
    click("readFaultMemoryButton")
    assert backend.actions[-1][0]=="read_errors"
    assert control("settingsPageTitle").property("text")=="Health"
    screenshot("settings-sessions-health")
    click("nav2")
    assert window.property("page")==2
    assert not control("stopButton").property("visible")
    click("storageCategory_images")
    screenshot("settings-storage")
    click("storageEntry_local_0")
    assert backend.actions[-1]==("storage_browse",dict(side="local",path="Run 1"))
    click("storageUp_local")
    assert backend.actions[-1]==("storage_browse",dict(side="local",path=""))
    click("storageEntry_local_1")
    click("storagePreview_local")
    preview_view=control("storageMediaPreview")
    assert preview_view.property("visible")
    assert preview_view.width()==window.width() and preview_view.height()==window.height()
    for _ in range(100):
        if control("storagePreviewImage").property("paintedWidth")>0:
            break
        QTest.qWait(20)
    assert control("storagePreviewImage").property("paintedWidth")>0
    assert not media.state["error"]
    click("storagePreviewZoomIn")
    assert preview_view.property("zoom")>1
    screenshot("storage-image-preview")
    click("storagePreviewFit")
    assert preview_view.property("zoom")==1
    click("storagePreviewClose")
    assert not window.property("mediaPreviewOpen")
    click("storageCopy_local")
    assert backend.actions[-1]==("storage_transfer",dict(direction="export",mode="copy",names=["capture.png"],context=dict(category="images",local="",usb="",device="/dev/sda1",uuid="test-usb")))
    click("storageEntry_usb_0")
    click("storageMove_usb")
    click("confirmationApplyButton")
    assert backend.actions[-1][0]=="storage_transfer"
    assert backend.actions[-1][1]["direction"]=="import"
    assert backend.actions[-1][1]["mode"]=="move"
    click("storageFolder_local")
    keyboard.setProperty("value","New run")
    click("settingsTextDoneButton")
    assert backend.actions[-1]==("storage_mkdir",dict(side="local",name="New run"))
    click("storageDiagnosticsButton")
    assert backend.actions[-1][0]=="storage_diagnostics"
    click("storageMountButton")
    assert backend.actions[-1]==("storage_unmount",dict(device="/dev/sda1"))
    assert control("storageFiles_usb").property("count")==0
    assert control("storageEmpty_usb").property("text")=="Select and mount a USB volume"
    click("storageMountButton")
    assert backend.actions[-1]==("storage_mount",dict(device="/dev/sda1"))
    assert control("storageFiles_usb").property("count")==1
    assert not control("storageEmpty_usb").property("visible")
    usb=backend.data["hostSettings"]["storage"]["usb"]
    saved_usb=dict(usb)
    usb.update(path="",entries=[],error="USB mount is not visible to the control service.")
    backend.changed.emit()
    QTest.qWait(100)
    assert control("storageFiles_usb").property("count")==0
    assert control("storageEmpty_usb").property("text")==usb["error"]
    assert not control("storageCopy_local").property("enabled")
    usb.clear()
    usb.update(saved_usb)
    backend.changed.emit()
    QTest.qWait(100)
    if backend.preview_mp4.exists():
        click("storageCategory_videos")
        click("storageEntry_local_1")
        click("storagePreview_local")
        for _ in range(200):
            if media.state["frameSource"] or media.state["error"]:
                break
            QTest.qWait(20)
        assert media.state["frameSource"] and not media.state["error"], media.state
        assert not media.state["playing"]
        click("storagePreviewPlayPause")
        assert media.state["playing"]
        for _ in range(100):
            if media.state["position"]>0.1:
                break
            QTest.qWait(20)
        click("storagePreviewPlayPause")
        assert not media.state["playing"]
        slider=control("storagePreviewSeek")
        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,slider.mapToScene(QPointF(slider.width()*0.6,slider.height()/2)).toPoint())
        QTest.qWait(100)
        assert media.state["position"]>0.7, media.state
        screenshot("storage-video-preview")
        window.resize(1024,600)
        screenshot("storage-video-preview-compact")
        assert control("storagePreviewClose").mapToScene(QPointF(control("storagePreviewClose").width(),0)).x()<=window.width()
        click("storagePreviewClose")
        assert media.process is None
    window.resize(1024,600)
    click("storageEntry_usb_0")
    click("storagePreview_usb")
    assert preview_view.property("visible")
    screenshot("storage-image-preview-compact")
    usb.update(path="",entries=[],error="USB volume removed")
    backend.changed.emit()
    QTest.qWait(100)
    assert not preview_view.property("visible")
    assert not window.property("mediaPreviewOpen")
    usb.clear()
    usb.update(saved_usb)
    backend.changed.emit()
    QTest.qWait(30)
    window.resize(1024,600)
    click("nav3")
    click("settingsSection_instrument")
    for category in ("connection","notifications","software","firmware"):
        click("settingsItem_"+category)
        screenshot("settings-compact-"+category)
    click("settingsSection_drive")
    for category in ("velocity","position","homing"):
        click("settingsItem_"+category)
        screenshot("settings-compact-"+category)
    click("settingsSection_network")
    click("settingsItem_wifi")
    screenshot("settings-compact-network")
    click("settingsSection_display")
    for category in ("brightness","idle","screen"):
        click("settingsItem_"+category)
        screenshot("settings-compact-"+category)
    assert control("displayResolution").property("visible")
    click("settingsSection_sessions")
    for category in ("current","history","health"):
        click("settingsItem_"+category)
        screenshot("settings-compact-"+category)
        if category!="health":
            assert control("sessionUsbChoice").property("currentIndex")>=0
            assert control("sessionUsbChoice").property("currentText")
    click("nav2")
    screenshot("storage-compact")
    nav_settings=control("nav3")
    assert nav_settings.mapToScene(QPointF(0,nav_settings.height())).y() < control("notificationsButton").mapToScene(QPointF(0,0)).y()
    click("nav0")
    window.resize(1024,600)
    QTest.qWait(100)
    assert control("forwardButton").property("visible")
    assert control("forwardButton").mapToScene(QPointF(0,54)).y() < 600
    screenshot("compact")
    click("nav1")
    click("newRecipeButton")
    add_recipe_step("position")
    recipe_number("recipeStep_position_velocity1", 250)
    assert editor.width()==window.width() and editor.height()==window.height()
    screenshot("recipe-editor-compact")
    for field in ("recipeStep_position_velocity1", "recipeStep_acceleration1", "recipeStep_deceleration1"):
        item=control(field)
        assert item.width()>=150, (field, item.width())
        assert item.mapToScene(QPointF(item.width(),0)).x()<=window.width(), field
    click("recipeOptionsButton")
    click("recipeImagingOption")
    QTest.qWait(50)
    assert control("recipeImagingPanel").property("visible")
    assert 136<=control("recipeImagingPanel").mapToScene(QPointF(0,0)).y()<200
    screenshot("recipe-editor-imaging-compact")
    assert control("recipeImagingExposure").mapToScene(QPointF(control("recipeImagingExposure").width(),0)).x()<=window.width()
    click("cancelRecipeButton")
    screenshot("recipes-compact-imaging-details")
    click("nav3")
    click("settingsSection_camera")
    for category in ("camera_connection","camera_frontend","camera_basic","camera_profiles","camera_advanced"):
        click("settingsItem_"+category)
        screenshot("settings-compact-"+category)
        if category=="camera_basic":
            assert camera.feature_mode=="basic"
            assert control("cameraFeatureList").property("count")==11
        elif category!="camera_advanced":
            assert camera.feature_mode=="none"
    assert not camera.parameters_requested
    assert control("cameraFeatureList").property("count")==0
    click("cameraRequestParameters")
    assert camera.actions[-1][0]=="request_parameters"
    assert control("cameraParameterClasses").property("count")==2
    click("cameraClass_Trigger")
    assert control("cameraFeatureList").property("count")==4
    screenshot("settings-compact-camera-advanced-requested")
    assert control("cameraFeatureList").property("count")>0
    click("nav0")
    click("nav3")
    shutdown=control("shutdownButton")
    assert shutdown.mapToScene(QPointF(0,shutdown.height())).y()<=window.height()-10
    assert shutdown.mapToScene(QPointF(0,0)).y()>window.height()-100
    click("shutdownButton")
    assert window.property("confirmTitle")=="Shut down the Pi?"
    click("confirmationApplyButton")
    assert backend.actions[-1]==("system_shutdown",dict(offlineStopConfirmed=False))
    backend.data["online"]=False
    backend.changed.emit()
    QTest.qWait(30)
    click("shutdownButton")
    assert "physically stopped" in window.property("confirmText")
    click("confirmationApplyButton")
    assert backend.actions[-1]==("system_shutdown",dict(offlineStopConfirmed=True))
    backend.data["online"]=True
    backend.data["hostSettings"]["power"]["busy"]=True
    backend.changed.emit()
    QTest.qWait(30)
    assert not shutdown.property("enabled")
    backend.data["hostSettings"]["power"]["busy"]=False
    backend.changed.emit()
    screenshot("settings-shutdown-compact")
    window.resize(1280,800)
    QTest.qWait(100)
    assert shutdown.mapToScene(QPointF(0,shutdown.height())).y()<=window.height()-10
    screenshot("settings-shutdown")
    click("nav0")
    def capture_interface():
        before=len(backend.actions)
        click("screenshotButton")
        QTest.qWait(200)
        assert backend.actions[before:]==[("storage_screenshot",backend.actions[-1][1])]
        name=backend.actions[-1][1]["name"]
        captured=QImage(str(backend.screenshot_images/name))
        assert not captured.isNull()
        assert captured.width()==window.width() and captured.height()==window.height()
        assert not list(Path(backend.data["hostSettings"]["storage"]["screenshotInbox"]).glob("*.png"))
        assert not window.property("screenshotPending")
        return captured
    saved_names=[]
    for width,height in ((1280,800),(1024,600)):
        window.resize(width,height)
        QTest.qWait(100)
        captured=capture_interface()
        saved_names.append(backend.actions[-1][1]["name"])
        button=control("screenshotButton")
        pos=button.mapToScene(QPointF(0,0)).toPoint()
        assert captured.copy(pos.x(),pos.y(),48,48)!=window.grabWindow().copy(pos.x(),pos.y(),48,48), "Screenshot must exclude its floating button"
    assert len(set(saved_names))==2
    click("manualTargetField")
    button=control("screenshotButton")
    stop=control("overlayStopButton")
    assert button.mapToScene(QPointF(button.width(),0)).x()<stop.mapToScene(QPointF(0,0)).x()
    capture_interface()
    assert control("numberPad").property("visible")
    click("numberApplyButton")
    click("nav1")
    click("newRecipeButton")
    assert control("screenshotButton").mapToScene(QPointF(0,48)).y()<control("saveRecipeButton").mapToScene(QPointF(0,0)).y()
    capture_interface()
    click("cancelRecipeButton")
    click("nav0")
    backend.connected=False
    backend.data={}
    backend.changed.emit()
    QTest.qWait(100)
    assert not control("forwardButton").property("enabled")
    assert not control("stopButton").property("enabled")
    assert not control("screenshotButton").property("enabled")
    assert control("connectionLabel").property("text")=="Offline"
    screenshot("offline")
    click("notificationsButton")
    screenshot("notifications-offline")
    click("closeNotificationsButton")
    assert not warnings, f"QML warnings: {warnings}"
    print("QML smoke passed: motion, recipes, Instrument/Network/Display/Storage controls, folder navigation, USB mount/unmount, copy/move, diagnostics, stop while dimmed, offline gating, 1280×800 and 1024×600 renders")
    media.shutdown()
    del engine
    backend.media_files.cleanup()
    return 0


if __name__=="__main__":
    sys.exit(main())
