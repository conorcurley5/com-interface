import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property string section: "current"
    readonly property var service: control.hostSettings.sessions || ({})
    property string selectedId: ""
    property string module: "all"
    property string severity: "all"
    property string search: ""
    property int before: 0
    property real historyBefore: 0
    property string usbDevice: ""
    readonly property var usbVolumes: (control.storageSettings.volumes || []).filter(function(v){return v.mounted && !v.readonly && Boolean(v.mount)})
    readonly property var usbVolume: usbVolumes.filter(function(v){return v.device===root.usbDevice})[0] || usbVolumes[0] || null
    readonly property bool history: section==="history"
    readonly property var selected: history ? (service.history || []).filter(function(s){return s.id===root.selectedId})[0] || null : service.current || null
    readonly property bool viewing: visible && control.page===3 && section!=="health"
    function date(value) {return value ? Qt.formatDateTime(new Date(value),"dd MMM yyyy  HH:mm:ss") : "—"}
    function size(value) {return value>=1073741824 ? (value/1073741824).toFixed(2)+" GB" : ((value || 0)/1048576).toFixed(1)+" MB"}
    function refresh(older) {
        if(!viewing || !backend.serviceConnected || service.busy) return
        if(!older) before=0
        var id=history ? selectedId : service.currentId || ""
        control.send("sessions_query",{sessionId:id,module:module,level:severity,text:search,before:before,historyBefore:historyBefore})
    }
    onViewingChanged: if(viewing) refresh(false)
    onSectionChanged: {selectedId=""; before=0; historyBefore=0; Qt.callLater(function(){root.refresh(false)})}
    Connections {
        target: backend
        function onChanged() {
            if(root.history && !root.selectedId && (root.service.history || []).length) {
                root.selectedId=root.service.history[0].id
                Qt.callLater(function(){root.refresh(false)})
            }
        }
    }
    Timer { interval: 2000; repeat: true; running: root.viewing && !root.history && root.before===0; onTriggered: root.refresh(false) }
    ActivitySettings { control: root.control; section: "health"; anchors.fill: parent; visible: root.section==="health" }
    ColumnLayout {
        anchors.fill: parent; spacing: 12; visible: root.section!=="health"
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            SelectField { objectName: "sessionModuleFilter"; Layout.fillWidth: true; implicitWidth: 0; model: ["All modules"].concat(root.service.modules || ["control","camera","console","update","kernel","network","storage","system"]); onActivated: {root.module=currentIndex===0 ? "all" : currentText; root.refresh(false)} }
            SelectField { objectName: "sessionLevelFilter"; Layout.preferredWidth: 145; model: ["All levels","info","warning","error","debug"]; onActivated: {root.severity=currentIndex===0 ? "all" : currentText; root.refresh(false)} }
            ActionButton { objectName: "sessionRefreshButton"; text: "Refresh"; implicitWidth: 100; enabled: backend.serviceConnected && !root.service.busy; onClicked: root.refresh(false) }
        }
        RowLayout {
            Layout.fillWidth: true
            TouchField { objectName: "sessionSearchField"; Layout.fillWidth: true; implicitHeight: 44; value: root.search || "Search messages"; valuePixelSize: 15; onClicked: control.textEntry("Search session messages",root.search,120,false,function(value){root.search=value;root.refresh(false)},true) }
            ActionButton { text: "Clear"; visible: Boolean(root.search); implicitHeight: 44; onClicked: {root.search="";root.refresh(false)} }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            SelectField { objectName: "sessionUsbChoice"; Layout.fillWidth: true; implicitWidth: 0; visible: root.usbVolumes.length>0; model: root.usbVolumes; textRole: "label"; currentIndex: root.usbVolume ? root.usbVolumes.findIndex(function(v){return v.device===root.usbVolume.device}) : -1; enabled: !root.service.exportBusy; onActivated: root.usbDevice=root.usbVolumes[currentIndex].device }
            Text { visible: !root.usbVolumes.length; Layout.fillWidth: true; text: "Mount a writable USB drive in Storage to export."; color: Theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap }
            ActionButton { objectName: "sessionUsbStorageButton"; visible: !root.usbVolumes.length; text: "Storage"; implicitHeight: 44; implicitWidth: 90; padding: 8; onClicked: {control.page=2;control.send("storage_refresh")} }
            ActionButton { objectName: "sessionExportButton"; text: "Export to USB"; primary: true; implicitHeight: 44; implicitWidth: 140; padding: 10; font.pixelSize: 14; enabled: backend.serviceConnected && Boolean(root.usbVolume) && Boolean(root.selected) && !root.service.exportBusy && !control.storageSettings.busy; onClicked: control.send("sessions_export",{sessionId:root.history ? root.selectedId : root.service.currentId,device:root.usbVolume.device,uuid:root.usbVolume.uuid || ""}) }
            ActionButton { objectName: "sessionExportCancel"; text: "Cancel"; visible: Boolean(root.service.exportBusy); implicitWidth: 80; implicitHeight: 44; padding: 8; onClicked: control.send("storage_cancel") }
        }
        RowLayout {
            visible: Boolean(root.service.exportBusy); Layout.fillWidth: true; spacing: 8
            BusyIndicator { running: parent.visible; implicitWidth: 24; implicitHeight: 24 }
            Text { text: (root.service.exportPhase || "Preparing export")+" · "+(root.service.exportDone || 0)+" / "+(root.service.exportTotal || 0)+" entries"; color: Theme.muted; font.pixelSize: 12; Layout.fillWidth: true }
        }
        Text { Layout.fillWidth: true; text: root.service.loggingError || root.service.error || root.service.exportError || root.service.exportNotice || (!root.service.available ? "Session logging is unavailable" : root.service.journalStatus || ""); color: root.service.loggingError || root.service.error || root.service.exportError || !root.service.available ? Theme.danger : Theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap }
        Panel {
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                anchors.fill: parent; spacing: 0
                ColumnLayout {
                    objectName: "sessionHistoryPane"
                    visible: root.history; Layout.minimumWidth: 190; Layout.preferredWidth: 190; Layout.maximumWidth: 190; Layout.fillWidth: false; Layout.fillHeight: true
                    ListView {
                        objectName: "sessionHistoryList"; Layout.fillWidth: true; Layout.fillHeight: true; Layout.margins: 12; clip: true; spacing: 6
                        model: root.service.history || []
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Button {
                            id: sessionRow
                            required property var modelData
                            required property int index
                            objectName: "sessionHistory_"+index
                            width: ListView.view.width; height: 82; padding: 10
                            onClicked: {root.selectedId=modelData.id;root.refresh(false)}
                            background: Rectangle { radius: 7; color: root.selectedId===sessionRow.modelData.id ? Theme.accentSurface : sessionRow.down ? Theme.raised : "transparent" }
                            contentItem: Column {
                                spacing: 6
                                Text { text: root.date(sessionRow.modelData.startedAt); width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 13; color: Theme.text }
                                Text { text: sessionRow.modelData.state; font.pixelSize: 12; color: sessionRow.modelData.state==="interrupted" ? Theme.amber : Theme.muted }
                            }
                        }
                    }
                    ActionButton { text: "Recent sessions"; Layout.fillWidth: true; Layout.margins: 8; implicitWidth: 0; visible: root.historyBefore>0; onClicked: {root.historyBefore=0;root.selectedId="";root.refresh(false)} }
                    ActionButton { text: "Older sessions"; Layout.fillWidth: true; Layout.margins: 8; implicitWidth: 0; visible: Boolean(root.service.historyMore); enabled: !root.service.busy; onClicked: {root.historyBefore=root.service.historyOlderBefore;root.selectedId="";root.refresh(false)} }
                }
                VerticalDivider { visible: root.history }
                ColumnLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.margins: 16; spacing: 10
                    Text { objectName: "sessionSummary"; text: root.history && !root.selected ? "No historical sessions" : (root.history ? "Session · " : "Current boot · ")+root.date((root.selected || {}).startedAt); color: Theme.text; font.pixelSize: 16; Layout.fillWidth: true; elide: Text.ElideRight }
                    Text { visible: Boolean(root.selected); text: "State: "+((root.selected || {}).state || "active")+" · Last activity: "+root.date((root.selected || {}).lastSeenAt); color: Theme.muted; font.pixelSize: 12; Layout.fillWidth: true; elide: Text.ElideRight }
                    ListView {
                        objectName: "sessionEntries"
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 6
                        model: root.service.busy || (root.history && (!root.selectedId || root.selectedId!==root.service.selectedId)) ? [] : root.service.entries || []
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Button {
                            id: logRow
                            required property var modelData
                            width: ListView.view.width; implicitHeight: messageBody.implicitHeight+20; padding: 10
                            onClicked: {detail.heading=modelData.module+" · "+modelData.level;detail.message=modelData.message;detail.fields="Time: "+root.date(modelData.time)+"\n"+modelData.details;detail.open()}
                            background: Rectangle { radius: 7; color: logRow.down ? Theme.raised : Theme.inset }
                            contentItem: ColumnLayout {
                                id: messageBody; spacing: 5
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text { text: logRow.modelData.module+" · "+logRow.modelData.level+" · "+logRow.modelData.kind; color: logRow.modelData.level==="error" ? Theme.danger : logRow.modelData.level==="warning" ? Theme.amber : Theme.accent; font.pixelSize: 11; Layout.fillWidth: true; elide: Text.ElideRight }
                                    Text { text: Qt.formatDateTime(new Date(logRow.modelData.time),"dd MMM HH:mm:ss"); color: Theme.muted; font.pixelSize: 11 }
                                }
                                Text { text: logRow.modelData.message; color: Theme.text; font.pixelSize: 13; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; maximumLineCount: 3; elide: Text.ElideRight }
                            }
                        }
                        Text { anchors.centerIn: parent; visible: parent.count===0; text: root.service.busy ? "Loading logs…" : "No matching log entries"; color: Theme.muted; font.pixelSize: 14 }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Newest first · "+(root.service.entries || []).length+" entries"; color: Theme.muted; font.pixelSize: 12; Layout.fillWidth: true }
                        ActionButton { objectName: "sessionLatestButton"; text: "Latest"; padding: 8; font.pixelSize: 14; implicitHeight: 40; implicitWidth: 80; enabled: !root.service.busy; onClicked: root.refresh(false) }
                        ActionButton { objectName: "sessionOlderButton"; text: "Older"; padding: 8; font.pixelSize: 14; implicitHeight: 40; implicitWidth: 80; enabled: Boolean(root.service.hasMore) && !root.service.busy; onClicked: {root.before=root.service.olderBefore;root.refresh(true)} }
                    }
                }
            }
        }
        Text { Layout.fillWidth: true; text: "1 Hz telemetry · 14 days · 2 GB total budget (1.5 GB sessions + 512 MB journal) · Archive: "+root.size(root.service.usedBytes)+(root.service.dropped ? " · "+root.service.dropped+" log entries dropped" : ""); color: root.service.dropped ? Theme.amber : Theme.muted; font.pixelSize: 11; wrapMode: Text.WordWrap }
    }
    Popup {
        id: detail
        property string heading: ""
        property string message: ""
        property string fields: ""
        parent: Overlay.overlay; anchors.centerIn: parent; width: Math.min(800,control.width-64); height: Math.min(520,control.height-64)
        modal: true; dim: true; padding: 24
        background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 16 }
        ColumnLayout {
            anchors.fill: parent; spacing: 14
            RowLayout { Layout.fillWidth: true; Text { text: detail.heading; color: Theme.text; font.pixelSize: 22; Layout.fillWidth: true } ActionButton { text: "Close"; onClicked: detail.close() } }
            ScrollView { Layout.fillWidth: true; Layout.fillHeight: true; contentWidth: availableWidth; clip: true
                Text { width: parent.width; text: detail.message+"\n\n"+detail.fields; color: Theme.text; font.pixelSize: 14; wrapMode: Text.WrapAnywhere }
            }
        }
    }
    Connections { target: control; function onCloseDialogs() {detail.close()} }
}
