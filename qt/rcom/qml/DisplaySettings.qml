import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import "components"

Panel {
    id: root
    required property var control
    property string section: "brightness"
    property var host: control.hostSettings
    property var display: control.displaySettings
    property bool working: Boolean(host.busy) || !backend.serviceConnected
    function save(values) { control.send("display_save",{display:values}) }
    Flickable {
        anchors.fill: parent; anchors.margins: 22; contentHeight: body.implicitHeight; clip: true
        ScrollBar.vertical: ScrollBar { }
        ColumnLayout {
            id: body; width: parent.width; spacing: 18
            ColumnLayout {
                visible: root.section==="brightness"; Layout.fillWidth: true; spacing: 18
                Text { text: "Adjust the display backlight. Changes are saved when applied."; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Text { visible: Boolean(root.display.reason); text: root.display.reason || ""; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Repeater {
                    model: root.display.backlights || []
                    ColumnLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true; spacing: 8
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: modelData.name; color: Theme.text; font.pixelSize: 17; Layout.fillWidth: true }
                            Text { text: Math.round(brightness.value)+"%"; color: Theme.text; font.pixelSize: 22 }
                        }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 20
                            Slider {
                                id: brightness; objectName: "displayBrightness"+index
                                Layout.fillWidth: true; implicitHeight: 54; from: 5; to: 100; stepSize: 1; value: modelData.brightness
                                enabled: Boolean(modelData.writable) && !root.working
                                background: Rectangle { x: brightness.leftPadding; y: brightness.topPadding+brightness.availableHeight/2-height/2; width: brightness.availableWidth; height: 6; radius: 3; color: Theme.line
                                    Rectangle { width: brightness.visualPosition*parent.width; height: parent.height; radius: 3; color: Theme.accent }
                                }
                                handle: Rectangle { x: brightness.leftPadding+brightness.visualPosition*(brightness.availableWidth-width); y: brightness.topPadding+brightness.availableHeight/2-height/2; width: 30; height: 30; radius: 15; color: Theme.accent; border.width: 2; border.color: Theme.text }
                            }
                            ActionButton { objectName: "displayApply"+index; text: "Apply brightness"; primary: true; enabled: Boolean(modelData.writable) && !root.working; onClicked: root.save({id:modelData.id,brightness:Math.round(brightness.value)}) }
                        }
                        Text { visible: !modelData.writable; text: "Brightness permission is required on this device."; color: Theme.amber; font.pixelSize: 14 }
                    }
                }
            }
            ColumnLayout {
                visible: root.section==="idle"; Layout.fillWidth: true; spacing: 18
                Text { text: "Dim the interface after inactivity. Touch to wake. The display stays awake during motion and instrument operations; Stop is available on Control."; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                GridLayout {
                    columns: root.width<760 ? 2 : 3; Layout.fillWidth: true; rowSpacing: 12; columnSpacing: 12
                    Repeater {
                        model: [{label:"Never",seconds:0},{label:"1 minute",seconds:60},{label:"2 minutes",seconds:120},{label:"5 minutes",seconds:300},{label:"10 minutes",seconds:600}]
                        ActionButton {
                            required property var modelData
                            objectName: "displayDim"+modelData.seconds
                            text: modelData.label; primary: (root.display.idleDimSeconds || 0)===modelData.seconds
                            Layout.fillWidth: true; enabled: !root.working
                            onClicked: root.save({idleDimSeconds:modelData.seconds})
                        }
                    }
                }
            }
            ColumnLayout {
                visible: root.section==="screen"; Layout.fillWidth: true; spacing: 20
                ColumnLayout { spacing: 6
                    Text { text: "Display resolution"; color: Theme.muted; font.pixelSize: 13 }
                    Text { objectName: "displayResolution"; text: Screen.width+" × "+Screen.height; color: Theme.text; font.pixelSize: 23 }
                }
                ColumnLayout { spacing: 6
                    Text { text: "Interface size"; color: Theme.muted; font.pixelSize: 13 }
                    Text { text: Math.round(control.width)+" × "+Math.round(control.height); color: Theme.text; font.pixelSize: 23 }
                }
                Text { text: "Display output and video mode use the instrument's installed display configuration."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            }
            Text { visible: Boolean(root.host.error) || Boolean(root.host.notice); text: root.host.error || root.host.notice || ""; color: root.host.error ? Theme.danger : Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        }
    }
}
