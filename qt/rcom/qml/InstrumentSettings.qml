import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    property string category: "connection"
    property var draft: ({})
    property bool dirty: false
    property bool saving: false
    readonly property string saveBlockedReason: {
        if(!backend.serviceConnected) return "Connect to the control service to save settings."
        if(saving || control.data.configSaving) return "Saving instrument settings…"
        if(!control.data.configWritable) return "Instrument settings storage is unavailable."
        if(control.data.stopping) return "Waiting for the motor to stop and zero velocity to be verified."
        if(control.available && control.reportedMoving)
            return "Stop the motor before saving instrument settings. Actual velocity: "+control.status.velocityActual+" "+control.motionUnits.velocity+"."
        if(control.available && control.standstillPending) return "Waiting for the reported velocity to settle within the standstill tolerance."
        if(control.data.busy || control.status.busy) return "Wait for the current instrument operation to finish before saving."
        return ""
    }
    property int revision: control.data.configRevision || 0
    property var serial: control.serialSettings
    property var availablePorts: []
    function syncPorts() {
        if(JSON.stringify(serial.ports || [])!==JSON.stringify(availablePorts)) availablePorts=serial.ports || []
    }
    onSerialChanged: syncPorts()
    property var portOptions: {
        var ports=availablePorts.slice()
        var current=draft.port || ""
        if(current && !ports.some(function(port){return port.path===current || port.aliases.indexOf(current)>=0}))
            ports.unshift({path:current,aliases:[current],label:"Unavailable · "+current,unavailable:true})
        return ports
    }
    property var fields: [
        {key:"port",label:"Serial port",group:"Connection"},
        {key:"baud",label:"Serial baud rate",group:"Connection",low:1,high:2147483647},
        {key:"max_speed",label:"Maximum velocity",unit:control.motionUnits.velocity,group:"Velocity",low:1,high:32768},
        {key:"acceleration",label:"Acceleration",unit:control.motionUnits.acceleration,group:"Velocity",low:1,high:2147483647},
        {key:"deceleration",label:"Deceleration",unit:control.motionUnits.acceleration,group:"Velocity",low:1,high:2147483647},
        {key:"quick_stop_deceleration",label:"Quick stop deceleration",unit:control.motionUnits.acceleration,group:"Velocity",low:1,high:2147483647},
        {key:"standstill_tolerance",label:"Standstill tolerance",unit:control.motionUnits.velocity,group:"Velocity",low:0,high:100},
        {key:"standstill_settle_ms",label:"Standstill settling time (ms)",group:"Velocity",low:100,high:10000},
        {key:"min_position",label:"Minimum position",unit:control.motionUnits.position,group:"Position",low:-2147483648,high:2147483647},
        {key:"max_position",label:"Maximum position",unit:control.motionUnits.position,group:"Position",low:-2147483648,high:2147483647},
        {key:"position_velocity",label:"Positioning velocity",unit:control.motionUnits.velocity,group:"Position",low:1,high:32768},
        {key:"position_timeout",label:"Position timeout (seconds)",group:"Position",low:1,high:600},
        {key:"homing_method",label:"Homing method",group:"Homing",low:-128,high:127,nullable:true},
        {key:"homing_offset",label:"Homing offset",unit:control.motionUnits.position,group:"Homing",low:-2147483648,high:2147483647},
        {key:"homing_switch_speed",label:"Switch search velocity",unit:control.motionUnits.velocity,group:"Homing",low:1,high:2147483647},
        {key:"homing_zero_speed",label:"Zero search velocity",unit:control.motionUnits.velocity,group:"Homing",low:1,high:2147483647},
        {key:"homing_acceleration",label:"Homing acceleration",unit:control.motionUnits.acceleration,group:"Homing",low:1,high:2147483647},
        {key:"homing_timeout",label:"Homing timeout (seconds)",group:"Homing",low:1,high:600}
    ]
    function reset() {
        var copy=JSON.parse(JSON.stringify(control.config))
        // Qt exposes Python None as undefined; JSON.stringify omits that field.
        if(copy.homing_method===undefined) copy.homing_method=null
        if(JSON.stringify(draft)!==JSON.stringify(copy)) draft=copy
        dirty=false
    }
    function update(key,value) { var copy=JSON.parse(JSON.stringify(draft)); copy[key]=value; draft=copy; dirty=true }
    Component.onCompleted: { reset(); syncPorts() }
    onRevisionChanged: { reset(); saving=false }
    Connections {
        target: backend
        function onChanged() {
            if(!root.dirty && !root.saving) root.reset()
            if(root.saving && !root.control.data.configSaving) root.saving=false
        }
        function onMessage(text,error) { if(error) root.saving=false }
    }
    Component {
        id: serialSelector
        ColumnLayout {
            spacing: 5
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                SelectField {
                    id: portChoice; objectName: "serialPortChoice"
                    Layout.fillWidth: true; implicitHeight: 52
                    model: root.portOptions; textRole: "label"
                    currentIndex: root.portOptions.findIndex(function(port){return port.path===root.draft.port || port.aliases.indexOf(root.draft.port)>=0})
                    enabled: backend.serviceConnected && !root.saving && !control.data.configSaving && root.availablePorts.length>0
                    onActivated: root.update("port",root.portOptions[currentIndex].path)
                    contentItem: Text { text: portChoice.currentText || "No serial ports detected"; color: Theme.text; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight; leftPadding: 12; rightPadding: 28 }
                    background: Rectangle { radius: 9; color: Theme.background; border.color: portChoice.activeFocus ? Theme.accent : Theme.line }
                    delegate: ItemDelegate {
                        id: portOption
                        required property var modelData
                        required property int index
                        objectName: "serialPortOption"+index
                        width: portChoice.width; height: 58; enabled: !Boolean(modelData.unavailable)
                        contentItem: Text { text: portOption.modelData.label; color: portOption.enabled ? Theme.text : Theme.muted; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                        background: Rectangle { color: portOption.highlighted ? Theme.accentSurface : Theme.surface }
                    }
                    popup: Popup {
                        y: portChoice.height+4; width: portChoice.width; implicitHeight: Math.min(260,contentItem.implicitHeight+12); padding: 6
                        background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 9 }
                        contentItem: ListView { clip: true; implicitHeight: contentHeight; model: portChoice.delegateModel; currentIndex: portChoice.highlightedIndex; ScrollBar.vertical: ScrollBar { } }
                    }
                }
                ActionButton { objectName: "serialRefreshButton"; text: root.serial.busy ? "Scanning…" : "Refresh"; implicitHeight: 52; enabled: backend.serviceConnected && !root.serial.busy; onClicked: control.send("serial_refresh") }
            }
            Text { text: root.serial.reason || String(root.draft.port || ""); color: root.serial.reason ? Theme.amber : Theme.muted; font.pixelSize: 11; elide: Text.ElideMiddle; Layout.fillWidth: true }
        }
    }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 20; spacing: 12
        Text {
            text: ({connection:"Select the controller serial port and baud rate.",velocity:"Velocity in "+control.motionUnits.velocity+"; acceleration and deceleration in "+control.motionUnits.acceleration+".",position:"Position in "+control.motionUnits.position+" (1000 = one revolution); profile velocity in "+control.motionUnits.velocity+".",homing:"Homing method, offset in "+control.motionUnits.position+", search velocity in "+control.motionUnits.velocity+" and acceleration in "+control.motionUnits.acceleration+"."})[root.category]
            color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true
        }
        Flickable {
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            contentHeight: settingsRows.implicitHeight
            ScrollBar.vertical: ScrollBar { }
            ColumnLayout {
                id: settingsRows; width: parent.width; spacing: 8
                Repeater {
                    model: root.fields.filter(function(field){return field.group.toLowerCase()===root.category})
                    ColumnLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true; spacing: 8
                        RowLayout {
                            Layout.fillWidth: true; spacing: 16
                            Text { text: modelData.label; color: Theme.text; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.preferredWidth: root.width<720 ? 180 : 240 }
                            Loader {
                                Layout.fillWidth: true; visible: modelData.key==="port"; active: visible
                                sourceComponent: serialSelector
                            }
                            TouchField {
                                objectName: "configField_"+modelData.key
                                visible: modelData.key!=="port"
                                Layout.fillWidth: true; implicitHeight: 52; valuePixelSize: 20
                                value: root.draft[modelData.key]===null ? "Not commissioned" : String(root.draft[modelData.key]===undefined ? "—" : root.draft[modelData.key])
                                unit: modelData.unit || ""
                                enabled: backend.serviceConnected && !root.saving && !control.data.configSaving
                                onClicked: {
                                    var field=modelData
                                    control.number(field.label+(field.unit ? " ("+field.unit+")" : ""),root.draft[field.key]===null ? 0 : root.draft[field.key],field.low,field.high,true,function(value){root.update(field.key,value)})
                                }
                            }
                            ActionButton {
                                visible: Boolean(modelData.nullable); text: "Clear"; implicitHeight: 52
                                enabled: !root.saving && !control.data.configSaving
                                onClicked: root.update(modelData.key,null)
                            }
                        }
                    }
                }
            }
        }
        Text {
            objectName: "configSaveHint"
            text: root.saveBlockedReason || control.data.configError || "Saving requires connection recovery before the next move."
            color: control.data.configError && !root.saveBlockedReason ? Theme.danger : root.dirty && root.saveBlockedReason ? Theme.amber : Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 12
            Text { text: root.dirty ? "Unsaved changes" : "Settings are up to date"; color: root.dirty ? Theme.amber : Theme.muted; Layout.fillWidth: true; font.pixelSize: 14 }
            ActionButton { objectName: "configDiscardButton"; text: "Discard"; enabled: root.dirty && !root.saving && !control.data.configSaving; onClicked: root.reset() }
            ActionButton {
                objectName: "configSaveButton"; text: root.saving || control.data.configSaving ? "Saving…" : root.category==="connection" ? "Save instrument" : "Save drive"; primary: true
                enabled: root.dirty && !root.saveBlockedReason
                onClicked: control.confirm("Apply instrument settings?", "Apply the edited connection, limits and homing settings? Recover the controller connection after saving.", "Apply settings", function(){root.saving=true; control.send("save_config",{config:root.draft})})
            }
        }
    }
}
