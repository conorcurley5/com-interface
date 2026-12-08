import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property string section: "health"
    StackLayout {
        anchors.fill: parent; currentIndex: root.section==="health" ? 0 : 1
            Panel {
                objectName: "activityHealthPanel"; Layout.fillWidth: true; Layout.fillHeight: true
                Flickable {
                    anchors.fill: parent; anchors.margins: 22; contentHeight: systemDetails.implicitHeight; clip: true
                    ScrollBar.vertical: ScrollBar { }
                    ColumnLayout {
                        id: systemDetails; width: parent.width; spacing: 14
                        Text { text: "DRIVE HEALTH"; color: Theme.muted; font.pixelSize: 13; font.letterSpacing: 1.4 }
                        Repeater {
                            model: [
                                {label:"Controller",value:control.available ? "Online" : "Offline"},
                                {label:"Drive communication",value:control.data.canVerified ? "Verified" : "Unverified"},
                                {label:"Drive enabled",value:control.status.enabled===undefined ? "Unknown" : control.status.enabled ? "Yes" : "No"},
                                {label:"Homed",value:control.status.homed===undefined ? "Unknown" : control.status.homed ? "Yes" : "No"},
                                {label:"Port",value:control.data.simulated ? "Simulator" : (control.config.port || "—")},
                                {label:"Serial baud",value:control.config.baud || 115200},
                                {label:"Drive mode",value:control.status.modeDisplay===3 ? "Profile velocity" : control.status.modeDisplay===1 ? "Profile position" : String(control.status.modeDisplay || "—")},
                                {label:"Statusword",value:control.status.statusword===undefined ? "—" : "0x"+Number(control.status.statusword).toString(16).toUpperCase()},
                                {label:"Homing method",value:control.config.homing_method===null ? "Not commissioned" : String(control.config.homing_method===undefined ? "—" : control.config.homing_method)},
                                {label:"Velocity limit",value:String(control.config.max_speed)+" "+control.motionUnits.velocity}
                            ]
                            ColumnLayout { required property var modelData; Layout.fillWidth: true; spacing: 4
                                Text { text: modelData.label; color: Theme.muted; font.pixelSize: 13 }
                                Text { text: modelData.value; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                            }
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.line }
                        ActionButton { objectName: "readFaultMemoryButton"; text: "Read fault memory"; Layout.fillWidth: true; enabled: control.idle; onClicked: control.send("read_errors") }
                        ActionButton { text: "Reset fault & enable"; destructive: true; Layout.fillWidth: true; enabled: control.idle && control.status.fault===true
                            onClicked: control.confirm("Reset fault and enable drive?", "The firmware resets the fault AND enables the drive. Correct the fault cause and ensure the instrument is clear before continuing.", "Reset & enable", function(){control.send("reset_fault")}) }
                        Text { text: "Velocity in "+control.motionUnits.velocity+", position in "+control.motionUnits.position+", acceleration and deceleration in "+control.motionUnits.acceleration+". Edit limits and homing settings under Drive."; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        Text { text: "RCOM 0.1.0 · Qt Quick / PySide6"; color: Theme.muted; font.pixelSize: 12 }
                    }
                }
            }
            Panel {
                objectName: "activityEventsPanel"; Layout.fillWidth: true; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 18
                    RowLayout { Layout.fillWidth: true
                        Text { text: "ACTIVITY"; color: Theme.muted; font.pixelSize: 13; font.letterSpacing: 1.4 }
                        Item { Layout.fillWidth: true }
                        Text { text: "Current service session"; color: Theme.muted; font.pixelSize: 12 }
                    }
                    ListView {
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
                        model: backend.eventsData
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Rectangle {
                            id: eventRow
                            required property var modelData
                            width: ListView.view.width; height: Math.max(68,eventText.implicitHeight+26); radius: 8; color: Theme.inset
                            RowLayout { anchors.fill: parent; anchors.margins: 13; spacing: 14
                                Rectangle { width: 6; height: 6; radius: 3; color: eventRow.modelData.level==="error" ? Theme.danger : eventRow.modelData.level==="warning" ? Theme.amber : Theme.accent; Layout.alignment: Qt.AlignTop; Layout.topMargin: 6 }
                                Text { id: eventText; text: eventRow.modelData.message; color: Theme.text; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                Text { text: eventRow.modelData.time; color: Theme.muted; font.pixelSize: 12; Layout.alignment: Qt.AlignTop }
                            }
                        }
                    }
                    Text { text: "Stop motion requests a controlled stop. Physical emergency stopping and protection remain independent of this display."; color: Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 13; Layout.fillWidth: true }
                }
            }
    }
}
