import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property int mode: 0
    property bool showCamera: false
    property bool cameraExpanded: false
    readonly property bool previewActive: control.cameraFullscreen || (control.page===0 && showCamera)
    onPreviewActiveChanged: cameraBackend.setPreviewActive(previewActive)
    Component.onDestruction: { if(cameraBackend) cameraBackend.setPreviewActive(false) }
    ColumnLayout {
        anchors.fill: parent; spacing: 16
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout { Layout.fillWidth: true; spacing: 5
                Text { text: "Control"; color: Theme.text; font.pixelSize: 29; font.weight: Font.Medium }
                Text { objectName: "controlSummary"; text: control.motionSummary; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            }
            ActionButton { text: "Recover"; visible: control.available && Boolean(control.data.recoveryRequired) && !control.status.fault; enabled: control.idle; onClicked: control.send("recover") }
            ActionButton {
                objectName: "resetFaultButton"; text: "Reset fault & enable"; destructive: true
                visible: control.available && control.status.fault===true
                enabled: control.idle
                onClicked: control.confirm("Reset fault and enable drive?", "The firmware resets the fault AND enables the drive. Correct the fault cause and ensure the instrument is clear before continuing.", "Reset & enable", function(){control.send("reset_fault")})
            }
            ActionButton { text: "Enable drive"; enabled: control.idle && !control.data.recoveryRequired && !control.status.enabled && !control.status.fault; onClicked: control.confirm("Enable drive?", "The motor may develop holding torque. Ensure the instrument is clear.", "Enable", function(){control.send("enable")}) }
            ActionButton { text: "Home"; enabled: control.idle && !control.data.recoveryRequired && control.status.enabled && control.config.homing_method !== null; onClicked: control.confirm("Home the instrument?", "The configured homing procedure may move the motor. Ensure the instrument is clear.", "Home", function(){control.send("home")}) }
            ActionButton {
                objectName: "stopButton"; text: "■  Stop motion"; destructive: true; implicitWidth: 180; implicitHeight: 56
                enabled: control.canStop
                onClicked: control.stopMotion()
            }
        }
        RowLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 18
            Panel {
                visible: !root.cameraExpanded
                Layout.fillWidth: true; Layout.preferredWidth: 550; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: root.height < 450 ? 16 : 22; spacing: root.height < 450 ? 10 : 18
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        ActionButton { text: "Speed"; primary: root.mode===0; Layout.fillWidth: true; implicitHeight: root.height < 450 ? 46 : 54; onClicked: root.mode=0 }
                        ActionButton { text: "Position"; primary: root.mode===1; Layout.fillWidth: true; implicitHeight: root.height < 450 ? 46 : 54; onClicked: root.mode=1 }
                    }
                    Item { Layout.fillHeight: true; Layout.minimumHeight: 0; Layout.maximumHeight: 16 }
                    Text { text: root.mode===0 ? "TARGET SPEED" : "ABSOLUTE TARGET"; color: Theme.muted; font.pixelSize: 13; font.letterSpacing: 1.4 }
                    TouchField {
                        objectName: "manualTargetField"
                        Layout.fillWidth: true; implicitHeight: root.height < 450 ? 66 : 82
                        value: String(root.mode===0 ? control.speedValue : control.positionValue)
                        unit: "drive units"; enabled: !control.data.busy
                        onClicked: {
                            if(root.mode===0) control.number("Target speed",control.speedValue,0,control.config.max_speed,true,function(v){control.speedValue=v})
                            else control.number("Absolute position",control.positionValue,control.config.min_position,control.config.max_position,true,function(v){control.positionValue=v})
                        }
                    }
                    RowLayout {
                        visible: root.mode===0 && root.height >= 450; Layout.fillWidth: true; spacing: 8
                        Repeater {
                            model: [0.25,0.5,0.75,1]
                            ActionButton { required property real modelData; text: Math.round(modelData*100)+"%"; Layout.fillWidth: true; implicitWidth: 60; implicitHeight: 46; enabled: !control.data.busy; onClicked: control.speedValue=Math.round(control.config.max_speed*modelData) }
                        }
                    }
                    Text { text: root.mode===0 ? "Limit  "+control.config.max_speed+" drive units" : "Range  "+control.config.min_position+" to "+control.config.max_position; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    Item { Layout.fillHeight: true; Layout.minimumHeight: 0 }
                    RowLayout {
                        visible: root.mode===0; Layout.fillWidth: true; spacing: 10
                        ActionButton { objectName: "reverseButton"; text: "←  Reverse"; Layout.fillWidth: true; enabled: control.ready; onClicked: control.send("speed",{value:-control.speedValue}) }
                        ActionButton { objectName: "forwardButton"; text: "Forward  →"; primary: true; Layout.fillWidth: true; enabled: control.ready; onClicked: control.send("speed",{value:control.speedValue}) }
                    }
                    ActionButton { visible: root.mode===1; text: "Move to position  →"; primary: true; Layout.fillWidth: true; enabled: control.ready; onClicked: control.send("position",{value:control.positionValue}) }
                }
            }
            Panel {
                Layout.fillWidth: true; Layout.preferredWidth: 450; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        ActionButton { objectName: "instrumentViewButton"; text: "Instrument"; primary: !root.showCamera; Layout.minimumWidth: implicitWidth; implicitHeight: 42; onClicked: {root.showCamera=false;root.cameraExpanded=false} }
                        ActionButton { objectName: "cameraViewButton"; text: "Camera"; primary: root.showCamera; Layout.minimumWidth: implicitWidth; implicitHeight: 42; onClicked: root.showCamera=true }
                        ActionButton { objectName: "cameraReduceButton"; text: "Reduce"; visible: root.cameraExpanded; implicitWidth: 85; implicitHeight: 42; onClicked: root.cameraExpanded=false }
                        Item { Layout.fillWidth: true }
                        StatusDot { text: control.status.fault ? "Fault" : control.available ? (Math.abs(control.status.velocityActual||0)>1 ? "Moving" : "Stationary") : "Offline"; active: control.available && !control.status.fault }
                    }
                    CameraView { control: root.control; visible: root.showCamera; Layout.fillWidth: true; Layout.fillHeight: true; onEnlarge: root.cameraExpanded=true }
                    Spindle { visible: !root.showCamera; Layout.alignment: Qt.AlignHCenter; Layout.fillHeight: true; Layout.preferredWidth: height; Layout.minimumHeight: 90; Layout.preferredHeight: 180; Layout.maximumHeight: 210; running: control.available && Math.abs(control.status.velocityActual||0)>1; speed: control.status.velocityActual || 0 }
                    RowLayout {
                        visible: !root.cameraExpanded
                        Layout.fillWidth: true
                        ColumnLayout {
                            Text { text: "Actual speed"; color: Theme.muted; font.pixelSize: 14 }
                            Text { text: control.format(control.status.velocityActual); color: Theme.text; font.pixelSize: 32; font.weight: Font.Medium }
                        }
                        Item { Layout.fillWidth: true }
                        ColumnLayout {
                            Text { text: "Position"; color: Theme.muted; font.pixelSize: 14 }
                            Text { text: control.format(control.status.positionActual); color: Theme.text; font.pixelSize: 28; font.weight: Font.Medium }
                        }
                    }
                    SpeedPlot { visible: !root.cameraExpanded; Layout.fillWidth: true; Layout.preferredHeight: root.height < 450 ? 38 : 64; values: control.data.history || [] }
                    RowLayout { visible: !root.cameraExpanded; Layout.fillWidth: true
                        Text { text: "SPEED · LAST 60 SECONDS"; color: Theme.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                        Item { Layout.fillWidth: true }
                        Text { text: "drive units"; color: Theme.muted; font.pixelSize: 11 }
                    }
                }
            }
        }
    }
}
