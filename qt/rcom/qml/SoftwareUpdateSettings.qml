import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    readonly property var update: control.hostSettings.updates || ({})
    readonly property bool moving: Boolean(control.data.busy) || Boolean(control.data.stopping) || Boolean(control.status.busy) || control.reportedMoving || ["running","cancelling"].indexOf(control.run.state)>=0
    Flickable {
        anchors.fill: parent; anchors.margins: 22; contentHeight: body.implicitHeight; clip: true
        ScrollBar.vertical: ScrollBar { }
        ColumnLayout {
            id: body; width: parent.width; spacing: 18
            Text { text: "Download and install the latest RCOM source from GitHub. The display will close briefly and reopen when installation finishes."; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { text: "Repository"; color: Theme.muted; font.pixelSize: 13 }
            Text { text: root.update.repository || "Not configured"; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
            Text { text: "Branch: " + (root.update.branch || "—"); color: Theme.muted; font.pixelSize: 15 }
            Text { text: "Last installed GitHub commit: " + (root.update.installedCommit ? root.update.installedCommit.substring(0,12) : "—"); color: Theme.muted; font.pixelSize: 15 }
            Text { visible: Boolean(root.update.reason); text: root.update.reason || ""; color: Theme.amber; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                BusyIndicator { running: Boolean(root.update.busy); visible: running; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
                Text { text: root.update.message || "Ready to update"; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            }
            Text { visible: Boolean(root.update.error); text: root.update.error || ""; color: Theme.danger; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { objectName: "softwareUpdateMotionHint"; visible: root.moving || root.control.standstillPending; text: root.moving ? "Stop the instrument and recipe before updating." : "Waiting for speed to stay within ±" + root.control.standstillTolerance + " drive units for " + ((root.control.config.standstill_settle_ms || 1000)/1000) + " s."; color: Theme.amber; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                ActionButton {
                    objectName: "softwareUpdateButton"; text: root.update.busy ? "Updating…" : "Update from GitHub"; primary: true
                    enabled: backend.serviceConnected && Boolean(root.update.available) && !root.update.busy && !root.moving && !control.standstillPending && !Boolean(control.storageSettings.busy) && !Boolean((control.hostSettings.firmware || {}).active)
                    onClicked: control.confirm("Install latest RCOM update?", "The instrument must be stopped. RCOM will download the latest source from " + root.update.branch + " and restart. Instrument settings, recipes and camera profiles are preserved.", "Install update", function(){ control.send("software_update") })
                }
                ActionButton { objectName: "softwareUpdateRefreshButton"; text: "Refresh status"; enabled: backend.serviceConnected && !root.update.busy; onClicked: control.send("software_update_refresh") }
            }
            Text { text: "An internet connection is required. After restarting, recover the instrument connection before running motion."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        }
    }
}
