import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    required property var control
    property bool fullscreen: false
    signal enlarge()
    property bool canEnlarge: true
    implicitWidth: 280
    implicitHeight: cameraFooter.implicitHeight+80
    readonly property var state: control.cameraState
    Rectangle {
        id: cameraFrame
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.bottom: root.fullscreen ? parent.bottom : cameraFooter.top
        anchors.bottomMargin: root.fullscreen ? 0 : 10
        color: "#080b0e"; radius: root.fullscreen ? 0 : 8; clip: true
        Image {
            objectName: root.fullscreen ? "cameraFullscreenPreviewImage" : "cameraPreviewImage"
            anchors.fill: parent; anchors.margins: root.fullscreen ? 0 : 2
            source: root.visible ? cameraBackend.frameSource : ""
            cache: false; asynchronous: true; retainWhileLoading: true
            fillMode: root.fullscreen ? Image.PreserveAspectCrop : Image.PreserveAspectFit
            visible: source.toString().length>0
        }
        Text {
            anchors.centerIn: parent; width: parent.width-32
            visible: cameraBackend.frameSource.length===0
            text: !root.state.serviceConnected ? "Camera service offline\nSee Settings → Camera" : root.state.status || "Waiting for camera"
            color: Theme.muted; font.pixelSize: 16; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        }
        Text { anchors.top: parent.top; anchors.left: parent.left; anchors.margins: 10; text: root.state.simulated ? "SIMULATED CAMERA" : ""; color: Theme.amber; font.pixelSize: 12; font.weight: Font.Bold }
        ActionButton {
            id: fullscreenButton
            objectName: root.fullscreen ? "cameraExitFullscreenButton" : "cameraFullscreenButton"
            anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 12
            implicitWidth: 48; implicitHeight: 48; padding: 12
            Accessible.name: root.fullscreen ? "Exit camera fullscreen" : "Fullscreen camera"
            ToolTip.visible: hovered
            ToolTip.text: fullscreenButton.Accessible.name
            contentItem: NavIcon { name: root.fullscreen ? "minimize" : "maximize"; color: Theme.text }
            onClicked: {root.control.wakeDisplay();root.control.cameraFullscreen=!root.fullscreen}
        }
        Rectangle {
            anchors.bottom: parent.bottom; width: parent.width; height: staleLabel.implicitHeight+12
            anchors.bottomMargin: root.fullscreen ? cameraFooter.implicitHeight+24 : 0
            color: "#cc10151c"; visible: Number(root.state.frameAge)>1 && cameraBackend.frameSource.length>0
            Text { id: staleLabel; anchors.centerIn: parent; text: "Last image · "+root.state.frameAge+" s ago"; color: Theme.amber; font.pixelSize: 13 }
        }
    }
    ColumnLayout {
        id: cameraFooter
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.margins: root.fullscreen ? 12 : 0
        spacing: 10
        Text {
            visible: !root.fullscreen
            Layout.fillWidth: true; color: Theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap
            text: (root.state.status || "Camera offline")+" · "+(root.state.fps || 0)+" acquired FPS · "+Math.round(cameraBackend.displayFps)+" preview FPS"
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            ActionButton { objectName: root.fullscreen ? "cameraFullscreenAcquireButton" : "cameraAcquireButton"; text: root.state.acquiring ? "Stop camera" : "Start camera"; Layout.fillWidth: true; implicitWidth: 90; implicitHeight: 46; enabled: Boolean(root.state.connected) && !root.state.busy; onClicked: control.cameraSend(root.state.acquiring ? "stop" : "start") }
            ActionButton { objectName: root.fullscreen ? "cameraFullscreenSnapshotButton" : "cameraSnapshotButton"; text: "Snapshot"; Layout.fillWidth: true; implicitWidth: 80; implicitHeight: 46; enabled: Boolean(root.state.connected) && root.state.frameAge!==null && root.state.frameAge!==undefined && !root.state.busy; onClicked: control.cameraSend("snapshot") }
            ActionButton { objectName: root.fullscreen ? "cameraFullscreenEnlargeButton" : "cameraEnlargeButton"; text: "Enlarge"; visible: root.canEnlarge && !root.fullscreen; implicitWidth: 80; implicitHeight: 46; onClicked: root.enlarge() }
            ActionButton { objectName: root.fullscreen ? "cameraFullscreenStopButton" : "cameraPanelStopButton"; text: "■  Stop motion"; destructive: true; visible: root.fullscreen; implicitWidth: 180; implicitHeight: 46; enabled: root.control.canStop; onClicked: root.control.stopMotion() }
        }
    }
}
