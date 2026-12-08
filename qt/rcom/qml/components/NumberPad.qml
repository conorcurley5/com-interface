import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    objectName: "numberPad"
    property string heading: "Enter value"
    property real minimum: -2147483648
    property real maximum: 2147483647
    property bool whole: true
    property var applyValue
    property bool replaceValue: true
    width: 410
    height: 550
    anchors.centerIn: Overlay.overlay
    modal: true
    dim: true
    padding: 24
    closePolicy: Popup.CloseOnEscape
    background: Rectangle { color: Theme.surface; radius: 16; border.color: Theme.line }
    function edit(title, value, low, high, integerOnly, callback) {
        heading = title; input.text = String(value); minimum = low; maximum = high
        whole = integerOnly; applyValue = callback; replaceValue = true; open()
    }
    function key(key) {
        if (key === "⌫") { input.text = input.text.slice(0,-1); replaceValue = false; return }
        if (key === "±") { input.text = input.text.startsWith("-") ? input.text.slice(1) : "-"+input.text; replaceValue = false; return }
        if (key === "." && (whole || input.text.indexOf(".") !== -1)) return
        input.text = (replaceValue ? "" : input.text) + key
        replaceValue = false
    }
    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        Text { text: root.heading; color: Theme.text; font.pixelSize: 23; font.weight: Font.Medium }
        TextField {
            id: input
            Layout.fillWidth: true
            implicitHeight: 60
            readOnly: true
            color: Theme.text
            font.pixelSize: 32
            background: Rectangle { color: Theme.background; radius: 8; border.color: Theme.line }
        }
        Text { text: root.minimum + " to " + root.maximum; color: valid ? Theme.muted : Theme.danger; font.pixelSize: 14; property bool valid: input.text.length > 0 && isFinite(Number(input.text)) && Number(input.text) >= root.minimum && Number(input.text) <= root.maximum }
        GridLayout {
            columns: 3
            Layout.fillWidth: true
            rowSpacing: 8
            columnSpacing: 8
            Repeater {
                model: ["7","8","9","4","5","6","1","2","3","±","0",root.whole ? "⌫" : "."]
                ActionButton { required property string modelData; objectName: "numberKey"+modelData; text: modelData; Layout.fillWidth: true; implicitHeight: 52; onClicked: root.key(modelData) }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { text: "Clear"; Layout.fillWidth: true; onClicked: { input.text = ""; root.replaceValue = false } }
            ActionButton { text: "⌫"; Layout.fillWidth: true; onClicked: root.key("⌫") }
        }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { text: "Cancel"; Layout.fillWidth: true; onClicked: root.close() }
            ActionButton { objectName: "numberApplyButton"; text: "Apply"; primary: true; Layout.fillWidth: true; enabled: input.text.length > 0 && isFinite(Number(input.text)) && Number(input.text) >= root.minimum && Number(input.text) <= root.maximum && (!root.whole || Number.isInteger(Number(input.text))); onClicked: { root.applyValue(Number(input.text)); root.close() } }
        }
    }
}
