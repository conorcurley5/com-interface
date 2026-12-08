import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Rectangle {
    id: root
    objectName: "recipeEditor"
    required property var control
    parent: control.contentItem
    property string recipeId: ""
    property string recipeName: "Untitled recipe"
    property var steps: []
    property bool saving: false
    property var imaging: null
    anchors.fill: parent
    visible: false
    color: Theme.background
    z: 2
    focus: visible
    Keys.onEscapePressed: root.close()
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function(wheel) {wheel.accepted=true} }
    function open() { visible=true; control.editorOpen=true }
    function close() { visible=false; control.editorOpen=false; keyboard.close(); addMenu.close(); optionsMenu.close() }
    Connections { target: control; function onCloseDialogs() { root.close() } }
    function edit(recipe) {
        recipeId=recipe ? recipe.id : ""; recipeName=recipe ? recipe.name : "Untitled recipe"
        steps=recipe ? JSON.parse(JSON.stringify(recipe.steps)) : [newStep("speed")]
        imaging=recipe && recipe.imaging ? JSON.parse(JSON.stringify(recipe.imaging)) : null
        saving=false; open(); revealImaging.restart()
    }
    Timer {
        id: revealImaging
        interval: 16
        onTriggered: {stepList.forceLayout();stepList.positionViewAtBeginning()}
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
        steps=copy; Qt.callLater(function(){stepList.forceLayout();stepList.positionViewAtEnd()})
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
        anchors.fill: parent; anchors.margins: 24; spacing: 16
        RowLayout {
            Layout.fillWidth: true
            Text { text: root.recipeId ? "Edit recipe" : "New recipe"; color: Theme.text; font.pixelSize: 25; font.weight: Font.Medium }
            Item { Layout.fillWidth: true }
            Text { text: root.steps.length+" / 100 steps"; color: Theme.muted; font.pixelSize: 14 }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            TouchField { objectName: "recipeNameField"; Layout.fillWidth: true; Layout.minimumWidth: 200; value: root.recipeName; unit: "tap to rename"; enabled: !root.saving; onClicked: { keyboard.value=root.recipeName; keyboard.applyValue=function(value){root.recipeName=value}; keyboard.open() } }
            ActionButton {
                id: addButton; objectName: "addRecipeStepButton"; text: "Add Step  ▾"; enabled: root.steps.length<100 && !root.saving
                onClicked: addMenu.open()
                DropdownMenu {
                    id: addMenu; objectName: "recipeAddStepMenu"; y: addButton.height; width: addButton.width
                    Repeater {
                        model: [{kind:"speed",label:"Velocity"},{kind:"position",label:"Position"},{kind:"wait",label:"Wait"},{kind:"stop",label:"Stop"}]
                        DropdownMenuItem { required property var modelData; objectName: "addRecipeStep_"+modelData.kind; text: modelData.label; implicitHeight: 52; onTriggered: root.add(modelData.kind) }
                    }
                }
            }
            ActionButton {
                id: optionsButton; objectName: "recipeOptionsButton"; text: "Options  ▾"; enabled: !root.saving
                onClicked: optionsMenu.open()
                DropdownMenu {
                    id: optionsMenu; objectName: "recipeOptionsMenu"; y: optionsButton.height; width: optionsButton.width
                    DropdownMenuItem { objectName: "recipeImagingOption"; text: "Imaging"; implicitHeight: 52; enabled: root.imaging===null; onTriggered: {root.imaging={trigger_mode:"On",exposure_time:100};revealImaging.restart()} }
                }
            }
        }
        ListView {
            id: stepList
            objectName: "recipeStepList"
            header: ColumnLayout {
                width: stepList.width; height: root.imaging!==null ? implicitHeight : 0; spacing: 14
                Rectangle {
                    objectName: "recipeImagingPanel"; visible: root.imaging!==null
                    Layout.fillWidth: true; implicitHeight: imagingBody.implicitHeight+24; radius: 9; color: Theme.inset
                    ColumnLayout {
                        id: imagingBody; anchors.fill: parent; anchors.margins: 12; spacing: 10
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "Imaging"; color: Theme.text; font.pixelSize: 18; Layout.fillWidth: true }
                            ActionButton { objectName: "removeRecipeImaging"; text: "×"; destructive: true; implicitWidth: 50; enabled: !root.saving; onClicked: root.imaging=null }
                        }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 16
                            Text { text: "Trigger mode"; color: Theme.muted; font.pixelSize: 14 }
                            SelectField { objectName: "recipeImagingTriggerMode"; Layout.fillWidth: true; implicitHeight: 50; model: ["On","Off"]; currentIndex: root.imaging && root.imaging.trigger_mode==="Off" ? 1 : 0; enabled: !root.saving; onActivated: root.imaging=Object.assign({},root.imaging,{trigger_mode:model[currentIndex]}) }
                            Text { text: "Exposure time"; color: Theme.muted; font.pixelSize: 14 }
                            TouchField { objectName: "recipeImagingExposure"; Layout.fillWidth: true; implicitHeight: 50; valuePixelSize: 22; value: String(root.imaging ? root.imaging.exposure_time : 100); unit: "µs"; enabled: !root.saving; onClicked: control.number("Exposure time (µs)",root.imaging.exposure_time,0.1,1000000000,false,function(value){root.imaging=Object.assign({},root.imaging,{exposure_time:value})}) }
                        }
                        Text { Layout.fillWidth: true; text: "Record full-resolution video at 10 fps throughout the recipe. Other camera settings are retained; trigger mode and exposure are restored afterwards."; color: Theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap }
                    }
                }
                SectionDivider { objectName: "recipeEditorImagingDivider"; visible: root.imaging!==null; Layout.fillWidth: true }
            }
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 10
            model: root.steps
            ScrollBar.vertical: ScrollBar { }
            delegate: Rectangle {
                id: row
                objectName: "recipeEditorStep"+index
                required property var modelData
                required property int index
                property bool motion: modelData.kind==="speed" || modelData.kind==="position"
                width: stepList.width; height: motion ? 202 : 100; radius: 9; color: Theme.inset
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 10
                    RowLayout {
                    Layout.fillWidth: true; spacing: 10
                    Text { text: String(row.index+1).padStart(2,"0"); color: Theme.accent; font.pixelSize: 20; Layout.preferredWidth: 30 }
                    Text { text: row.modelData.kind==="speed" ? "Hold velocity" : row.modelData.kind==="position" ? "Position" : row.modelData.kind==="wait" ? "Wait" : "Stop"; color: Theme.text; font.pixelSize: 16; Layout.preferredWidth: 105 }
                    ColumnLayout {
                        visible: row.motion; Layout.fillWidth: true; spacing: 5
                        Text { text: row.modelData.kind==="speed" ? "Velocity" : "Position"; color: Theme.muted; font.pixelSize: 13 }
                    TouchField {
                        objectName: "recipeStepValue"+row.index
                        value: String(row.modelData.value===undefined ? 0 : row.modelData.value); unit: row.modelData.kind==="speed" ? control.motionUnits.velocity : control.motionUnits.position; Layout.fillWidth: true; implicitWidth: 180; implicitHeight: 54; valuePixelSize: 22; enabled: !root.saving
                        onClicked: {
                            var idx=row.index; var speed=row.modelData.kind==="speed"
                            var title=(speed ? "Velocity" : "Position")+" ("+unit+")"
                            control.number(title,row.modelData.value,speed ? -control.config.max_speed : control.config.min_position,speed ? control.config.max_speed : control.config.max_position,true,function(v){root.update(idx,"value",v)})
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
                    Text { visible: row.modelData.kind==="stop"; text: "Verify zero velocity before continuing"; color: Theme.muted; font.pixelSize: 14; Layout.fillWidth: true }
                    ActionButton { text: "↑"; implicitWidth: 50; enabled: row.index>0 && !root.saving; onClicked: root.move(row.index,-1) }
                    ActionButton { text: "↓"; implicitWidth: 50; enabled: row.index<root.steps.length-1 && !root.saving; onClicked: root.move(row.index,1) }
                    ActionButton { text: "×"; destructive: true; implicitWidth: 50; enabled: !root.saving; onClicked: {var copy=root.steps.slice(); copy.splice(row.index,1); root.steps=copy} }
                    }
                    RowLayout {
                        visible: row.motion; Layout.fillWidth: true; Layout.leftMargin: 40; spacing: 12
                        Repeater {
                            model: row.modelData.kind==="position" ? [{key:"acceleration",label:"Acceleration"},{key:"deceleration",label:"Deceleration"},{key:"position_velocity",label:"Positioning velocity"}] : [{key:"acceleration",label:"Acceleration"},{key:"deceleration",label:"Deceleration"}]
                            ColumnLayout {
                                id: parameter
                                required property var modelData
                                Layout.fillWidth: true; Layout.preferredWidth: 1; spacing: 5
                                Text { text: parameter.modelData.label; color: Theme.muted; font.pixelSize: 13 }
                                TouchField {
                                    objectName: "recipeStep_"+parameter.modelData.key+row.index
                                    value: String(root.profileValue(row.modelData,parameter.modelData.key)); unit: parameter.modelData.key==="position_velocity" ? control.motionUnits.velocity : control.motionUnits.acceleration
                                    Layout.fillWidth: true; implicitWidth: 160; implicitHeight: 54; valuePixelSize: 22; enabled: !root.saving
                                    onClicked: {
                                        var idx=row.index; var key=parameter.modelData.key
                                        control.number(parameter.modelData.label+" ("+unit+")",root.profileValue(row.modelData,key),1,key==="position_velocity" ? control.config.max_speed : 2147483647,true,function(v){root.update(idx,key,v)})
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        Text { text: "Velocity steps transition directly to the next velocity. Wait stops the motor before waiting; position steps wait for arrival. Every run ends with a verified stop."; color: Theme.muted; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        RowLayout {
            Layout.fillWidth: true
            ActionButton { objectName: "cancelRecipeButton"; text: "Cancel"; enabled: !root.saving; onClicked: root.close() }
            Item { Layout.fillWidth: true }
            ActionButton { objectName: "saveRecipeButton"; text: root.saving ? "Saving…" : "Save recipe"; primary: true; enabled: backend.serviceConnected && !control.data.busy && root.steps.length>0 && !root.saving
                onClicked: { root.saving=true; var recipe={name:root.recipeName,steps:root.steps}; if(root.imaging!==null) recipe.imaging=root.imaging; if(root.recipeId) recipe.id=root.recipeId; control.send("save_recipe",{recipe:recipe}) }
            }
        }
    }
    NameKeyboard { id: keyboard; parent: control.contentItem }
}
