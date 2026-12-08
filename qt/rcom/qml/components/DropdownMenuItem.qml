import QtQuick
import QtQuick.Controls

MenuItem {
    id: root
    implicitWidth: 170
    implicitHeight: 52
    padding: 12
    font.pixelSize: 15
    contentItem: Text {
        text: root.text
        font: root.font
        color: root.enabled ? Theme.text : Theme.muted
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle { radius: 6; color: root.down ? Theme.pressed : root.highlighted || root.hovered ? Theme.accentSurface : "transparent" }
}
