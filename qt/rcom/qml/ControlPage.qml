import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    objectName: "controlPage"
    required property var control
    property int mode: 0
    property bool cameraExpanded: false
    property var speedProfile: ({})
    property var positionProfile: ({})
    readonly property string profileDefaultsKey: [control.config.acceleration,control.config.deceleration,control.config.position_velocity,control.config.max_speed].join("|")
    onProfileDefaultsKeyChanged: { speedProfile=({}); positionProfile=({}) }
    function profileValue(key) {
        var profile=root.mode===0 ? speedProfile : positionProfile
        return profile[key]===undefined ? (control.config[key] || 1000) : profile[key]
    }
    function editProfile(key, title, maximum) {
        var speedMode=root.mode===0
        var unit=key==="position_velocity" ? control.motionUnits.velocity : control.motionUnits.acceleration
        control.number(title+" ("+unit+")",profileValue(key),1,maximum,true,function(value){
            var profile=Object.assign({},speedMode ? root.speedProfile : root.positionProfile)
            profile[key]=value
            if(speedMode) root.speedProfile=profile
            else root.positionProfile=profile
        })
    }
    function move(value) {
        var params={value:value,acceleration:profileValue("acceleration"),deceleration:profileValue("deceleration")}
        if(root.mode===1) params.position_velocity=profileValue("position_velocity")
        control.send(root.mode===0 ? "speed" : "position",params)
    }
    readonly property bool previewActive: control.page===0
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
        Panel {
            objectName: "controlCombinedPanel"
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                id: controlPanels
                anchors.fill: parent; spacing: 0
                Item {
                    objectName: "manualControlPanel"
                    visible: !root.cameraExpanded
                    Layout.preferredWidth: (controlPanels.width-controlPanels.spacing)*0.3; Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 16; spacing: 12
                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            ActionButton { objectName: "manualSpeedModeButton"; text: "Velocity"; primary: root.mode===0; Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 48; onClicked: root.mode=0 }
                            ActionButton { objectName: "manualPositionModeButton"; text: "Position"; primary: root.mode===1; Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 48; onClicked: root.mode=1 }
                        }
                        ScrollView {
                            id: motionFields
                            Layout.fillWidth: true; Layout.fillHeight: true
                            contentWidth: availableWidth; clip: true
                            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                            ColumnLayout {
                                width: motionFields.availableWidth; spacing: 12
                                Text { text: root.mode===0 ? "TARGET VELOCITY" : "ABSOLUTE TARGET"; color: Theme.muted; font.pixelSize: 12; font.letterSpacing: 1 }
                                TouchField {
                                    objectName: "manualTargetField"
                                    Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 66
                                    value: String(root.mode===0 ? control.speedValue : control.positionValue)
                                    unit: root.mode===0 ? control.motionUnits.velocity : control.motionUnits.position; enabled: !control.data.busy
                                    onClicked: {
                                        if(root.mode===0) control.number("Target velocity ("+control.motionUnits.velocity+")",control.speedValue,0,control.config.max_speed,true,function(v){control.speedValue=v})
                                        else control.number("Absolute position ("+control.motionUnits.position+")",control.positionValue,control.config.min_position,control.config.max_position,true,function(v){control.positionValue=v})
                                    }
                                }
                                Text { text: root.mode===0 ? "Limit  "+control.config.max_speed+" "+control.motionUnits.velocity : "Range  "+control.config.min_position+" to "+control.config.max_position+" "+control.motionUnits.position; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                GridLayout {
                                    columns: 2; columnSpacing: 10; rowSpacing: 8
                                    Layout.fillWidth: true
                                    Text { text: "Accel ("+control.motionUnits.acceleration+")"; color: Theme.muted; font.pixelSize: 14 }
                                    Text { text: "Decel ("+control.motionUnits.acceleration+")"; color: Theme.muted; font.pixelSize: 14 }
                                    TouchField {
                                        objectName: "manualAccelerationField"
                                        Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 54; valuePixelSize: 22
                                        value: String(root.profileValue("acceleration")); enabled: !control.data.busy
                                        Accessible.name: "Acceleration "+value+" "+control.motionUnits.acceleration
                                        onClicked: root.editProfile("acceleration","Acceleration",2147483647)
                                    }
                                    TouchField {
                                        objectName: "manualDecelerationField"
                                        Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 54; valuePixelSize: 22
                                        value: String(root.profileValue("deceleration")); enabled: !control.data.busy
                                        Accessible.name: "Deceleration "+value+" "+control.motionUnits.acceleration
                                        onClicked: root.editProfile("deceleration","Deceleration",2147483647)
                                    }
                                }
                                Text { visible: root.mode===1; text: "Velocity"; color: Theme.muted; font.pixelSize: 14 }
                                TouchField {
                                    objectName: "manualPositionSpeedField"; visible: root.mode===1
                                    Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 54; valuePixelSize: 22
                                    value: String(root.profileValue("position_velocity")); unit: control.motionUnits.velocity; enabled: !control.data.busy
                                    Accessible.name: "Positioning velocity "+value+" "+unit
                                    onClicked: root.editProfile("position_velocity","Positioning velocity",control.config.max_speed)
                                }
                            }
                        }
                        RowLayout {
                            visible: root.mode===0; Layout.fillWidth: true; spacing: 10
                            ActionButton { objectName: "reverseButton"; text: "←  Reverse"; Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 48; padding: 10; font.pixelSize: 15; enabled: control.ready; onClicked: root.move(-control.speedValue) }
                            ActionButton { objectName: "forwardButton"; text: "Forward  →"; primary: true; Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 48; padding: 10; font.pixelSize: 15; enabled: control.ready; onClicked: root.move(control.speedValue) }
                        }
                        ActionButton { objectName: "manualPositionButton"; visible: root.mode===1; text: "Move to position  →"; primary: true; Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 48; font.pixelSize: 15; enabled: control.ready; onClicked: root.move(control.positionValue) }
                    }
                }
                VerticalDivider { objectName: "controlPanelDivider"; visible: !root.cameraExpanded }
                Item {
                    objectName: "cameraControlPanel"
                    Layout.fillWidth: true; Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 22; spacing: 8
                        CameraView { control: root.control; expanded: root.cameraExpanded; Layout.fillWidth: true; Layout.fillHeight: true; onToggleExpanded: {root.control.wakeDisplay(); root.cameraExpanded=!root.cameraExpanded} }
                        RowLayout {
                            visible: !root.cameraExpanded
                            Layout.fillWidth: true
                            ColumnLayout {
                                Text { text: "Actual velocity ("+control.motionUnits.velocity+")"; color: Theme.muted; font.pixelSize: 14 }
                                Text { text: control.format(control.status.velocityActual); color: Theme.text; font.pixelSize: 32; font.weight: Font.Medium }
                            }
                            Item { Layout.fillWidth: true }
                            ColumnLayout {
                                Text { text: "Position ("+control.motionUnits.position+")"; color: Theme.muted; font.pixelSize: 14 }
                                Text { text: control.format(control.status.positionActual); color: Theme.text; font.pixelSize: 28; font.weight: Font.Medium }
                            }
                            Item { Layout.fillWidth: true }
                            StatusDot { text: control.status.fault ? "Fault" : control.available ? (control.reportedMoving ? "Moving" : control.standstillPending ? "Settling" : "Stationary") : "Offline"; active: control.available && !control.status.fault }
                        }
                        SpeedPlot { visible: !root.cameraExpanded; Layout.fillWidth: true; Layout.preferredHeight: root.height < 450 ? 38 : 64; values: control.data.history || [] }
                        RowLayout { visible: !root.cameraExpanded; Layout.fillWidth: true
                            Text { text: "VELOCITY · LAST 60 SECONDS"; color: Theme.muted; font.pixelSize: 10; font.letterSpacing: 1 }
                            Item { Layout.fillWidth: true }
                            Text { text: control.motionUnits.velocity; color: Theme.muted; font.pixelSize: 11 }
                        }
                    }
                }
            }
        }
    }
}
