import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    readonly property var update: control.hostSettings.updates || ({})
    readonly property bool moving: Boolean(control.data.busy) || Boolean(control.data.stopping) || Boolean(control.status.busy) || control.reportedMoving || ["running","cancelling"].indexOf(control.run.state)>=0
    property bool checkedThisVisit: false
    onVisibleChanged: {if(!visible) checkedThisVisit=false}
    function checkForUpdates() {checkedThisVisit=true;control.send("software_update_check")}
    Timer {
        interval: 200
        running: root.visible && backend.serviceConnected && Boolean(root.update.repository) && !root.checkedThisVisit && !root.update.busy && !root.update.checking && !Boolean((control.hostSettings.firmware || {}).active)
        onTriggered: root.checkForUpdates()
    }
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
            Text { objectName: "softwareUpdateLatestCommit"; text: "Latest checked commit on "+(root.update.branch || "main")+": "+(root.update.latestCommit ? root.update.latestCommit.substring(0,12) : "—"); color: Theme.muted; font.pixelSize: 15; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: comparisonBody.implicitHeight+24; radius: 9
                color: root.update.comparison==="update_available" ? Theme.accentSurface : Theme.inset
                ColumnLayout {
                    id: comparisonBody; anchors.fill: parent; anchors.margins: 12; spacing: 6
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        BusyIndicator { running: Boolean(root.update.checking); visible: running; Layout.preferredWidth: 24; Layout.preferredHeight: 24 }
                        Text {
                            objectName: "softwareUpdateComparison"; Layout.fillWidth: true; font.pixelSize: 18; wrapMode: Text.WordWrap
                            color: root.update.comparison==="update_available" ? Theme.accent : root.update.comparison==="error" ? Theme.amber : Theme.text
                            text: root.update.checking ? "Checking GitHub…" : root.update.comparison==="up_to_date" ? "Up to date" : root.update.comparison==="update_available" ? "Update available" : root.update.comparison==="installed_unknown" ? "Installed version unknown" : root.update.comparison==="error" ? "Could not check for updates" : "Not checked yet"
                        }
                    }
                    Text {
                        Layout.fillWidth: true; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap
                        text: root.update.comparison==="up_to_date" ? "The installed commit matches "+root.update.branch+"." : root.update.comparison==="update_available" ? root.update.branch+" has a different commit from the installed version." : root.update.comparison==="installed_unknown" ? "No installed GitHub revision has been recorded yet. A successful GitHub installation will record it for future comparisons." : "Check GitHub to compare the latest branch revision with this instrument."
                    }
                    Text { visible: Boolean(root.update.checkedAt); text: "Last successful check: "+(root.update.checkedAt ? Qt.formatDateTime(new Date(root.update.checkedAt),"dd MMM yyyy hh:mm") : ""); color: Theme.muted; font.pixelSize: 12 }
                }
            }
            Text { objectName: "softwareUpdateCheckError"; visible: Boolean(root.update.checkError); text: root.update.checkError || ""; color: Theme.amber; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { visible: Boolean(root.update.reason); text: root.update.reason || ""; color: Theme.amber; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                BusyIndicator { running: Boolean(root.update.busy); visible: running; Layout.preferredWidth: 32; Layout.preferredHeight: 32 }
                Text { text: root.update.message || "Ready to update"; color: Theme.text; font.pixelSize: 16; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            }
            Text { visible: Boolean(root.update.error); text: root.update.error || ""; color: Theme.danger; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Text { objectName: "softwareUpdateMotionHint"; visible: root.moving || root.control.standstillPending; text: root.moving ? "Stop the instrument and recipe before updating." : "Waiting for velocity to stay within ±" + root.control.standstillTolerance + " " + control.motionUnits.velocity + " for " + ((root.control.config.standstill_settle_ms || 1000)/1000) + " s."; color: Theme.amber; font.pixelSize: 15; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true; spacing: 12
                ActionButton {
                    objectName: "softwareUpdateButton"; text: root.update.busy ? "Updating…" : "Update from GitHub"; primary: true
                    enabled: backend.serviceConnected && Boolean(root.update.available) && !root.update.busy && !root.update.checking && !root.moving && !control.standstillPending && !Boolean(control.storageSettings.busy) && !Boolean((control.hostSettings.firmware || {}).active)
                    onClicked: control.confirm("Install latest RCOM update?", "The instrument must be stopped. RCOM will download the latest source from " + root.update.branch + " and restart. Instrument settings, recipes and camera profiles are preserved.", "Install update", function(){ control.send("software_update") })
                }
                ActionButton { objectName: "softwareUpdateRefreshButton"; text: root.update.checking ? "Checking…" : "Check for updates"; enabled: backend.serviceConnected && !root.update.busy && !root.update.checking && !Boolean((control.hostSettings.firmware || {}).active); onClicked: root.checkForUpdates() }
            }
            Text { text: "An internet connection is required. After restarting, recover the instrument connection before running motion."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        }
    }
}
