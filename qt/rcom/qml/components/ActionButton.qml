import QtQuick
import QtQuick.Controls

Button {
    id: root
    property bool primary: false
    property bool destructive: false
    property string iconName: ""
    property string accessibleName: text
    implicitHeight: 54
    implicitWidth: !text && iconName ? 54 : Math.max(110, contentItem.implicitWidth + 36)
    padding: 16
    font.pixelSize: 17
    font.weight: Font.Medium
    opacity: enabled ? 1 : 0.35
    contentItem: Item {
        implicitWidth: label.implicitWidth+(root.iconName ? 22+(root.text ? 8 : 0) : 0)
        implicitHeight: Math.max(label.implicitHeight,root.iconName ? 22 : 0)
        Row {
            anchors.centerIn: parent; spacing: 8
            NavIcon { visible: Boolean(root.iconName); name: root.iconName; width: 22; height: 22; anchors.verticalCenter: parent.verticalCenter; color: root.primary ? Theme.ink : root.destructive ? Theme.danger : Theme.text }
            Text {
                id: label
                visible: Boolean(root.text)
                text: root.text
                width: Math.min(implicitWidth,Math.max(0,root.availableWidth-(root.iconName ? 30 : 0)))
                font: root.font
                color: root.primary ? Theme.ink : root.destructive ? Theme.danger : Theme.text
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
        }
    }
    background: Rectangle {
        radius: 9
        color: root.down ? (root.primary ? Theme.accentPressed : Theme.pressed) : root.primary ? Theme.accent : Theme.raised
        border.width: root.activeFocus ? 2 : root.destructive ? 1 : 0
        border.color: root.activeFocus ? Theme.accent : "#734747"
    }
    Accessible.name: accessibleName
}
