import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property string section: "instrument"
    property string expandedSection: "instrument"
    property var selection: ({instrument:"connection",drive:"velocity",network:"wifi",display:"brightness",sessions:"current",camera:"camera_connection"})
    readonly property var sections: [
        {key:"instrument",label:"Instrument",icon:"computer",items:[{key:"connection",label:"Connection"},{key:"notifications",label:"Notifications"},{key:"software",label:"Software update"},{key:"firmware",label:"Module firmware"}]},
        {key:"drive",label:"Drive",icon:"engine",items:[{key:"velocity",label:"Velocity"},{key:"position",label:"Position"},{key:"homing",label:"Homing"}]},
        {key:"network",label:"Network",icon:"wifi",items:[{key:"wifi",label:"Wi-Fi"},{key:"network_status",label:"Connection status"}]},
        {key:"display",label:"Display",icon:"monitor",items:[{key:"brightness",label:"Brightness"},{key:"idle",label:"Idle dimming"},{key:"screen",label:"Screen"}]},
        {key:"sessions",label:"Sessions",icon:"heart",items:[{key:"current",label:"Current"},{key:"history",label:"History"},{key:"health",label:"Health"}]},
        {key:"camera",label:"Camera",icon:"camera",items:[{key:"camera_connection",label:"Connection"},{key:"camera_frontend",label:"Frontend"},{key:"camera_basic",label:"Basic"},{key:"camera_profiles",label:"Profiles"},{key:"camera_advanced",label:"Advanced"}]}
    ]
    readonly property int sectionIndex: sections.findIndex(function(s){return s.key===root.section})
    readonly property var currentSection: sections[sectionIndex]
    readonly property var currentItem: currentSection.items.filter(function(item){return item.key===root.selection[root.section]})[0]
    function choose(section,key) {
        var copy=Object.assign({},selection); copy[section]=key; selection=copy
        root.section=section; expandedSection=section
        control.interaction("Settings page",{section:section,item:key})
        if((section==="network" || section==="display") && backend.serviceConnected && !control.hostSettings.busy) control.send("settings_refresh")
    }
    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.preferredWidth: 204; Layout.fillHeight: true; color: Theme.sidebar
            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.line }
            ColumnLayout {
                anchors.fill: parent; anchors.topMargin: 24; anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.bottomMargin: 12; spacing: 20
                Text { text: "Settings"; color: Theme.text; font.pixelSize: 23; font.weight: Font.Medium; Layout.leftMargin: 12 }
                Flickable {
                    Layout.fillWidth: true; Layout.fillHeight: true; contentHeight: tree.implicitHeight; clip: true
                    ScrollBar.vertical: ScrollBar { }
                    ColumnLayout {
                        id: tree; width: parent.width; spacing: 8
                        Repeater {
                            model: root.sections
                            ColumnLayout {
                                id: group
                                required property var modelData
                                Layout.fillWidth: true; spacing: 2
                                Button {
                                    id: sectionButton; objectName: "settingsSection_"+group.modelData.key
                                    Layout.fillWidth: true; implicitHeight: 46; padding: 10
                                    onClicked: {
                                        if(root.expandedSection===group.modelData.key) root.expandedSection=""
                                        else root.choose(group.modelData.key,root.selection[group.modelData.key])
                                    }
                                    background: Rectangle { radius: 8; color: sectionButton.down ? Theme.raised : "transparent" }
                                    contentItem: RowLayout {
                                        spacing: 9
                                        NavIcon { name: group.modelData.icon; color: root.section===group.modelData.key ? Theme.accent : Theme.muted; Layout.preferredWidth: 19; Layout.preferredHeight: 19 }
                                        Text { text: group.modelData.label; color: Theme.text; font.pixelSize: 15; Layout.fillWidth: true }
                                        Text { text: "›"; rotation: root.expandedSection===group.modelData.key ? 90 : 0; color: Theme.muted; font.pixelSize: 22 }
                                    }
                                }
                                Item {
                                    Layout.fillWidth: true; implicitHeight: childrenList.implicitHeight
                                    visible: root.expandedSection===group.modelData.key
                                    Rectangle { x: 20; width: 1; height: parent.height-6; color: Theme.line }
                                    ColumnLayout {
                                        id: childrenList; anchors.left: parent.left; anchors.right: parent.right; anchors.leftMargin: 32; spacing: 2
                                        Repeater {
                                            model: group.modelData.items
                                            Button {
                                                id: childButton
                                                required property var modelData
                                                objectName: "settingsItem_"+modelData.key
                                                Layout.fillWidth: true; implicitHeight: 42; leftPadding: 10; rightPadding: 6
                                                property bool current: root.section===group.modelData.key && root.selection[group.modelData.key]===modelData.key
                                                onClicked: root.choose(group.modelData.key,modelData.key)
                                                background: Rectangle { radius: 7; color: childButton.current ? Theme.accentSurface : childButton.down ? Theme.raised : "transparent" }
                                                contentItem: Text { text: childButton.modelData.label; color: childButton.current ? Theme.text : Theme.muted; font.pixelSize: 14; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: Theme.line }
                ActionButton {
                    objectName: "shutdownButton"
                    Layout.fillWidth: true; implicitWidth: 0; implicitHeight: 50; padding: 10; font.pixelSize: 14
                    text: (control.hostSettings.power || {}).busy ? "Shutting down…" : "Shut down"
                    iconName: "power"; destructive: true
                    enabled: backend.serviceConnected && Boolean((control.hostSettings.power || {}).available) && !(control.hostSettings.power || {}).busy && !(control.hostSettings.updates || {}).busy && !(control.hostSettings.firmware || {}).active && !control.storageSettings.busy
                    onClicked: {
                        var offline=!control.available
                        control.confirm("Shut down the Pi?",offline ? "The controller is offline. Confirm the instrument is physically stopped before continuing. This shuts down the Pi; it does not remove power from the drive." : "Any active recipe will be stopped and motor standstill verified before the Pi shuts down. Wait until shutdown finishes before disconnecting power.","Shut down",function(){control.send("system_shutdown",{offlineStopConfirmed:offline})})
                    }
                }
            }
        }
        Item {
            Layout.fillWidth: true; Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 24; spacing: 18
                ColumnLayout {
                    spacing: 5
                    Text { text: root.currentSection.label.toUpperCase(); color: Theme.muted; font.pixelSize: 11; font.letterSpacing: 1.4 }
                    Text { objectName: "settingsPageTitle"; text: root.currentItem.label; color: Theme.text; font.pixelSize: 29; font.weight: Font.Medium }
                }
                StackLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    currentIndex: ({instrument:root.selection.instrument==="notifications" ? 7 : root.selection.instrument==="firmware" ? 2 : root.selection.instrument==="software" ? 1 : 0,drive:0,network:3,display:4,sessions:5,camera:6})[root.section]
                    // Connection and Drive share one editor so unsaved changes
                    // survive moving between their sections without stale copies.
                    InstrumentSettings { control: root.control; category: root.section==="drive" ? root.selection.drive : "connection" }
                    SoftwareUpdateSettings { control: root.control }
                    FirmwareUpdateSettings { control: root.control }
                    StackLayout {
                        currentIndex: root.selection.network==="wifi" ? 0 : 1
                        NetworkSettings { control: root.control }
                        NetworkStatusSettings { control: root.control }
                    }
                    DisplaySettings { control: root.control; section: root.selection.display }
                    SessionsSettings { control: root.control; section: root.selection.sessions }
                    StackLayout {
                        currentIndex: root.selection.camera==="camera_frontend" ? 1 : 0
                        CameraSettings { control: root.control; category: root.selection.camera }
                        CameraPreviewSettings { control: root.control }
                    }
                    NotificationSettings { control: root.control }
                }
            }
        }
    }
}
