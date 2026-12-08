import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property var storage: control.storageSettings
    property var local: storage.local || ({entries:[]})
    property var usb: storage.usb || ({entries:[]})
    property var volumes: storage.volumes || []
    property var volume: volumes.filter(function(v){return v.device===root.storage.device})[0] || null
    property var localSelection: []
    property var usbSelection: []
    property string localPath: local.path || ""
    property string usbPath: usb.path || ""
    property bool working: Boolean(storage.busy) || !backend.serviceConnected
    property var progress: storage.progress || ({done:0,total:0,count:0,files:0})
    property bool ready: false
    Component.onCompleted: ready=true
    onVisibleChanged: {if(ready && !visible) mediaViewer.close()}
    onLocalPathChanged: {localSelection=[];if(ready && mediaViewer.sourceSide==="local") mediaViewer.close()}
    onUsbPathChanged: {usbSelection=[];if(ready && mediaViewer.sourceSide==="usb") mediaViewer.close()}
    onStorageChanged: {
        localSelection=localSelection.filter(function(name){return (root.local.entries || []).some(function(e){return e.name===name})})
        usbSelection=usbSelection.filter(function(name){return (root.usb.entries || []).some(function(e){return e.name===name})})
        if(ready && mediaViewer.visible) {
            var entries=mediaViewer.sourceSide==="local" ? root.local.entries : root.usb.entries
            if(!(entries || []).some(function(entry){return entry.previewUrl===mediaViewer.sourceUrl})) mediaViewer.close()
        }
    }
    function browse(side,path,category,device) {
        var params={side:side,path:path}
        if(category!==undefined) params.category=category
        if(device!==undefined) params.device=device
        control.send("storage_browse",params)
    }
    function choose(side,name,folder) {
        var location=side==="local" ? local : usb
        if(folder) { browse(side,(location.relative ? location.relative+"/" : "")+name); return }
        var values=(side==="local" ? localSelection : usbSelection).slice()
        var index=values.indexOf(name)
        if(index>=0) values.splice(index,1); else values.push(name)
        if(side==="local") localSelection=values; else usbSelection=values
    }
    function up(side) {
        var parts=(side==="local" ? local.relative : usb.relative).split("/"); parts.pop()
        browse(side,parts.join("/"))
    }
    function preview(side) {
        var browser=side==="local" ? localBrowser : usbBrowser
        if(browser.previewEntry) mediaViewer.open(browser.previewEntry,side)
    }
    function folder(side) {
        control.textEntry("New folder name","",100,false,function(value){control.send("storage_mkdir",{side:side,name:value})})
    }
    function transfer(side,mode) {
        var params={direction:side==="local" ? "export" : "import",mode:mode,names:side==="local" ? localSelection.slice() : usbSelection.slice(),
            context:{category:storage.category,local:local.relative || "",usb:usb.relative || "",device:storage.device,uuid:root.volume ? root.volume.uuid || "" : ""}}
        if(mode==="move") control.confirm("Move selected files?","Move "+params.names.length+" file(s) to "+(side==="local" ? "USB" : "local storage")+"? Source files are removed after the destination is verified.","Move files",function(){control.send("storage_transfer",params)})
        else control.send("storage_transfer",params)
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 10
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Text { text: (root.storage.root || "Local storage")+" · "+localBrowser.size((root.storage.capacity || {}).free || 0)+" free"; color: Theme.muted; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true }
            SelectField {
                id: usbChoice; objectName: "storageDeviceChoice"; Layout.preferredWidth: 230; implicitHeight: 44
                model: root.volumes; textRole: "label"; enabled: !root.working && root.volumes.length>0
                currentIndex: root.volumes.findIndex(function(v){return v.device===root.storage.device})
                onActivated: root.browse("usb","",undefined,root.volumes[currentIndex].device)
                contentItem: Text { text: usbChoice.currentText || "No USB drive"; font.pixelSize: 14; color: Theme.text; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight; leftPadding: 12; rightPadding: 26 }
                background: Rectangle { color: Theme.raised; radius: 8; border.color: Theme.line }
                delegate: ItemDelegate {
                    required property var modelData
                    width: usbChoice.width
                    contentItem: Text { text: modelData.label+" · "+modelData.filesystem; color: Theme.text; font.pixelSize: 14; elide: Text.ElideRight }
                    background: Rectangle { color: highlighted ? Theme.accentSurface : Theme.surface }
                }
                popup: Popup {
                    y: usbChoice.height+4; width: usbChoice.width; implicitHeight: Math.min(240,contentItem.implicitHeight+12); padding: 6
                    background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 8 }
                    contentItem: ListView { clip: true; implicitHeight: contentHeight; model: usbChoice.delegateModel; currentIndex: usbChoice.highlightedIndex; ScrollBar.vertical: ScrollBar { } }
                }
            }
            ActionButton { objectName: "storageMountButton"; text: root.volume && root.volume.mounted ? "Unmount" : "Mount"; implicitHeight: 44; implicitWidth: 120; enabled: Boolean(root.volume) && !root.working; onClicked: control.send(root.volume.mounted ? "storage_unmount" : "storage_mount",{device:root.volume.device}) }
            ActionButton { objectName: "storageRefreshButton"; text: "Refresh"; implicitHeight: 44; implicitWidth: 110; enabled: !root.working; onClicked: control.send("storage_refresh") }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 6
            Repeater {
                model: [{key:"recipes",label:"Recipes"},{key:"videos",label:"Videos"},{key:"images",label:"Images"},{key:"diagnostics",label:"Diagnostics"}]
                ActionButton {
                    required property var modelData
                    objectName: "storageCategory_"+modelData.key
                    text: modelData.label; primary: root.storage.category===modelData.key; implicitHeight: 42; padding: 10; font.pixelSize: 14
                    enabled: !root.working; onClicked: root.browse("local","",modelData.key)
                }
            }
            Item { Layout.fillWidth: true }
            ActionButton { objectName: "storageDiagnosticsButton"; text: "Save diagnostics"; implicitHeight: 42; font.pixelSize: 14; enabled: !root.working; onClicked: control.send("storage_diagnostics") }
        }
        Panel {
            objectName: "storageCombinedPanel"
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                anchors.fill: parent; spacing: 0
                StorageBrowser {
                    id: localBrowser; Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 1
                    heading: "Local · "+(root.storage.category || "recipes"); location: root.localPath; relative: root.local.relative || ""
                    entries: root.local.entries || []; selected: root.localSelection; working: root.working
                    canTransfer: Boolean(root.usb.path) && Boolean(root.usb.writable); canCreate: root.storage.category!=="recipes"
                    side: "local"; destination: "USB"
                    onEntryRequested: function(name,folder){root.choose("local",name,folder)}
                    onUpRequested: root.up("local")
                    onFolderRequested: root.folder("local")
                    onCopyRequested: root.transfer("local","copy")
                    onMoveRequested: root.transfer("local","move")
                    onPreviewRequested: root.preview("local")
                }
                VerticalDivider { objectName: "storagePanelDivider" }
                StorageBrowser {
                    id: usbBrowser
                    Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 1
                    heading: "USB"+(root.volume ? " · "+root.volume.label : ""); location: root.usbPath; relative: root.usb.relative || ""
                    entries: root.usb.entries || []; selected: root.usbSelection; working: root.working
                    canTransfer: Boolean(root.usb.path); canCreate: Boolean(root.usb.writable)
                    canMove: Boolean(root.usb.writable)
                    side: "usb"; destination: "local"
                    emptyMessage: root.usb.error || (root.storage.busy ? "Reading USB volume…" : root.usbPath ? "This folder is empty" : "Select and mount a USB volume")
                    onEntryRequested: function(name,folder){root.choose("usb",name,folder)}
                    onUpRequested: root.up("usb")
                    onFolderRequested: root.folder("usb")
                    onCopyRequested: root.transfer("usb","copy")
                    onMoveRequested: root.transfer("usb","move")
                    onPreviewRequested: root.preview("usb")
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true; font.pixelSize: 12; wrapMode: Text.WordWrap
                text: root.storage.error || root.usb.error || (root.storage.busy && root.progress.count ? root.progress.files+"/"+root.progress.count+" files · "+localBrowser.size(root.progress.done)+" / "+localBrowser.size(root.progress.total)+" · "+(root.progress.name || "") : root.storage.notice || (root.volume && root.volume.reason) || root.storage.reason || (root.local.truncated || root.usb.truncated ? "Showing the first 500 entries in each folder." : "Tap files to select; tap folders to open. Select one image or video to preview. Unmount USB before unplugging."))
                color: root.storage.error || root.usb.error ? Theme.danger : Theme.muted
            }
            ActionButton { objectName: "storageCancelButton"; visible: Boolean(root.storage.busy) && root.progress.count>0; text: "Cancel transfer"; implicitHeight: 40; font.pixelSize: 14; onClicked: control.send("storage_cancel") }
        }
    }
    MediaPreview { id: mediaViewer; control: root.control }
}
