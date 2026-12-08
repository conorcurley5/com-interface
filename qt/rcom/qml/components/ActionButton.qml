import QtQuick
import QtQuick.Controls

Button {
    id: root
    property bool primary: false
    property bool destructive: false
    implicitHeight: 54
    implicitWidth: Math.max(110, label.implicitWidth + 36)
    padding: 16
    font.pixelSize: 17
    font.weight: Font.Medium
    opacity: enabled ? 1 : 0.35
    contentItem: Text {
        id: label
        text: root.text
        font: root.font
        color: root.primary ? Theme.ink : root.destructive ? Theme.danger : Theme.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        radius: 9
        color: root.down ? (root.primary ? Theme.accentPressed : Theme.pressed) : root.primary ? Theme.accent : Theme.raised
        border.width: root.activeFocus ? 2 : root.destructive ? 1 : 0
        border.color: root.activeFocus ? Theme.accent : "#734747"
    }
    Accessible.name: text
}
