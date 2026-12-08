import QtQuick
import QtQuick.Controls

Button {
    id: root
    property string value: "0"
    property string unit: ""
    property int valuePixelSize: 27
    implicitHeight: 66
    implicitWidth: 200
    padding: 14
    opacity: enabled ? 1 : 0.4
    contentItem: Item {
        Text { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; text: root.value; color: Theme.text; font.pixelSize: root.valuePixelSize; font.weight: Font.Medium; width: parent.width - units.width - 16; elide: Text.ElideRight }
        Text { id: units; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: root.unit; color: Theme.muted; font.pixelSize: 14 }
    }
    background: Rectangle { color: root.down ? Theme.pressed : Theme.background; border.color: root.activeFocus ? Theme.accent : Theme.line; border.width: 1; radius: 9 }
    Accessible.name: value + " " + unit
}
