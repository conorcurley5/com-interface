import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    readonly property var firmware: control.hostSettings.firmware || ({})
    readonly property bool choosing: firmware.phase==="bootloader" || firmware.phase==="flash_failed"
    readonly property bool moving: Boolean(control.data.busy) || Boolean(control.data.stopping) || Boolean(control.status.busy) || control.reportedMoving || control.run.state==="running"
    property string selectedId: ""
    // Keep an explicit selection by USB identity; never default to the first port.
    onFirmwareChanged: { if(!(firmware.ports || []).some(function(p){return p.id===root.selectedId})) selectedId="" }
    Flickable {
        anchors.fill: parent; anchors.margins: 22; contentHeight: body.implicitHeight; clip: true
        ScrollBar.vertical: ScrollBar { }
        ColumnLayout {
            id: body; width: parent.width; spacing: 16
            Text { text: "Update the RCOM module over USB. Download and build first, then follow the button sequence and select the module to flash."; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { text: (root.firmware.repository || "Firmware repository not configured") + "\nBranch: " + (root.firmware.branch || "—"); color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
            Text { visible: Boolean(root.firmware.commit); text: "Staged commit: " + String(root.firmware.commit || "").substring(0,12); color: Theme.muted; font.pixelSize: 14 }
            Text { visible: Boolean(root.firmware.reason); text: root.firmware.reason || ""; color: Theme.amber; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                BusyIndicator { running: Boolean(root.firmware.busy); visible: running; Layout.preferredWidth: 30; Layout.preferredHeight: 30 }
                Text { text: root.firmware.message || "Ready to download firmware"; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            }
            Text { visible: Boolean(root.firmware.error); text: root.firmware.error || ""; color: Theme.danger; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            ActionButton {
                objectName: "firmwarePrepareButton"; text: "Download & build firmware"; primary: true; visible: !root.firmware.active
                enabled: backend.serviceConnected && Boolean(root.firmware.available) && !root.firmware.busy && !root.moving && !root.control.standstillPending && !Boolean((root.control.hostSettings.updates || {}).busy) && !root.control.storageSettings.busy
                onClicked: root.control.confirm("Prepare module firmware update?", "Confirm the instrument is physically stopped. Instrument control will be locked during the update. Once the module enters bootloader mode, software Stop is unavailable; physical emergency stopping remains independent.", "Instrument stopped — continue", function(){root.control.send("firmware_prepare",{physicalStopped:true})})
            }
            ActionButton {
                objectName: "firmwareCancelButton"; text: "Cancel download/build"
                visible: Boolean(root.firmware.active) && (root.firmware.phase==="preparing" || root.firmware.phase==="cancelling")
                enabled: backend.serviceConnected && root.firmware.phase==="preparing" && !root.firmware.serialPaused
                onClicked: root.control.send("firmware_cancel")
            }
            ColumnLayout {
                visible: root.choosing; Layout.fillWidth: true; spacing: 12
                Text { objectName: "firmwareBootInstructions"; text: "1. Press and hold RST + BOOT together.\n2. Release RST first, keeping BOOT held.\n3. Release BOOT.\n4. Refresh devices and select the RCOM module below."; color: Theme.text; font.pixelSize: 17; lineHeight: 1.25; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                RowLayout {
                    Layout.fillWidth: true; spacing: 12
                    SelectField {
                        id: ports; objectName: "firmwarePortChoice"; Layout.fillWidth: true; implicitHeight: 52
                        model: root.firmware.ports || []; textRole: "label"
                        currentIndex: (root.firmware.ports || []).findIndex(function(p){return p.id===root.selectedId})
                        enabled: backend.serviceConnected && !root.firmware.busy
                        onActivated: root.selectedId=root.firmware.ports[currentIndex].id
                        contentItem: Text { text: ports.currentText || "Select the RCOM module"; color: Theme.text; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight; leftPadding: 12; rightPadding: 28 }
                        background: Rectangle { radius: 9; color: Theme.background; border.color: Theme.line }
                        delegate: ItemDelegate {
                            id: option; required property var modelData; required property int index
                            objectName: "firmwarePortOption"+index; width: ports.width; height: 58
                            contentItem: Text { text: option.modelData.label; color: Theme.text; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                            background: Rectangle { color: option.highlighted ? Theme.accentSurface : Theme.surface }
                        }
                        popup: Popup {
                            y: ports.height+4; width: ports.width; implicitHeight: Math.min(230,contentItem.implicitHeight+12); padding: 6
                            background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 9 }
                            contentItem: ListView { clip: true; implicitHeight: contentHeight; model: ports.delegateModel; currentIndex: ports.highlightedIndex; ScrollBar.vertical: ScrollBar { } }
                        }
                    }
                    ActionButton { objectName: "firmwarePortsButton"; text: "Refresh devices"; enabled: backend.serviceConnected && !root.firmware.busy; onClicked: {root.selectedId=""; root.control.send("firmware_ports")} }
                }
                ActionButton {
                    objectName: "firmwareFlashButton"; text: "Flash selected module"; primary: true
                    enabled: backend.serviceConnected && Boolean(root.firmware.available) && !root.firmware.busy && Boolean(root.selectedId)
                    onClicked: {
                        var selected=root.selectedId
                        var port=root.firmware.ports.find(function(p){return p.id===selected})
                        root.control.confirm("Flash this RCOM module?", "Install the staged firmware on " + port.label + ". Keep power and USB connected until uploading finishes.", "Flash module", function(){root.control.send("firmware_flash",{portId:selected})})
                    }
                }
            }
            ColumnLayout {
                visible: root.firmware.phase==="reset"; Layout.fillWidth: true; spacing: 12
                Text { text: "Press and release RST only. Leave BOOT released so the new firmware starts, then reconnect."; color: Theme.text; font.pixelSize: 17; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                ActionButton { objectName: "firmwareReconnectButton"; text: "RST pressed — reconnect"; primary: true; enabled: backend.serviceConnected && !root.firmware.busy; onClicked: root.control.send("firmware_reconnect") }
            }
            Text { visible: Boolean(root.firmware.serialPaused); text: "The module's serial connection is reserved for flashing. Software motion and Stop are unavailable until the module restarts."; color: Theme.amber; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            ActionButton {
                objectName: "firmwareExitButton"; text: "Close update flow"; visible: Boolean(root.firmware.active)
                enabled: backend.serviceConnected && !root.firmware.busy
                onClicked: root.control.confirm("Close firmware update?", "Press RST only to return the module to normal operation if needed. RCOM will reconnect, and operator recovery will be required before motion.", "Close update flow", function(){root.control.send("firmware_exit")})
            }
            Text { visible: Boolean(root.firmware.log); text: "UPDATE LOG"; color: Theme.muted; font.pixelSize: 12; font.letterSpacing: 1.2 }
            Text { objectName: "firmwareUpdateLog"; visible: Boolean(root.firmware.log); text: root.firmware.log || ""; textFormat: Text.PlainText; color: Theme.muted; font.family: Qt.platform.os==="osx" ? "Menlo" : "DejaVu Sans Mono"; font.pixelSize: 12; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
        }
    }
}
