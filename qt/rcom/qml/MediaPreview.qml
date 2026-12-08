import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Rectangle {
    id: root
    objectName: "storageMediaPreview"
    required property var control
    parent: control.contentItem
    anchors.fill: parent
    visible: false
    z: 3
    color: Theme.background
    property real cornerRadius: 0
    radius: cornerRadius
    focus: visible
    property string sourceSide: ""
    property string objectPrefix: "storagePreview"
    property string heading: ""
    signal closed()
    property string sourceUrl: ""
    property real zoom: 1
    readonly property var media: storageMediaBackend.stateData
    readonly property bool video: media.kind==="video"
    Keys.onEscapePressed: close()
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function(wheel) {wheel.accepted=true} }
    function open(entry, side) {
        sourceSide=side;sourceUrl=entry.previewUrl;zoom=1
        viewport.contentX=0;viewport.contentY=0
        visible=true;control.mediaPreviewOpen=true;control.wakeDisplay()
        storageMediaBackend.open(entry.previewUrl,entry.previewKind)
    }
    function close() {
        if(!visible) return
        visible=false;control.mediaPreviewOpen=false
        storageMediaBackend.close();sourceUrl="";sourceSide=""
        closed()
    }
    function clock(seconds) {
        var value=Math.max(0,Math.floor(seconds || 0))
        return (value>=3600 ? Math.floor(value/3600)+":" : "")+String(Math.floor(value/60)%60).padStart(2,"0")+":"+String(value%60).padStart(2,"0")
    }
    Connections { target: control; function onCloseDialogs() {root.close()} }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 24; spacing: 16
        RowLayout {
            Layout.fillWidth: true; spacing: 16
            ColumnLayout {
                Layout.fillWidth: true; spacing: 5
                Text { text: root.heading || root.media.name || "Media preview"; Layout.fillWidth: true; elide: Text.ElideMiddle; color: Theme.text; font.pixelSize: 24 }
                Text { text: (root.sourceSide==="usb" ? "USB" : "Local storage")+(root.media.width ? "  ·  "+root.media.width+" × "+root.media.height : "")+(root.video ? "  ·  Silent preview" : ""); color: Theme.muted; font.pixelSize: 13 }
            }
            ActionButton { objectName: root.objectPrefix+"Close"; text: "Close"; iconName: "minimize"; onClicked: root.close() }
        }
        Rectangle {
            Layout.fillWidth: true; Layout.fillHeight: true; color: "#000000"; radius: 9; border.color: Theme.line
            Flickable {
                id: viewport
                anchors.fill: parent; anchors.margins: 1; clip: true
                contentWidth: width*root.zoom; contentHeight: height*root.zoom
                interactive: !root.video && root.zoom>1
                boundsBehavior: Flickable.StopAtBounds
                Image {
                    objectName: root.objectPrefix+"Image"
                    width: viewport.contentWidth; height: viewport.contentHeight
                    source: root.visible ? root.media.nativeImage ? root.media.url : root.media.frameSource || "" : ""
                    sourceSize.width: Math.min(4096,Math.ceil(viewport.width*root.zoom))
                    sourceSize.height: Math.min(4096,Math.ceil(viewport.height*root.zoom))
                    fillMode: Image.PreserveAspectFit
                    autoTransform: true
                    asynchronous: true; cache: false; retainWhileLoading: true
                    onStatusChanged: {if(status===Image.Error && root.media.nativeImage) storageMediaBackend.retryImage()}
                }
            }
            BusyIndicator { anchors.centerIn: parent; running: root.visible && Boolean(root.media.loading); visible: running }
            Text { anchors.centerIn: parent; width: parent.width-48; text: root.media.error || ""; visible: Boolean(text); color: Theme.danger; font.pixelSize: 17; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter }
        }
        RowLayout {
            visible: root.video; Layout.fillWidth: true; spacing: 14
            ActionButton { objectName: root.objectPrefix+"PlayPause"; text: root.media.playing ? "Pause" : root.media.ended ? "Replay" : "Play"; iconName: root.media.playing ? "pause" : "play"; enabled: !root.media.loading && !root.media.error; onClicked: storageMediaBackend.togglePlayback() }
            Text { objectName: root.objectPrefix+"Position"; text: root.clock(root.media.position); color: Theme.text; font.pixelSize: 14 }
            Slider {
                id: timeline; objectName: root.objectPrefix+"Seek"
                Layout.fillWidth: true; implicitHeight: 50; from: 0; to: Math.max(0.01,root.media.duration || 0)
                enabled: !root.media.loading && !root.media.error && root.media.duration>0
                Binding { target: timeline; property: "value"; value: root.media.position || 0; when: !timeline.pressed; restoreMode: Binding.RestoreNone }
                onPressedChanged: {if(!pressed && enabled) storageMediaBackend.seek(value)}
                onMoved: {if(!pressed) storageMediaBackend.seek(value)}
            }
            Text { text: root.clock(root.media.duration); color: Theme.muted; font.pixelSize: 14 }
        }
        RowLayout {
            visible: !root.video; Layout.fillWidth: true; spacing: 12
            Text { text: root.zoom>1 ? "Drag the image to pan" : "Fit to screen"; color: Theme.muted; font.pixelSize: 14; Layout.fillWidth: true }
            ActionButton { objectName: "storagePreviewZoomOut"; text: "−"; implicitWidth: 54; enabled: root.zoom>1; onClicked: {root.zoom=Math.max(1,root.zoom/1.5);viewport.returnToBounds()} }
            Text { text: Math.round(root.zoom*100)+"%"; color: Theme.text; font.pixelSize: 14 }
            ActionButton { objectName: "storagePreviewZoomIn"; text: "+"; implicitWidth: 54; enabled: root.zoom<4 && !root.media.loading && !root.media.error; onClicked: root.zoom=Math.min(4,root.zoom*1.5) }
            ActionButton { objectName: "storagePreviewFit"; text: "Fit"; enabled: root.zoom!==1; onClicked: {root.zoom=1;viewport.contentX=0;viewport.contentY=0} }
        }
    }
}
