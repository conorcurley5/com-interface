import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    property var network: control.networkSettings
    property var active: (network.networks || []).filter(function(item){return item.active})[0] || null
    Flickable {
        anchors.fill: parent; anchors.margins: 22; clip: true; contentHeight: body.implicitHeight
        ScrollBar.vertical: ScrollBar { }
        ColumnLayout {
            id: body; width: parent.width; spacing: 22
            Repeater {
                model: [
                    {label:"Wi-Fi adapter",value:root.network.interface || "No adapter detected"},
                    {label:"Wi-Fi radio",value:root.network.enabled ? "On" : "Off"},
                    {label:"Connected network",value:root.active ? root.active.ssid : root.network.connection && root.network.connection!=="--" ? root.network.connection : "Disconnected"},
                    {label:"IP address",value:root.network.address || "Not assigned"},
                    {label:"Signal strength",value:root.active ? root.active.strength+"%" : "—"},
                    {label:"Security",value:root.active ? root.active.security : "—"}
                ]
                ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true; spacing: 5
                    Text { text: modelData.label; color: Theme.muted; font.pixelSize: 13 }
                    Text { text: modelData.value; color: Theme.text; font.pixelSize: 18; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                }
            }
            Text { text: root.network.reason || "Choose Wi-Fi to scan for networks or change the connection."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            ActionButton { objectName: "networkStatusRefreshButton"; text: "Refresh status"; enabled: backend.serviceConnected && !control.hostSettings.busy; onClicked: control.send("settings_refresh") }
        }
    }
}
