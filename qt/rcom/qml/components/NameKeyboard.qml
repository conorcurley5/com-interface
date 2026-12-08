import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    objectName: "nameKeyboard"
    property string value: ""
    property var applyValue
    property bool caps: false
    property bool symbols: false
    property string heading: "Recipe name"
    property string placeholder: "Enter a name"
    property int maximumLength: 64
    property bool passwordMode: false
    property bool trimValue: true
    property bool allowEmpty: false
    width: Math.min(940, Overlay.overlay ? Overlay.overlay.width-40 : 940)
    height: 440
    anchors.centerIn: Overlay.overlay
    modal: true
    dim: true
    padding: 22
    closePolicy: Popup.CloseOnEscape
    background: Rectangle { color: Theme.surface; radius: 16; border.color: Theme.line }
    onClosed: { if(passwordMode) value="" }
    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        Text { text: root.heading; color: Theme.text; font.pixelSize: 22 }
        Rectangle {
            Layout.fillWidth: true; height: 58; color: Theme.background; radius: 8
            TextInput {
                anchors.fill: parent; anchors.margins: 14; text: root.value; color: Theme.text; font.pixelSize: 24
                verticalAlignment: TextInput.AlignVCenter; clip: true; maximumLength: root.maximumLength
                echoMode: root.passwordMode ? TextInput.Password : TextInput.Normal
                onTextEdited: root.value=text
                Text { text: root.placeholder; color: Theme.muted; font: parent.font; visible: !parent.text.length; anchors.verticalCenter: parent.verticalCenter }
            }
        }
        Repeater {
            model: root.symbols ? ["!@#$%^&*()", "[]{}<>/\\|", ":;\"'`~+=?", ".,_-"] : ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm-_"]
            RowLayout {
                required property string modelData
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: modelData.split("")
                    ActionButton { required property string modelData; text: root.caps ? modelData.toUpperCase() : modelData; Layout.fillWidth: true; implicitWidth: 30; implicitHeight: 44; padding: 0; onClicked: { if(root.value.length < root.maximumLength) root.value += text } }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { text: "Shift"; checkable: true; onClicked: root.caps = !root.caps }
            ActionButton { text: root.symbols ? "ABC" : "#+="; implicitWidth: 76; onClicked: root.symbols=!root.symbols }
            ActionButton { text: "Clear"; onClicked: root.value="" }
            ActionButton { text: "Space"; Layout.fillWidth: true; implicitWidth: 60; onClicked: { if(root.value.length < root.maximumLength) root.value += " " } }
            ActionButton { text: "⌫"; onClicked: root.value = root.value.slice(0,-1) }
            ActionButton { text: "Cancel"; onClicked: root.close() }
            ActionButton { objectName: root.objectName==="settingsKeyboard" ? "settingsTextDoneButton" : "nameDoneButton"; text: "Done"; primary: true; enabled: root.allowEmpty || (root.trimValue ? root.value.trim() : root.value).length > 0; onClicked: { root.applyValue(root.trimValue ? root.value.trim() : root.value); root.close() } }
        }
    }
}
