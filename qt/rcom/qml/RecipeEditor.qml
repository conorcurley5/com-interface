import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Popup {
    id: root
    objectName: "recipeEditor"
    required property var control
    parent: control.contentItem
    property string recipeId: ""
    property string recipeName: "Untitled recipe"
    property var steps: []
    property bool saving: false
    width: Math.min(1100, Overlay.overlay.width-36)
    height: Math.min(680, Overlay.overlay.height-120)
    x: (Overlay.overlay.width-width)/2
    y: 16
    padding: 24; modal: true; dim: true; closePolicy: Popup.CloseOnEscape
    background: Rectangle { color: Theme.surface; radius: 16; border.color: Theme.line }
    onOpened: control.editorOpen=true
    onClosed: { control.editorOpen=false; keyboard.close() }
    Connections { target: control; function onCloseDialogs() { root.close() } }
    function edit(recipe) {
        recipeId=recipe ? recipe.id : ""; recipeName=recipe ? recipe.name : "Untitled recipe"
        steps=recipe ? JSON.parse(JSON.stringify(recipe.steps)) : [newStep("speed")]
        saving=false; open()
    }
    function update(index, key, value) {
        var copy=JSON.parse(JSON.stringify(steps)); copy[index][key]=value; steps=copy
    }
    function profileValue(step, key) {
        return step[key]===undefined ? control.config[key] : step[key]
    }
    function newStep(kind) {
        if(kind==="wait") return {kind:kind,duration:5}
        if(kind==="stop") return {kind:kind}
        var step={kind:kind,acceleration:control.config.acceleration,deceleration:control.config.deceleration}
        if(kind==="speed") { step.value=Math.min(500,control.config.max_speed); step.duration=10 }
        else { step.value=Math.max(control.config.min_position,Math.min(0,control.config.max_position)); step.position_velocity=control.config.position_velocity }
        return step
    }
    function add(kind) {
        var copy=steps.slice()
        copy.push(newStep(kind))
        steps=copy; stepList.positionViewAtEnd()
    }
    function move(index, direction) {
        var copy=steps.slice(); var target=index+direction
        if(target<0 || target>=copy.length) return
        var row=copy.splice(index,1)[0]; copy.splice(target,0,row); steps=copy
    }
    Connections {
        target: backend
        function onRecipeSaved(recipe) { if(root.visible && root.saving) {root.saving=false; root.close()} }
        function onMessage(text,error) { if(error) root.saving=false }
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 16
        RowLayout {
            Layout.fillWidth: true
            Text { text: root.recipeId ? "Edit recipe" : "New recipe"; color: Theme.text; font.pixelSize: 25; font.weight: Font.Medium }
            Item { Layout.fillWidth: true }
            Text { text: root.steps.length+" / 100 steps"; color: Theme.muted; font.pixelSize: 14 }
        }
        TouchField { objectName: "recipeNameField"; Layout.fillWidth: true; value: root.recipeName; unit: "tap to rename"; enabled: !root.saving; onClicked: { keyboard.value=root.recipeName; keyboard.applyValue=function(value){root.recipeName=value}; keyboard.open() } }
        RowLayout { Layout.fillWidth: true; spacing: 8
            Text { text: "ADD STEP"; color: Theme.muted; font.pixelSize: 12; Layout.rightMargin: 8 }
            Repeater {
                model: [{kind:"speed",label:"+ Speed"},{kind:"position",label:"+ Position"},{kind:"wait",label:"+ Wait"},{kind:"stop",label:"+ Stop"}]
                ActionButton { required property var modelData; objectName: "addRecipeStep_"+modelData.kind; text: modelData.label; Layout.fillWidth: true; enabled: root.steps.length<100 && !root.saving; onClicked: root.add(modelData.kind) }
            }
        }
        ListView {
            id: stepList
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 10
            model: root.steps
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                property bool motion: modelData.kind==="speed" || modelData.kind==="position"
                width: stepList.width; height: motion ? 202 : 100; radius: 9; color: Theme.inset
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 10
                    RowLayout {
                    Layout.fillWidth: true; spacing: 10
                    Text { text: String(row.index+1).padStart(2,"0"); color: Theme.accent; font.pixelSize: 20; Layout.preferredWidth: 30 }
                    Text { text: row.modelData.kind==="speed" ? "Hold speed" : row.modelData.kind==="position" ? "Position" : row.modelData.kind==="wait" ? "Wait" : "Stop"; color: Theme.text; font.pixelSize: 16; Layout.preferredWidth: 105 }
                    ColumnLayout {
                        visible: row.motion; Layout.fillWidth: true; spacing: 5
                        Text { text: row.modelData.kind==="speed" ? "Speed" : "Position"; color: Theme.muted; font.pixelSize: 13 }
                    TouchField {
                        objectName: "recipeStepValue"+row.index
                        value: String(row.modelData.value===undefined ? 0 : row.modelData.value); unit: "units"; Layout.fillWidth: true; implicitWidth: 180; implicitHeight: 54; valuePixelSize: 22; enabled: !root.saving
                        onClicked: {
                            var idx=row.index; var speed=row.modelData.kind==="speed"
                            control.number(speed ? "Speed" : "Position",row.modelData.value,speed ? -control.config.max_speed : control.config.min_position,speed ? control.config.max_speed : control.config.max_position,true,function(v){root.update(idx,"value",v)})
                        }
                    }
                    }
                    ColumnLayout {
                        visible: row.modelData.kind==="speed" || row.modelData.kind==="wait"
                        Layout.fillWidth: true; spacing: 5
                        Text { text: "Duration"; color: Theme.muted; font.pixelSize: 13 }
                    TouchField {
                        objectName: "recipeStepDuration"+row.index
                        value: String(row.modelData.duration===undefined ? 0 : row.modelData.duration); unit: "s"; Layout.fillWidth: true; implicitWidth: 150; implicitHeight: 54; valuePixelSize: 22; enabled: !root.saving
                        onClicked: {var idx=row.index; control.number("Duration in seconds",row.modelData.duration,0.1,86400,false,function(v){root.update(idx,"duration",v)})}
                    }
                    }
                    Text { visible: row.modelData.kind==="stop"; text: "Verify zero speed before continuing"; color: Theme.muted; font.pixelSize: 14; Layout.fillWidth: true }
                    ActionButton { text: "↑"; implicitWidth: 50; enabled: row.index>0 && !root.saving; onClicked: root.move(row.index,-1) }
                    ActionButton { text: "↓"; implicitWidth: 50; enabled: row.index<root.steps.length-1 && !root.saving; onClicked: root.move(row.index,1) }
                    ActionButton { text: "×"; destructive: true; implicitWidth: 50; enabled: !root.saving; onClicked: {var copy=root.steps.slice(); copy.splice(row.index,1); root.steps=copy} }
                    }
                    RowLayout {
                        visible: row.motion; Layout.fillWidth: true; Layout.leftMargin: 40; spacing: 12
                        Repeater {
                            model: row.modelData.kind==="position" ? [{key:"acceleration",label:"Acceleration"},{key:"deceleration",label:"Deceleration"},{key:"position_velocity",label:"Positioning speed"}] : [{key:"acceleration",label:"Acceleration"},{key:"deceleration",label:"Deceleration"}]
                            ColumnLayout {
                                id: parameter
                                required property var modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 1; spacing: 5
                                Text { text: parameter.modelData.label; color: Theme.muted; font.pixelSize: 13 }
                                TouchField {
                                    objectName: "recipeStep_"+parameter.modelData.key+row.index
                                    value: String(root.profileValue(row.modelData,parameter.modelData.key)); unit: "drive units"
                                    Layout.fillWidth: true; implicitWidth: 160; implicitHeight: 54; valuePixelSize: 22; enabled: !root.saving
                                    onClicked: {
                                        var idx=row.index; var key=parameter.modelData.key
                                        control.number(parameter.modelData.label,root.profileValue(row.modelData,key),1,key==="position_velocity" ? control.config.max_speed : 2147483647,true,function(v){root.update(idx,key,v)})
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        Text { text: "Speed steps hold after reaching the target, then stop. Position steps wait for arrival. A verified stop ends every run."; color: Theme.muted; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { objectName: "cancelRecipeButton"; text: "Cancel"; enabled: !root.saving; onClicked: root.close() }
            Item { Layout.fillWidth: true }
            ActionButton { objectName: "saveRecipeButton"; text: root.saving ? "Saving…" : "Save recipe"; primary: true; enabled: backend.serviceConnected && !control.data.busy && root.steps.length>0 && !root.saving
                onClicked: { root.saving=true; var recipe={name:root.recipeName,steps:root.steps}; if(root.recipeId) recipe.id=root.recipeId; control.send("save_recipe",{recipe:recipe}) }
            }
        }
    }
    NameKeyboard { id: keyboard; parent: control.contentItem }
}
