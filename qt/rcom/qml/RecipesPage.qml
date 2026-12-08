import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Item {
    id: root
    required property var control
    property string selectedId: ""
    property var recipes: backend.recipesData
    property var selected: {
        for(var i=0;i<recipes.length;i++) if(recipes[i].id===selectedId) return recipes[i]
        return recipes.length ? recipes[0] : null
    }
    Connections { target: backend; function onRecipeSaved(recipe) {root.selectedId=recipe.id} }
    function stepTitle(step) {
        return step.kind==="speed" ? "Hold velocity" : step.kind==="position" ? "Move to position" : step.kind==="wait" ? "Wait" : "Stop motion"
    }
    function stepDetail(step) {
        if(step.kind==="speed") return step.value+" "+control.motionUnits.velocity+"  ·  "+step.duration+" s at velocity"
        if(step.kind==="position") return step.value+" "+control.motionUnits.position+"  ·  wait for arrival"
        if(step.kind==="wait") return "Stop, then wait "+step.duration+" seconds"
        return "Controlled stop · verify zero velocity"
    }
    function profileDetail(step) {
        if(step.kind!=="speed" && step.kind!=="position") return ""
        var accel=step.acceleration===undefined ? control.config.acceleration : step.acceleration
        var decel=step.deceleration===undefined ? control.config.deceleration : step.deceleration
        var detail="Accel "+accel+" "+control.motionUnits.acceleration+"  ·  Decel "+decel+" "+control.motionUnits.acceleration
        if(step.kind==="position") detail+="  ·  Positioning velocity "+(step.position_velocity===undefined ? control.config.position_velocity : step.position_velocity)+" "+control.motionUnits.velocity
        return detail
    }
    readonly property string detailsKey: selected ? selected.id+":"+JSON.stringify(selected.imaging || {}) : ""
    onDetailsKeyChanged: revealDetails.restart()
    Timer { id: revealDetails; interval: 16; onTriggered: {recipeDetails.forceLayout();recipeDetails.positionViewAtBeginning()} }
    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            objectName: "recipesSidebar"
            Layout.preferredWidth: 204; Layout.fillHeight: true; color: Theme.sidebar
            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.line }
            ColumnLayout {
                anchors.fill: parent; anchors.topMargin: 24; anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.bottomMargin: 12; spacing: 20
                Text { text: "Recipes"; color: Theme.text; font.pixelSize: 23; font.weight: Font.Medium; Layout.leftMargin: 12 }
                Text { text: "SAVED  ·  "+root.recipes.length; color: Theme.muted; font.pixelSize: 11; font.letterSpacing: 1; Layout.leftMargin: 12 }
                ListView {
                    objectName: "savedRecipesList"
                    Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 2
                    model: root.recipes
                    ScrollBar.vertical: ScrollBar { }
                    delegate: Button {
                        id: recipeRow
                        required property var modelData
                        objectName: "savedRecipe_"+modelData.id
                        width: ListView.view.width; height: 64; padding: 10
                        readonly property bool current: root.selected!==null && root.selected.id===modelData.id
                        onClicked: root.selectedId=modelData.id
                        background: Rectangle { radius: 7; color: recipeRow.current ? Theme.accentSurface : recipeRow.down ? Theme.raised : "transparent" }
                        contentItem: Column {
                            spacing: 5
                            Text { width: parent.width; text: recipeRow.modelData.name; elide: Text.ElideRight; font.pixelSize: 14; color: recipeRow.current ? Theme.text : Theme.muted }
                            Text { text: recipeRow.modelData.steps.length+" steps"; font.pixelSize: 12; color: Theme.muted }
                        }
                    }
                }
                Text { visible: !root.recipes.length; text: "No saved recipes yet."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.margins: 10 }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.margins: 24; spacing: 18
            RowLayout {
                Layout.fillWidth: true
                ColumnLayout { spacing: 5
                    Text { text: "RECIPES"; color: Theme.muted; font.pixelSize: 11; font.letterSpacing: 1.4 }
                    Text { text: "Recipe details"; color: Theme.text; font.pixelSize: 29; font.weight: Font.Medium }
                }
                Item { Layout.fillWidth: true }
                ActionButton { objectName: "viewRecipeRunButton"; text: "View run"; visible: control.run.state!=="idle"; onClicked: control.page=4 }
                ActionButton { objectName: "newRecipeButton"; text: "+  New recipe"; primary: true; enabled: backend.serviceConnected && !control.data.busy; onClicked: editor.edit(null) }
            }
            Panel {
                Layout.fillWidth: true; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 14
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: root.selected ? root.selected.name : "Your next sequence"; Layout.fillWidth: true; elide: Text.ElideRight; font.pixelSize: 24; font.weight: Font.Medium; color: Theme.text }
                        ActionButton { objectName: "editRecipeButton"; text: "Edit"; iconName: "pencil"; enabled: Boolean(root.selected) && backend.serviceConnected && !control.data.busy; onClicked: editor.edit(root.selected) }
                    }
                    Rectangle {
                        visible: control.run.state!=="idle"; Layout.fillWidth: true; height: (control.cameraState.recording || {}).active ? 86 : 62; radius: 8; color: Theme.accentSurface
                        ColumnLayout { anchors.fill: parent; anchors.margins: 12; spacing: 4
                            Text { text: control.run.name+" · "+control.run.state; color: Theme.accent; font.pixelSize: 14; Layout.fillWidth: true; elide: Text.ElideRight }
                            Text { text: "Step "+control.run.step+" / "+control.run.total+"    ·    "+Math.floor(control.run.elapsed)+" seconds elapsed"; color: Theme.muted; font.pixelSize: 12 }
                            Text { visible: Boolean((control.cameraState.recording || {}).active); text: "Recording video"; color: Theme.accent; font.pixelSize: 12 }
                        }
                    }
                    ListView {
                        id: recipeDetails
                        objectName: "recipeDetailsSteps"
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
                        model: root.selected ? root.selected.steps : []
                        header: Column {
                            width: recipeDetails.width
                            height: visible ? imagingSummary.height+14+imagingDivider.height : 0
                            spacing: 14
                            visible: root.selected!==null && Boolean(root.selected.imaging)
                            Rectangle {
                                id: imagingSummary
                                objectName: "recipeDetailsImaging"
                                width: parent.width; height: imagingSummaryBody.implicitHeight+24; radius: 8; color: Theme.inset
                                ColumnLayout {
                                    id: imagingSummaryBody; anchors.fill: parent; anchors.margins: 12; spacing: 5
                                    Text { text: "Imaging"; color: Theme.text; font.pixelSize: 16 }
                                    Text { objectName: "recipeDetailsImagingText"; Layout.fillWidth: true; text: root.selected && root.selected.imaging ? "Full-resolution video  ·  Trigger "+root.selected.imaging.trigger_mode+"  ·  "+root.selected.imaging.exposure_time+" µs" : ""; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap }
                                }
                            }
                            SectionDivider { id: imagingDivider; objectName: "recipeDetailsImagingDivider"; width: parent.width }
                        }
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            objectName: "recipeDetailsStep"+index
                            width: ListView.view.width; height: modelData.kind==="speed" || modelData.kind==="position" ? 110 : 72; radius: 8
                            color: control.run.state==="running" && control.run.recipeId===root.selected.id && control.run.step===index+1 ? Theme.accentStrongSurface : Theme.inset
                            RowLayout { anchors.fill: parent; anchors.margins: 12; spacing: 16
                                Text { text: String(index+1).padStart(2,"0"); color: Theme.accent; font.pixelSize: 19; Layout.preferredWidth: 30 }
                                ColumnLayout { Layout.fillWidth: true; spacing: 5
                                    Text { text: root.stepTitle(modelData); font.pixelSize: 16; color: Theme.text }
                                    Text { text: root.stepDetail(modelData); font.pixelSize: 13; color: Theme.muted; elide: Text.ElideRight; Layout.fillWidth: true }
                                    Text { visible: text.length>0; text: root.profileDetail(modelData); font.pixelSize: 13; color: Theme.muted; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                }
                            }
                        }
                    }
                    Text { visible: !root.selected; text: "Combine velocity holds, absolute moves, waits and controlled stops. Every run ends with a verified stop."; wrapMode: Text.WordWrap; color: Theme.muted; font.pixelSize: 18; Layout.fillWidth: true }
                    RowLayout {
                        Layout.fillWidth: true
                        ActionButton { objectName: "deleteRecipeButton"; iconName: "trash"; accessibleName: "Delete recipe"; destructive: true; enabled: Boolean(root.selected) && backend.serviceConnected && !control.data.busy; onClicked: { var id=root.selected.id; control.confirm("Delete recipe?", "This removes the saved recipe from this instrument.", "Delete", function(){control.send("delete_recipe",{recipeId:id})}) } }
                        Item { Layout.fillWidth: true }
                        ActionButton { objectName: "runRecipeButton"; text: "Run"; iconName: "play"; primary: true; enabled: Boolean(root.selected) && control.ready; onClicked: { var id=root.selected.id; control.confirm("Run "+root.selected.name+"?", "The instrument will execute "+root.selected.steps.length+" steps. Ensure it is prepared and clear. The run continues if the display restarts.", "Run recipe", function(){control.send("run_recipe",{recipeId:id})}) } }
                    }
                }
            }
        }
    }
    RecipeEditor { id: editor; control: root.control; parent: control.contentItem }
}
