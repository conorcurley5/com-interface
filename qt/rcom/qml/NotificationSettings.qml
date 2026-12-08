import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    readonly property var preferences: control.notificationSettings
    readonly property bool working: !backend.serviceConnected
    function save(values) { control.send("notifications_save",{notifications:values}) }
    ScrollView {
        id: scroll
        anchors.fill: parent; anchors.margins: 20
        contentWidth: availableWidth; clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ColumnLayout {
            width: scroll.availableWidth; spacing: 16
            Text { text: "Choose which notifications appear as popups. All messages remain available in notification history. Changes save automatically."; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 16
                Text { text: "Show notification popups"; color: Theme.text; font.pixelSize: 16; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                Switch { objectName: "notificationSetting_enabled"; checked: root.preferences.enabled; enabled: !root.working; Accessible.name: "Show notification popups"; onClicked: root.save({enabled:checked}) }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 16
                Text { text: "Auto-dismiss after"; color: Theme.text; font.pixelSize: 15; Layout.fillWidth: true }
                TouchField {
                    objectName: "notificationDurationField"
                    Layout.preferredWidth: 170; implicitHeight: 54; valuePixelSize: 22
                    value: String(root.preferences.durationMs/1000); unit: "s"; enabled: !root.working
                    Accessible.name: "Notification duration "+value+" seconds"
                    onClicked: root.control.number("Notification duration (s)",root.preferences.durationMs/1000,1,60,false,function(value){root.save({durationMs:Math.round(value*1000)})})
                }
            }
            Repeater {
                model: [
                    {key:"showInfo",label:"Information popups",description:"Routine activity and successful operations.",heading:"POPUP TYPES"},
                    {key:"showWarnings",label:"Warning popups",description:"Conditions that may need your attention."},
                    {key:"showErrors",label:"Error popups",description:"Failed operations and reported faults."},
                    {key:"showProgress",label:"Show countdown bar",description:"Display the time remaining before each popup disappears.",heading:"BEHAVIOUR"},
                    {key:"pauseOnHover",label:"Pause while hovered",description:"Keep a popup visible while the mouse pointer is over it."}
                ]
                ColumnLayout {
                    id: option
                    required property var modelData
                    Layout.fillWidth: true; spacing: 8
                    Text { visible: Boolean(option.modelData.heading); text: option.modelData.heading || ""; color: Theme.muted; font.pixelSize: 11; font.letterSpacing: 1.2; Layout.topMargin: 8 }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 16
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: option.modelData.label; color: Theme.text; font.pixelSize: 15; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                            Text { text: option.modelData.description; color: Theme.muted; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        }
                        Switch {
                            objectName: "notificationSetting_"+option.modelData.key
                            checked: root.preferences[option.modelData.key]; enabled: !root.working
                            Accessible.name: option.modelData.label
                            onClicked: { var values={}; values[option.modelData.key]=checked; root.save(values) }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                ActionButton {
                    objectName: "notificationTestButton"; text: "Test popup"; iconName: "bell"
                    enabled: root.preferences.enabled && (root.preferences.showInfo || root.preferences.showWarnings || root.preferences.showErrors)
                    onClicked: {
                        var level=root.preferences.showInfo ? "info" : root.preferences.showWarnings ? "warning" : "error"
                        root.control.notify("This is how notifications will appear.",level==="error",level)
                    }
                }
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "notificationDefaultsButton"; text: "Reset defaults"; enabled: !root.working; onClicked: root.save({enabled:true,showInfo:true,showWarnings:true,showErrors:true,durationMs:3000,showProgress:true,pauseOnHover:false}) }
            }
        }
    }
}
