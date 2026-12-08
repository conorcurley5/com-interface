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
        if(step.kind==="speed") return step.value+" drive units  ·  "+step.duration+" s at velocity"
        if(step.kind==="position") return step.value+" drive units  ·  wait for arrival"
        if(step.kind==="wait") return "Stop, then wait "+step.duration+" seconds"
        return "Controlled stop · verify zero velocity"
    }
    function profileDetail(step) {
        if(step.kind!=="speed" && step.kind!=="position") return ""
        var accel=step.acceleration===undefined ? control.config.acceleration : step.acceleration
        var decel=step.deceleration===undefined ? control.config.deceleration : step.deceleration
        var detail="Accel "+accel+"  ·  Decel "+decel
        if(step.kind==="position") detail+="  ·  Positioning velocity "+(step.position_velocity===undefined ? control.config.position_velocity : step.position_velocity)
        return detail+" (drive units)"
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 16
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout { spacing: 5
                Text { text: "Recipes"; color: Theme.text; font.pixelSize: 29; font.weight: Font.Medium }
                Text { text: "Repeatable motion, one step at a time."; color: Theme.muted; font.pixelSize: 15 }
            }
            Item { Layout.fillWidth: true }
            ActionButton { objectName: "newRecipeButton"; text: "+  New recipe"; primary: true; enabled: backend.serviceConnected && !control.data.busy; onClicked: editor.edit(null) }
        }
        RowLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 18
            Panel {
                Layout.preferredWidth: 245; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 14; spacing: 12
                    Text { text: "SAVED RECIPES  ·  "+root.recipes.length; font.pixelSize: 12; font.letterSpacing: 1; color: Theme.muted; Layout.margins: 8 }
                    ListView {
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
                        model: root.recipes
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Button {
                            id: recipeRow
                            required property var modelData
                            width: ListView.view.width; height: 80
                            onClicked: root.selectedId=modelData.id
                            background: Rectangle { radius: 9; color: root.selected && root.selected.id===recipeRow.modelData.id ? Theme.accentSurface : recipeRow.down ? Theme.raised : Theme.inset; border.width: 1; border.color: root.selected && root.selected.id===recipeRow.modelData.id ? Theme.accent : "transparent" }
                            contentItem: Column {
                                spacing: 8
                                Text { width: parent.width; text: recipeRow.modelData.name; elide: Text.ElideRight; font.pixelSize: 16; font.weight: Font.Medium; color: Theme.text }
                                Text { text: recipeRow.modelData.steps.length+" steps"; font.pixelSize: 13; color: Theme.muted }
                            }
                            padding: 14
                        }
                    }
                    Text { visible: !root.recipes.length; text: "Create your first recipe to save a sequence of motion steps."; wrapMode: Text.WordWrap; color: Theme.muted; font.pixelSize: 15; Layout.fillWidth: true }
                }
            }
            Panel {
                Layout.fillWidth: true; Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 22; spacing: 14
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: root.selected ? root.selected.name : "Your next sequence"; Layout.fillWidth: true; elide: Text.ElideRight; font.pixelSize: 24; font.weight: Font.Medium; color: Theme.text }
                        ActionButton { objectName: "editRecipeButton"; text: "Edit"; enabled: Boolean(root.selected) && backend.serviceConnected && !control.data.busy; onClicked: editor.edit(root.selected) }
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
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 8
                        model: root.selected ? root.selected.steps : []
                        header: Column {
                            width: parent.width; height: root.selected && root.selected.imaging ? 96 : 0; spacing: 10
                            visible: root.selected!==null && Boolean(root.selected.imaging)
                            Rectangle {
                                width: parent.width; height: 76; radius: 8; color: Theme.inset
                                ColumnLayout { anchors.fill: parent; anchors.margins: 12; spacing: 5
                                    Text { text: "Imaging"; color: Theme.text; font.pixelSize: 16 }
                                    Text { Layout.fillWidth: true; text: root.selected && root.selected.imaging ? "Full-resolution video  ·  Trigger "+root.selected.imaging.trigger_mode+"  ·  "+root.selected.imaging.exposure_time+" µs" : ""; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap }
                                }
                            }
                            Rectangle { width: parent.width; height: 1; color: Theme.line }
                        }
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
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
                        ActionButton { text: "Delete"; destructive: true; enabled: Boolean(root.selected) && backend.serviceConnected && !control.data.busy; onClicked: { var id=root.selected.id; control.confirm("Delete recipe?", "This removes the saved recipe from this instrument.", "Delete", function(){control.send("delete_recipe",{recipeId:id})}) } }
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "Run recipe  →"; primary: true; implicitWidth: 190; enabled: Boolean(root.selected) && control.ready; onClicked: { var id=root.selected.id; control.confirm("Run "+root.selected.name+"?", "The instrument will execute "+root.selected.steps.length+" steps. Ensure it is prepared and clear. The run continues if the display restarts.", "Run recipe", function(){control.send("run_recipe",{recipeId:id})}) } }
                    }
                }
            }
        }
    }
    RecipeEditor { id: editor; control: root.control; parent: control.contentItem }
}
