import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: root
    property string heading: "Files"
    property string location: ""
    property string relative: ""
    property var entries: []
    property var selected: []
    property bool working: false
    property bool canTransfer: false
    property bool canMove: canTransfer
    property bool canCreate: false
    property string destination: "USB"
    property string side: "local"
    property string emptyMessage: location ? "This folder is empty" : "Select and mount a USB volume"
    readonly property var previewEntry: selected.length===1 ? entries.filter(function(entry){return !entry.directory && entry.name===root.selected[0] && Boolean(entry.previewKind) && Boolean(entry.previewUrl)})[0] || null : null
    signal entryRequested(string name, bool folder)
    signal upRequested()
    signal folderRequested()
    signal copyRequested()
    signal moveRequested()
    signal previewRequested()
    function size(bytes) {
        if(bytes>=1073741824) return (bytes/1073741824).toFixed(1)+" GB"
        if(bytes>=1048576) return (bytes/1048576).toFixed(1)+" MB"
        if(bytes>=1024) return (bytes/1024).toFixed(1)+" KB"
        return bytes+" B"
    }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 12; spacing: 8
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            ColumnLayout {
                Layout.fillWidth: true; spacing: 3
                Text { text: root.heading; color: Theme.text; font.pixelSize: 17; font.weight: Font.Medium }
                Text { text: root.location || "No mounted volume"; color: Theme.muted; font.pixelSize: 11; elide: Text.ElideMiddle; Layout.fillWidth: true }
            }
            ActionButton { objectName: "storageUp_"+root.side; text: "Up"; implicitWidth: 54; implicitHeight: 42; padding: 6; enabled: root.relative.length>0 && !root.working; onClicked: root.upRequested() }
            ActionButton { objectName: "storageFolder_"+root.side; text: "+ Folder"; implicitWidth: 86; implicitHeight: 42; padding: 6; enabled: root.canCreate && !root.working; onClicked: root.folderRequested() }
        }
        ListView {
            id: files; objectName: "storageFiles_"+root.side
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 5
            model: root.entries
            ScrollBar.vertical: ScrollBar { }
            delegate: Button {
                id: row
                required property var modelData
                required property int index
                objectName: "storageEntry_"+root.side+"_"+index
                width: ListView.view.width; height: 50; enabled: !root.working
                onClicked: root.entryRequested(modelData.name,modelData.directory)
                background: Rectangle { radius: 7; color: root.selected.indexOf(row.modelData.name)>=0 ? Theme.accentSurface : row.down ? Theme.raised : Theme.inset; border.width: 1; border.color: root.selected.indexOf(row.modelData.name)>=0 ? Theme.accent : "transparent" }
                contentItem: RowLayout {
                    spacing: 9
                    Text { text: row.modelData.directory ? "▸" : root.selected.indexOf(row.modelData.name)>=0 ? "✓" : "▫"; color: Theme.accent; font.pixelSize: 21; Layout.preferredWidth: 18 }
                    Text { text: row.modelData.name; color: Theme.text; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true }
                    Text { text: row.modelData.directory ? "Folder" : root.size(row.modelData.size); color: Theme.muted; font.pixelSize: 11 }
                }
            }
            Text { objectName: "storageEmpty_"+root.side; anchors.centerIn: parent; width: parent.width-20; text: root.emptyMessage; visible: files.count===0; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; color: Theme.muted; font.pixelSize: 14 }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            ActionButton { objectName: "storagePreview_"+root.side; text: "Preview"; font.pixelSize: 14; implicitWidth: 100; implicitHeight: 46; padding: 8; enabled: root.previewEntry!==null && !root.working; onClicked: root.previewRequested() }
            ActionButton { objectName: "storageCopy_"+root.side; text: "Copy to "+root.destination+(root.selected.length ? " ("+root.selected.length+")" : ""); font.pixelSize: 14; Layout.fillWidth: true; implicitWidth: 140; implicitHeight: 46; padding: 8; primary: true; enabled: root.canTransfer && root.selected.length>0 && !root.working; onClicked: root.copyRequested() }
            ActionButton { objectName: "storageMove_"+root.side; text: "Move to "+root.destination; font.pixelSize: 14; Layout.fillWidth: true; implicitWidth: 130; implicitHeight: 46; padding: 8; enabled: root.canMove && root.selected.length>0 && !root.working; onClicked: root.moveRequested() }
        }
    }
}
