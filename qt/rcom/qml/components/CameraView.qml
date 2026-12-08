import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    required property var control
    property bool expanded: false
    signal toggleExpanded()
    implicitWidth: 280
    implicitHeight: cameraFooter.implicitHeight+80
    readonly property var state: control.cameraState
    Rectangle {
        id: cameraFrame
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.bottom: cameraFooter.top
        anchors.bottomMargin: 10
        color: "#080b0e"; radius: 8; clip: true
        Image {
            objectName: "cameraPreviewImage"
            anchors.fill: parent; anchors.margins: 2
            source: root.visible ? cameraBackend.frameSource : ""
            cache: false; asynchronous: true; retainWhileLoading: true
            fillMode: Image.PreserveAspectFit
            visible: source.toString().length>0
        }
        Text {
            anchors.centerIn: parent; width: parent.width-32
            visible: cameraBackend.frameSource.length===0
            text: !root.state.serviceConnected ? "Camera service offline\nSee Settings → Camera" : root.state.status || "Waiting for camera"
            color: Theme.muted; font.pixelSize: 16; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        }
        Text { anchors.top: parent.top; anchors.left: parent.left; anchors.margins: 10; text: root.state.simulated ? "SIMULATED CAMERA" : ""; color: Theme.amber; font.pixelSize: 12; font.weight: Font.Bold }
        RowLayout {
            anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 12
            spacing: 8
            ActionButton {
                id: snapshotButton
                objectName: "cameraSnapshotButton"
                implicitWidth: 48; implicitHeight: 48; padding: 12
                Accessible.name: "Take snapshot"
                ToolTip.visible: hovered
                ToolTip.text: snapshotButton.Accessible.name
                contentItem: NavIcon { name: "camera"; color: Theme.text }
                enabled: Boolean(root.state.connected) && root.state.frameAge!==null && root.state.frameAge!==undefined && !root.state.busy
                onClicked: root.control.cameraSend("snapshot")
            }
            ActionButton {
                id: enlargeButton
                objectName: root.expanded ? "cameraReduceButton" : "cameraEnlargeButton"
                implicitWidth: 48; implicitHeight: 48; padding: 12
                Accessible.name: root.expanded ? "Reduce camera" : "Enlarge camera"
                ToolTip.visible: hovered
                ToolTip.text: enlargeButton.Accessible.name
                contentItem: NavIcon { name: root.expanded ? "minimize" : "maximize"; color: Theme.text }
                onClicked: root.toggleExpanded()
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom; width: parent.width; height: staleLabel.implicitHeight+12
            color: "#cc10151c"; visible: Number(root.state.frameAge)>1 && cameraBackend.frameSource.length>0
            Text { id: staleLabel; anchors.centerIn: parent; text: "Last image · "+root.state.frameAge+" s ago"; color: Theme.amber; font.pixelSize: 13 }
        }
    }
    ColumnLayout {
        id: cameraFooter
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        spacing: 10
        Text {
            Layout.fillWidth: true; color: Theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap
            text: (root.state.status || "Camera offline")+" · "+(root.state.fps || 0)+" acquired FPS · "+Math.round(cameraBackend.displayFps)+" preview FPS"
        }
    }
}
