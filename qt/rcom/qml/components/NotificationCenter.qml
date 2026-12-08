import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    objectName: "notificationCenter"
    required property var control
    property real sidebarWidth: 94
    parent: Overlay.overlay
    width: Math.min(500,control.width-sidebarWidth-28)
    height: Math.min(560,control.height-32)
    x: sidebarWidth+12; y: control.height-height-16
    padding: 20; modal: false; dim: false
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onOpened: { control.unreadNotifications=0; control.hideToasts() }
    background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 14 }
    ColumnLayout {
        anchors.fill: parent; spacing: 14
        RowLayout {
            Layout.fillWidth: true
            Text { text: "Notifications"; color: Theme.text; font.pixelSize: 23; font.weight: Font.Medium; Layout.fillWidth: true }
            ActionButton { text: "Clear"; implicitWidth: 72; implicitHeight: 42; padding: 8; enabled: root.control.notifications.length>0; onClicked: { root.control.notifications=[]; root.control.unreadNotifications=0 } }
            ActionButton { objectName: "closeNotificationsButton"; text: "×"; implicitWidth: 42; implicitHeight: 42; padding: 0; onClicked: root.close() }
        }
        Rectangle {
            Layout.fillWidth: true; implicitHeight: attentionBody.implicitHeight+24; radius: 9
            visible: Boolean(root.control.attentionText); color: Theme.accentSurface
            ColumnLayout {
                id: attentionBody; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 12; y: 12; spacing: 10
                Text { text: root.control.attentionText; color: root.control.data.error ? Theme.danger : Theme.text; wrapMode: Text.WordWrap; font.pixelSize: 14; Layout.fillWidth: true }
                ActionButton { text: "Recover connection"; visible: root.control.available && Boolean(root.control.data.recoveryRequired) && !root.control.status.fault; enabled: root.control.idle; implicitHeight: 44; onClicked: root.control.send("recover") }
            }
        }
        Text { text: "Messages and recent activity"; color: Theme.muted; font.pixelSize: 12 }
        ListView {
            id: messages; Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
            model: root.control.notificationItems
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                id: row
                required property var modelData
                width: ListView.view.width; height: details.implicitHeight+24; radius: 8; color: Theme.inset
                ColumnLayout {
                    id: details; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 12; y: 12; spacing: 5
                    Text { text: row.modelData.message; color: row.modelData.level==="error" ? Theme.danger : row.modelData.level==="warning" ? Theme.amber : Theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    Text { text: row.modelData.time; color: Theme.muted; font.pixelSize: 11 }
                }
            }
            Text { visible: messages.count===0; anchors.centerIn: parent; text: "No notifications"; color: Theme.muted; font.pixelSize: 14 }
        }
    }
}
