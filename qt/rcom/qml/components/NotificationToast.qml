import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    objectName: "notificationToast"
    required property var control
    property var entry: control.currentToast || ({message:"",level:"info"})
    property color tone: entry.level==="error" ? Theme.danger : entry.level==="warning" ? Theme.amber : Theme.accent
    parent: Overlay.overlay
    z: 800
    width: Math.min(460,control.width-140)
    height: body.implicitHeight+32
    x: control.width-width-24
    y: Math.max(16,control.height-height-96)
    visible: control.currentToast!==null
    padding: 16; modal: false; dim: false; focus: false
    closePolicy: Popup.NoAutoClose
    background: Rectangle { color: Theme.surface; radius: 12; border.color: root.tone; border.width: 1 }
    ColumnLayout {
        id: body; width: parent.width; spacing: 10
        RowLayout {
            Layout.fillWidth: true; spacing: 12
            NavIcon { name: "bell"; color: root.tone; Layout.preferredWidth: 24; Layout.preferredHeight: 24; Layout.alignment: Qt.AlignTop; Layout.topMargin: 2 }
            Text { objectName: "notificationToastText"; text: root.entry.message; color: Theme.text; font.pixelSize: 15; wrapMode: Text.WordWrap; maximumLineCount: 4; elide: Text.ElideRight; Layout.fillWidth: true }
            ActionButton { objectName: "dismissToastButton"; text: "×"; implicitWidth: 32; implicitHeight: 32; padding: 0; Layout.alignment: Qt.AlignTop; onClicked: root.control.dismissToast() }
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            ActionButton { objectName: "viewToastButton"; text: "View notifications"; implicitHeight: 34; padding: 8; font.pixelSize: 12; onClicked: root.control.openNotifications() }
        }
    }
}
