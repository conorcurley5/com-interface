import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property var host: control.hostSettings
    property var network: control.networkSettings
    property var networks: network.networks || []
    property string selectedSsid: ""
    property var selected: networks.filter(function(n){return n.ssid===root.selectedSsid})[0] || null
    property string password: ""
    property bool working: Boolean(host.busy) || !backend.serviceConnected
    onVisibleChanged: { if(!visible) password="" }
    function send(action,params) {
        var data=params || {}; if(data.interface===undefined) data.interface=network.interface
        control.send(action,data)
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 12
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Text { text: root.network.connection && root.network.connection!=="--" ? "Connected · "+root.network.connection : "Wi-Fi networks"; color: Theme.text; font.pixelSize: 16; Layout.fillWidth: true; elide: Text.ElideRight }
            Repeater {
                model: root.network.interfaces || []
                ActionButton { required property string modelData; text: modelData; primary: modelData===root.network.interface; implicitHeight: 46; enabled: !root.working; onClicked: root.send("network_scan",{interface:modelData}) }
            }
            ActionButton {
                objectName: "wifiRadioButton"; text: root.network.enabled ? "Turn Wi-Fi off" : "Turn Wi-Fi on"; implicitHeight: 46
                enabled: Boolean(root.network.available) && !root.working
                onClicked: root.send("network_radio",{enabled:!root.network.enabled})
            }
            ActionButton { objectName: "wifiScanButton"; text: root.host.busy ? "Working…" : "Scan"; primary: true; implicitHeight: 46; enabled: Boolean(root.network.available) && Boolean(root.network.enabled) && !root.working; onClicked: root.send("network_scan") }
        }
        Text {
            text: root.host.error || root.network.reason || (!root.network.enabled ? "Wi-Fi is switched off." : root.network.address ? "IP address · "+root.network.address : "Select a network to connect.")
            color: root.host.error ? Theme.danger : Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
        }
        Panel {
            objectName: "networkCombinedPanel"
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                anchors.fill: parent; spacing: 0
                Item {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    ListView {
                        id: networkList; anchors.fill: parent; anchors.margins: 14; clip: true; spacing: 8
                        model: root.network.enabled ? root.networks : []
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Button {
                            id: row
                            required property var modelData
                            required property int index
                            width: ListView.view.width; height: 76
                            objectName: "wifiNetwork_"+index
                            enabled: !root.working
                            onClicked: { root.selectedSsid=modelData.ssid; root.password="" }
                            background: Rectangle { color: root.selectedSsid===row.modelData.ssid ? Theme.accentSurface : row.down ? Theme.raised : Theme.inset; radius: 9; border.width: 1; border.color: root.selectedSsid===row.modelData.ssid ? Theme.accent : "transparent" }
                            contentItem: RowLayout {
                                spacing: 12
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 5
                                    Text { text: row.modelData.ssid; color: Theme.text; font.pixelSize: 17; elide: Text.ElideRight; Layout.fillWidth: true }
                                    Text { text: (row.modelData.active ? "Connected · " : "")+row.modelData.security; color: row.modelData.active ? Theme.accent : Theme.muted; font.pixelSize: 12 }
                                }
                                Row {
                                    spacing: 3; height: 24
                                    Repeater {
                                        model: 4
                                        Rectangle { required property int index; width: 5; height: 6+index*6; y: 24-height; radius: 1; color: row.modelData.strength >= (index+1)*25 ? Theme.accent : Theme.line }
                                    }
                                }
                                Text { text: row.modelData.strength+"%"; color: Theme.muted; font.pixelSize: 13; Layout.preferredWidth: 40 }
                            }
                        }
                        Text { anchors.centerIn: parent; width: parent.width-30; text: root.network.enabled ? "No visible networks. Tap Scan to refresh." : "Enable Wi-Fi to see networks."; visible: networkList.count===0; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter }
                    }
                }
                VerticalDivider { objectName: "networkPanelDivider" }
                Item {
                    Layout.preferredWidth: root.width<800 ? 300 : 330; Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 20; spacing: 12
                        Flickable {
                            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; contentHeight: connectionBody.implicitHeight
                            ScrollBar.vertical: ScrollBar { }
                            ColumnLayout {
                                id: connectionBody; width: parent.width; spacing: 14
                                Text { text: root.selected ? root.selected.ssid : "Connect to Wi-Fi"; color: Theme.text; font.pixelSize: 23; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                                Text { text: root.selected ? root.selected.security+" · "+root.selected.strength+"% signal" : "Choose a network from the list."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                Text { visible: Boolean(root.selected); text: root.selected ? root.selected.bssid : ""; color: Theme.muted; font.pixelSize: 12 }
                                TouchField {
                                    objectName: "wifiPasswordField"; Layout.fillWidth: true; implicitHeight: 54; valuePixelSize: 20
                                    visible: Boolean(root.selected) && root.selected.security!=="Open" && !root.selected.active
                                    value: root.password.length ? "••••••••" : "Password"; enabled: !root.working
                                    onClicked: control.textEntry("Wi-Fi password",root.password,64,true,function(value){root.password=value})
                                }
                                Text {
                                    visible: Boolean(root.selected) && !root.selected.active && root.selected.security!=="Open"
                                    text: "Leave the password empty to use a saved connection. Enterprise networks need an existing administrator profile."
                                    color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                }
                                Text { text: root.host.notice || "Connections are saved for automatic reconnection."; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            ActionButton {
                                objectName: "wifiConnectButton"; Layout.fillWidth: true; implicitWidth: 120; padding: 10
                                text: root.selected && root.selected.active ? "Connected" : "Connect"; primary: true
                                enabled: Boolean(root.selected) && !root.selected.active && Boolean(root.network.enabled) && !root.working
                                onClicked: { root.send("network_connect",{bssid:root.selected.bssid,password:root.password}); root.password="" }
                            }
                            ActionButton {
                                objectName: "wifiDisconnectButton"; Layout.fillWidth: true; implicitWidth: 130; padding: 10; text: "Disconnect"; destructive: true
                                enabled: root.networks.some(function(n){return n.active}) && !root.working
                                onClicked: root.send("network_disconnect")
                            }
                        }
                    }
                }
            }
        }
    }
}
