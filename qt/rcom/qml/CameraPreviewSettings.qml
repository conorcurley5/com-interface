import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    readonly property var state: control.cameraState
    readonly property bool working: !state.serviceConnected || Boolean(state.busy)
    readonly property int savedWidth: state.previewWidth || 640
    readonly property int savedHeight: state.previewHeight || 400
    readonly property int limit: state.previewMaxDimension || 4096
    property int draftWidth: savedWidth
    property int draftHeight: savedHeight
    readonly property bool dirty: draftWidth!==savedWidth || draftHeight!==savedHeight
    onSavedWidthChanged: draftWidth=savedWidth
    onSavedHeightChanged: draftHeight=savedHeight

    ColumnLayout {
        anchors.fill: parent; anchors.margins: 20; spacing: 16
        Text { text: "Camera preview resolution"; color: Theme.text; font.pixelSize: 20 }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            text: "Set the maximum preview width and height in pixels. The image keeps the camera’s aspect ratio and fits inside these bounds without upscaling. For a square preview, use equal values."
            color: Theme.muted; font.pixelSize: 15
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 16
            Text { text: "Maximum width"; color: Theme.text; font.pixelSize: 15; Layout.preferredWidth: 180 }
            TouchField {
                objectName: "cameraPreviewWidth"; Layout.fillWidth: true; implicitHeight: 52
                value: String(root.draftWidth); unit: "px"; enabled: !root.working
                onClicked: control.number("Preview width",root.draftWidth,1,root.limit,true,function(value){root.draftWidth=value})
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 16
            Text { text: "Maximum height"; color: Theme.text; font.pixelSize: 15; Layout.preferredWidth: 180 }
            TouchField {
                objectName: "cameraPreviewHeight"; Layout.fillWidth: true; implicitHeight: 52
                value: String(root.draftHeight); unit: "px"; enabled: !root.working
                onClicked: control.number("Preview height",root.draftHeight,1,root.limit,true,function(value){root.draftHeight=value})
            }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.WordWrap
            text: "Choose any whole number from 1 to "+root.limit+". Larger previews use more processing and memory. Sensor resolution and saved full-resolution snapshots are unchanged. Changes apply to the next image without restarting acquisition and are retained after restart."
            color: Theme.muted; font.pixelSize: 13
        }
        Text { Layout.fillWidth: true; visible: Boolean(root.state.error); text: root.state.error || ""; color: Theme.danger; wrapMode: Text.WordWrap; font.pixelSize: 14 }
        Item { Layout.fillHeight: true }
        RowLayout {
            Layout.fillWidth: true; spacing: 12
            Text { Layout.fillWidth: true; text: root.dirty ? "Unsaved changes" : "Preview bounds: "+root.savedWidth+" × "+root.savedHeight+" px"; color: root.dirty ? Theme.amber : Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap }
            ActionButton { objectName: "cameraPreviewDiscard"; text: "Discard"; enabled: root.dirty && !root.working; onClicked: {root.draftWidth=root.savedWidth;root.draftHeight=root.savedHeight} }
            ActionButton {
                objectName: "cameraPreviewApply"; text: "Save preview"; primary: true; enabled: root.dirty && !root.working
                onClicked: control.cameraSend("set_preview",{width:root.draftWidth,height:root.draftHeight})
            }
        }
    }
}
