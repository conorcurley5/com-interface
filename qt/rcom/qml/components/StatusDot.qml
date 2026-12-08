import QtQuick
import QtQuick.Layouts

RowLayout {
    property string text: ""
    property bool active: false
    property bool caution: false
    spacing: 8
    Rectangle { width: 7; height: 7; radius: 4; color: active ? Theme.accent : caution ? Theme.amber : Theme.muted }
    Text { text: parent.text; color: parent.active ? Theme.text : Theme.muted; font.pixelSize: 14 }
}
