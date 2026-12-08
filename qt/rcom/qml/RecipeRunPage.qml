import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    objectName: "recipeRunPage"
    required property var control
    readonly property var run: control.run
    readonly property var steps: run.steps || []
    readonly property int activeIndex: Math.max(0, (run.step || 1)-1)
    readonly property var activeStep: steps[activeIndex] || null
    readonly property bool running: run.state==="running"
    readonly property bool finishing: running && run.phase==="finishing"
    readonly property bool completed: run.state==="completed"
    readonly property real progress: Math.max(0,Math.min(1,run.progress || 0))
    readonly property bool compact: height<620
    property bool cameraExpanded: false
    onVisibleChanged: {if(!visible) cameraExpanded=false}
    function title(step) {
        return !step ? "Preparing instrument" : step.kind==="speed" ? "Hold velocity" : step.kind==="position" ? "Move to position" : step.kind==="wait" ? "Wait" : "Stop motion"
    }
    function detail(step) {
        if(!step) return ""
        if(step.kind==="speed") return step.value+" "+control.motionUnits.velocity+" · hold "+step.duration+" s"
        if(step.kind==="position") return step.value+" "+control.motionUnits.position+" · wait for arrival"
        return step.kind==="wait" ? "Stop, then wait "+step.duration+" s" : "Controlled stop · verify standstill"
    }
    function clock(seconds) {
        var value=Math.max(0,Math.floor(seconds || 0))
        return (value>=3600 ? Math.floor(value/3600)+":" : "")+String(Math.floor(value/60)%60).padStart(2,"0")+":"+String(value%60).padStart(2,"0")
    }
    function showVideo() {
        if(!run.recording || !run.recording.url) return
        videoDialog.open()
        videoPreview.open({previewUrl:run.recording.url,previewKind:"video"},"local")
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 16
        RowLayout {
            Layout.fillWidth: true; spacing: 12
            ColumnLayout {
                Layout.fillWidth: true; spacing: 5
                Text { text: root.run.name || "Recipe run"; Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.text; font.pixelSize: root.compact ? 25 : 29; font.weight: Font.Medium }
                Text { objectName: "recipeRunStatus"; text: !backend.serviceConnected ? "Control service offline · reconnecting" : root.completed ? "Recipe completed" : root.finishing ? (root.run.imaging ? "Verifying final stop and saving video…" : "Verifying final stop…") : root.running ? "Recipe running · "+root.clock(root.run.elapsed)+" elapsed" : "Recipe "+root.run.state; color: root.running || root.completed ? Theme.muted : Theme.amber; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
            }
            ActionButton { objectName: "recipeRunBackButton"; text: "Recipes"; onClicked: control.page=1 }
            ActionButton { objectName: "recipeRunVideoButton"; text: "View video"; iconName: "play"; visible: root.completed && Boolean((root.run.recording || {}).url); onClicked: {control.closeDialogs(); root.showVideo()} }
            ActionButton { objectName: "recipeRunStopButton"; text: "Stop"; destructive: true; implicitWidth: 110; enabled: control.canStop; onClicked: control.stopMotion() }
        }
        Panel {
            objectName: "recipeRunCombinedPanel"
            Layout.fillWidth: true; Layout.fillHeight: true
            RowLayout {
                id: panels
                anchors.fill: parent; spacing: 0
                Item {
                    objectName: "recipeRunStepsPanel"
                    visible: !root.cameraExpanded
                    Layout.preferredWidth: (panels.width-1)/2
                    Layout.minimumWidth: 0; Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: root.compact ? 16 : 22; spacing: 14
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: root.running && !root.finishing ? "CURRENT STEP" : root.completed ? "COMPLETE" : "RECIPE STATUS"; font.pixelSize: 11; font.letterSpacing: 1.2; color: Theme.muted }
                            Item { Layout.fillWidth: true }
                            Text { text: root.run.step ? "Step "+root.run.step+" / "+root.run.total : "Preparing"; font.pixelSize: 13; color: Theme.accent }
                        }
                        Rectangle {
                            Layout.fillWidth: true; implicitHeight: currentBody.implicitHeight+32
                            color: Theme.accentSurface; radius: 10; border.color: Theme.accent
                            ColumnLayout {
                                id: currentBody
                                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 16; spacing: 9
                                Text { objectName: "recipeRunActiveTitle"; text: root.completed ? "All steps completed" : root.finishing ? "Finishing recipe" : root.run.step ? root.title(root.activeStep) : "Preparing instrument"; Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: root.compact ? 22 : 27; font.weight: Font.Medium; color: Theme.text }
                                Text { objectName: "recipeRunActiveDetail"; text: root.completed ? "Final stop verified" : root.finishing ? "Final stop and recording finalization" : root.detail(root.activeStep); Layout.fillWidth: true; wrapMode: Text.WordWrap; font.pixelSize: 15; color: Theme.muted }
                                Text { visible: root.running && root.run.phase==="holding"; text: root.activeStep && root.activeStep.kind==="wait" ? "Waiting at standstill" : "Holding target velocity"; color: Theme.accent; font.pixelSize: 13 }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "UP NEXT"; font.pixelSize: 11; font.letterSpacing: 1.2; color: Theme.muted }
                            Item { Layout.fillWidth: true }
                            Text { text: Math.max(0,root.steps.length-(root.run.step || 0))+" remaining"; color: Theme.muted; font.pixelSize: 12 }
                        }
                        ListView {
                            id: upcomingSteps
                            objectName: "recipeRunUpcomingSteps"
                            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
                            model: root.completed || root.finishing ? [] : root.steps.slice(root.run.step || 0)
                            onModelChanged: Qt.callLater(function(){upcomingSteps.positionViewAtBeginning()})
                            ScrollBar.vertical: ScrollBar { }
                            delegate: Rectangle {
                                id: upcoming
                                required property var modelData
                                required property int index
                                width: ListView.view.width; height: upcomingBody.implicitHeight+24
                                color: Theme.inset; radius: 8
                                RowLayout {
                                    anchors.fill: parent; anchors.margins: 12; spacing: 12
                                    Text { text: String((root.run.step || 0)+upcoming.index+1).padStart(2,"0"); color: Theme.accent; font.pixelSize: 18 }
                                    ColumnLayout {
                                        id: upcomingBody; Layout.fillWidth: true; spacing: 5
                                        Text { text: root.title(upcoming.modelData); Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.text; font.pixelSize: 16 }
                                        Text { text: root.detail(upcoming.modelData); Layout.fillWidth: true; wrapMode: Text.WordWrap; color: Theme.muted; font.pixelSize: 13 }
                                    }
                                }
                            }
                            Text { anchors.centerIn: parent; width: parent.width; visible: parent.count===0; text: root.completed ? "Recipe finished" : root.finishing ? "Saving results…" : "No more steps after this one"; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter }
                        }
                    }
                }
                VerticalDivider { objectName: "recipeRunPanelDivider"; visible: !root.cameraExpanded }
                Item {
                    objectName: "recipeRunCameraPanel"
                    Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: root.compact ? 16 : 22; spacing: 14
                        CameraView { control: root.control; expanded: root.cameraExpanded; Layout.fillWidth: true; Layout.fillHeight: true; onToggleExpanded: root.cameraExpanded=!root.cameraExpanded }
                        RowLayout {
                            visible: !root.cameraExpanded; Layout.fillWidth: true; spacing: 16
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 6
                                Text { text: "Actual velocity ("+control.motionUnits.velocity+")"; color: Theme.muted; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                Text { objectName: "recipeRunActualVelocity"; text: control.format(control.status.velocityActual); Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.text; font.pixelSize: root.compact ? 28 : 34; font.weight: Font.Medium }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 6
                                Text { text: "Actual position ("+control.motionUnits.position+")"; color: Theme.muted; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                Text { objectName: "recipeRunActualPosition"; text: control.format(control.status.positionActual); Layout.fillWidth: true; elide: Text.ElideRight; color: Theme.text; font.pixelSize: root.compact ? 28 : 34; font.weight: Font.Medium }
                            }
                        }
                        Text { visible: !root.cameraExpanded; text: (root.run.imaging ? "Full-resolution video · " : "")+((control.cameraState.recording || {}).active ? "Recording" : root.run.imaging && root.running ? "Preparing / saving" : "Live preview"); color: (control.cameraState.recording || {}).active ? Theme.accent : Theme.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Text { text: (root.run.completedSteps || 0)+" / "+(root.run.total || 0)+" steps completed"; color: Theme.muted; font.pixelSize: 13 }
                Item { Layout.fillWidth: true }
                Text { objectName: "recipeRunRemaining"; visible: root.running; text: root.finishing ? "Finishing…" : root.run.remainingSeconds===undefined || root.run.remainingSeconds===null ? "Estimating…" : "≈ "+root.clock(Math.ceil(root.run.remainingSeconds))+" remaining"; color: Theme.muted; font.pixelSize: 13 }
                Text { objectName: "recipeRunProgressLabel"; text: Math.floor(root.progress*100)+"%"; color: Theme.text; font.pixelSize: 14 }
            }
            ProgressBar {
                objectName: "recipeRunProgress"
                Layout.fillWidth: true; implicitHeight: 10; value: root.progress
                background: Rectangle { implicitHeight: 10; color: Theme.raised; radius: 5 }
                contentItem: Item { Rectangle { width: parent.width*root.progress; height: parent.height; color: Theme.accent; radius: 5 } }
                Accessible.name: "Recipe progress"
            }
        }
    }
    Popup {
        id: videoDialog
        objectName: "recipeVideoDialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(1100,control.width-64); height: Math.min(720,control.height-64)
        padding: 1; modal: true; dim: true; closePolicy: Popup.CloseOnEscape
        background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 16 }
        onClosed: videoPreview.close()
        MediaPreview {
            id: videoPreview
            objectName: "recipeVideoPreview"
            objectPrefix: "recipeVideo"
            cornerRadius: 15
            parent: videoDialog.contentItem
            control: root.control
            heading: "Recipe completed · "+(root.run.name || "")
            onClosed: videoDialog.close()
        }
    }
}
