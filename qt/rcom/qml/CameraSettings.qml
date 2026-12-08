import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

Panel {
    id: root
    required property var control
    property string category: "camera_connection"
    readonly property var state: control.cameraState
    readonly property bool working: !state.serviceConnected || Boolean(state.busy)
    readonly property string featureMode: state.featureMode || "none"
    property string search: ""
    property bool restartAcquisition: false
    readonly property var profiles: cameraBackend.profilesData
    readonly property var exports: cameraBackend.exportsData
    readonly property string selectedProfile: profileSelector.currentIndex>=0 && profileSelector.currentIndex<root.profiles.length ? root.profiles[profileSelector.currentIndex].name : ""
    readonly property string selectedExport: importSelector.currentIndex>=0 && importSelector.currentIndex<root.exports.length ? root.exports[importSelector.currentIndex] : ""
    property bool ready: false
    property var filtered: []
    property var parameterClasses: []
    property string selectedClass: ""
    function parameterClass(feature) {
        return (feature.category || "Other").split("/").pop().trim() || "Other"
    }
    function syncFeatureMode() {
        if(!ready) return
        cameraBackend.setFeaturesMode(visible && category==="camera_basic" ? "basic" : visible && category==="camera_advanced" ? "advanced" : "none")
    }
    function refreshFeatures(resetPosition) {
        if(!ready) return
        var previousY=resetPosition ? 0 : featureList.contentY
        var features=cameraBackend.featuresData
        var classes=[]
        if(root.category==="camera_advanced" && root.state.featureMode==="advanced") {
            features.forEach(function(f) {var name=parameterClass(f);if(classes.indexOf(name)<0) classes.push(name)})
            classes.sort(function(a,b){return a.localeCompare(b)})
        }
        parameterClasses=classes
        if(classes.indexOf(selectedClass)<0) selectedClass=classes.length ? classes[0] : ""
        filtered=features.filter(function(f) {
            if(root.category==="camera_basic") return root.state.featureMode==="basic"
            if(root.category!=="camera_advanced" || root.state.featureMode!=="advanced") return false
            return parameterClass(f)===root.selectedClass && (!root.search || (f.name+" "+f.label+" "+(f.description || "")).toLowerCase().indexOf(root.search.toLowerCase())>=0)
        })
        Qt.callLater(function(){featureList.contentY=Math.max(0,Math.min(previousY,featureList.contentHeight-featureList.height))})
    }
    Component.onCompleted: {ready=true;syncFeatureMode();refreshFeatures(true)}
    onVisibleChanged: {if(ready) {syncFeatureMode();if(visible) refreshFeatures(true)}}
    Component.onDestruction: {if(cameraBackend) cameraBackend.setFeaturesMode("none")}
    onCategoryChanged: {syncFeatureMode();refreshFeatures(true)}
    onSearchChanged: refreshFeatures(true)
    onSelectedClassChanged: refreshFeatures(true)
    onFeatureModeChanged: refreshFeatures(false)
    Connections {
        target: cameraBackend
        function onFeaturesChanged() {if(root.visible) root.refreshFeatures(false)}
    }
    function editFeature(feature, value) {
        var request={key:feature.key,value:value,restart:root.restartAcquisition}
        if(root.restartAcquisition && root.state.acquiring)
            control.confirm("Restart camera acquisition?", "Apply "+feature.label+" and restart acquisition. Images may be missed during this change.", "Apply and restart", function(){control.cameraSend("set",request)})
        else control.cameraSend("set",request)
    }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 20; spacing: 12
        Text { Layout.fillWidth: true; text: (root.state.simulated ? "SIMULATED CAMERA · " : "")+(root.state.model || "Basler USB camera")+" · "+(root.state.status || "Camera service offline"); color: root.state.simulated ? Theme.amber : Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 14 }
        Text { Layout.fillWidth: true; visible: Boolean(root.state.error); text: root.state.error || ""; color: Theme.danger; wrapMode: Text.WordWrap; font.pixelSize: 14 }
        ScrollView {
            visible: root.category==="camera_connection"; Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            ColumnLayout {
                width: parent.width; spacing: 16
                Text { text: "USB camera"; color: Theme.text; font.pixelSize: 18 }
                Repeater {
                    model: cameraBackend.devicesData
                    ActionButton { required property var modelData; text: modelData.model+" · "+modelData.serial; primary: root.state.serial===modelData.serial; Layout.fillWidth: true; enabled: !root.working; onClicked: control.cameraSend("select",{serial:modelData.serial}) }
                }
                Text { Layout.fillWidth: true; text: "Selected serial: "+(root.state.serial || "None")+"\nA single camera is selected automatically on first connection. Selection is retained when it is unplugged."; color: Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 14 }
                RowLayout {
                    ActionButton { objectName: "cameraReconnectButton"; text: "Reconnect"; enabled: !root.working; onClicked: control.cameraSend("reconnect") }
                    ActionButton { text: root.state.acquiring ? "Stop acquisition" : "Start acquisition"; enabled: !root.working && Boolean(root.state.connected); onClicked: control.cameraSend(root.state.acquiring ? "stop" : "start") }
                }
                ActionButton { text: "Reset camera hardware"; visible: !root.state.simulated; enabled: !root.working && Boolean(root.state.connected); onClicked: control.confirm("Reset camera hardware?", "Interrupt acquisition and reset the USB camera. The app will reconnect and reapply its startup profile.", "Reset camera",function(){control.cameraSend("reset")}) }
                Text { Layout.fillWidth: true; text: "Firmware and device information are available in Advanced. Camera configuration is read back after each change. Use Profiles to restore settings after reconnecting."; color: Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 14 }
            }
        }
        ScrollView {
            visible: root.category==="camera_profiles"; Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            ColumnLayout {
                width: parent.width; spacing: 14
                Text { Layout.fillWidth: true; text: "Profiles belong to the selected camera. Loading a profile stops acquisition; a failed load leaves it stopped so you can inspect the resulting settings."; color: Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 14 }
                ActionButton { objectName: "cameraSaveProfileButton"; text: "Save current settings as…"; enabled: !root.working && Boolean(root.state.connected); onClicked: control.textEntry("Camera profile name","",48,false,function(name){control.cameraSend("save_profile",{name:name})}) }
                SelectField { id: profileSelector; objectName: "cameraProfileSelector"; Layout.fillWidth: true; implicitHeight: 48; model: root.profiles; textRole: "name" }
                Text { Layout.fillWidth: true; text: "Startup profile: "+(root.profiles.filter(function(p){return p.startup}).map(function(p){return p.name}).join(", ") || "None"); color: Theme.muted; font.pixelSize: 14 }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    ActionButton { text: "Load profile"; enabled: !root.working && Boolean(root.selectedProfile) && Boolean(root.state.connected); onClicked: control.confirm("Load camera profile?", "Stop acquisition and load "+root.selectedProfile+".", "Load",function(){control.cameraSend("load_profile",{name:root.selectedProfile})}) }
                    ActionButton { text: "Use at startup"; enabled: !root.working && Boolean(root.selectedProfile) && Boolean(root.state.connected); onClicked: control.cameraSend("startup_profile",{name:root.selectedProfile}) }
                    ActionButton { text: "Clear startup profile"; enabled: !root.working; onClicked: control.cameraSend("clear_startup") }
                    ActionButton { text: "Export profile"; enabled: !root.working && Boolean(root.selectedProfile) && Boolean(root.state.connected); onClicked: control.cameraSend("export_profile",{name:root.selectedProfile}) }
                }
                Text { Layout.fillWidth: true; text: "Exported profiles appear in Storage → Diagnostics → camera-profiles. Copy them to USB, or copy a previously exported file back there to import it."; color: Theme.muted; wrapMode: Text.WordWrap; font.pixelSize: 14 }
                SelectField { id: importSelector; objectName: "cameraImportSelector"; Layout.fillWidth: true; implicitHeight: 48; model: root.exports }
                ActionButton { text: "Import selected file"; enabled: !root.working && Boolean(root.selectedExport) && Boolean(root.state.connected); onClicked: control.cameraSend("import_profile",{name:root.selectedExport}) }
            }
        }
        ColumnLayout {
            visible: root.category==="camera_basic" || root.category==="camera_advanced"; Layout.fillWidth: true; Layout.fillHeight: true; spacing: 10
            RowLayout {
                Layout.fillWidth: true
                ActionButton { objectName: "cameraRequestParameters"; visible: root.category==="camera_advanced"; text: "Request parameters"; primary: true; enabled: !root.working && Boolean(root.state.connected); onClicked: control.cameraSend("request_parameters") }
                TouchField { objectName: "cameraFeatureSearch"; visible: root.category==="camera_advanced" && root.parameterClasses.length>0; Layout.fillWidth: true; implicitHeight: 46; value: root.search || "Search this class"; onClicked: control.textEntry("Search this parameter class",root.search,80,false,function(value){root.search=value},true) }
                ActionButton { text: "Clear"; visible: root.category==="camera_advanced" && Boolean(root.search); onClicked: root.search="" }
                ActionButton { objectName: "cameraBasicRefresh"; text: "Refresh values"; visible: root.category==="camera_basic"; enabled: !root.working && Boolean(root.state.connected); onClicked: control.cameraSend("refresh") }
            }
            CheckBox { text: "Stop and restart acquisition when applying changes"; checked: root.restartAcquisition; onToggled: root.restartAcquisition=checked; palette.windowText: Theme.text; Layout.fillWidth: true }
            Text { Layout.fillWidth: true; visible: root.category==="camera_advanced" && !root.state.parametersRequested; text: "Request parameters to load the camera’s parameter classes and settings."; color: Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap }
            RowLayout {
                Layout.fillWidth: true; Layout.fillHeight: true; spacing: 12
                ListView {
                    id: classList
                    objectName: "cameraParameterClasses"
                    visible: root.category==="camera_advanced" && root.parameterClasses.length>0
                    Layout.preferredWidth: 180; Layout.fillHeight: true; clip: true; spacing: 4
                    model: root.parameterClasses
                    ScrollBar.vertical: ScrollBar { }
                    delegate: Button {
                        id: classButton
                        required property string modelData
                        objectName: "cameraClass_"+modelData
                        width: ListView.view.width; implicitHeight: Math.max(46,contentItem.implicitHeight+20)
                        onClicked: root.selectedClass=modelData
                        background: Rectangle { radius: 7; color: root.selectedClass===classButton.modelData ? Theme.accentSurface : classButton.down ? Theme.raised : Theme.background }
                        contentItem: Text { text: classButton.modelData; color: root.selectedClass===classButton.modelData ? Theme.text : Theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; verticalAlignment: Text.AlignVCenter }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8
                    Text { visible: root.category==="camera_advanced" && Boolean(root.selectedClass); text: root.selectedClass; color: Theme.text; font.pixelSize: 18; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    Text { Layout.fillWidth: true; visible: !root.filtered.length && (root.category==="camera_basic" || root.state.parametersRequested); text: root.state.connected ? "No matching parameters." : "Connect a camera to view its settings."; color: Theme.muted; font.pixelSize: 15; wrapMode: Text.WordWrap }
                    ListView {
                        id: featureList
                        objectName: "cameraFeatureList"
                        Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 10
                        model: root.filtered
                        ScrollBar.vertical: ScrollBar { }
                        delegate: Rectangle {
                            id: featureRow
                            required property var modelData
                            width: ListView.view.width; height: featureBody.implicitHeight+24; radius: 8; color: Theme.background
                            readonly property bool editable: !root.working && modelData.available && (modelData.writable || (root.restartAcquisition && root.state.acquiring && modelData.kind!=="command"))
                            ColumnLayout {
                                id: featureBody; anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12; spacing: 7
                                Text { visible: root.category==="camera_advanced"; text: featureRow.modelData.category+" · "+featureRow.modelData.name; color: Theme.muted; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                RowLayout {
                                    Layout.fillWidth: true; spacing: 12
                                    Text { text: featureRow.modelData.label; color: Theme.text; font.pixelSize: 16; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                                    Text { visible: featureRow.modelData.kind==="unavailable"; text: "Unavailable"; color: Theme.muted; font.pixelSize: 14 }
                                    Switch { visible: featureRow.modelData.kind==="boolean"; checked: Boolean(featureRow.modelData.value); enabled: featureRow.editable; onClicked: root.editFeature(featureRow.modelData,checked) }
                                    SelectField { visible: featureRow.modelData.kind==="enum"; Layout.preferredWidth: 230; implicitHeight: 46; model: featureRow.modelData.choices || []; currentIndex: model.indexOf(featureRow.modelData.value); enabled: featureRow.editable; onActivated: root.editFeature(featureRow.modelData,model[currentIndex]) }
                                    ActionButton { visible: featureRow.modelData.kind==="command"; text: "Execute"; implicitHeight: 46; enabled: featureRow.editable; onClicked: {
                                        var key=featureRow.modelData.key
                                        if(featureRow.modelData.name==="TriggerSoftware") control.cameraSend("execute",{key:key})
                                        else control.confirm("Execute camera command?",featureRow.modelData.label,"Execute",function(){control.cameraSend("execute",{key:key})})
                                    } }
                                    TouchField {
                                        visible: ["integer","float","string"].indexOf(featureRow.modelData.kind)>=0
                                        Layout.preferredWidth: 230; implicitHeight: 46
                                        value: featureRow.modelData.value===null ? "Unavailable" : String(featureRow.modelData.value)
                                        unit: featureRow.modelData.unit || ""; enabled: featureRow.editable
                                        onClicked: {
                                            var feature=featureRow.modelData
                                            if(feature.largeInteger) control.textEntry(feature.label,String(feature.value || "0"),21,false,function(value){root.editFeature(feature,value)})
                                            else if(feature.kind==="string") control.textEntry(feature.label,String(feature.value || ""),Math.min(feature.maxLength || 1024,1024),false,function(value){root.editFeature(feature,value)},true)
                                            else control.number(feature.label,Number(feature.value || 0),Math.max(feature.minimum,-9007199254740991),Math.min(feature.maximum,9007199254740991),feature.kind==="integer",function(value){root.editFeature(feature,value)})
                                        }
                                    }
                                }
                                Text { text: (featureRow.modelData.description || "")+(!featureRow.modelData.writable ? " · Read-only in the current camera state" : "")+(featureRow.modelData.increment ? " · Step "+featureRow.modelData.increment : ""); visible: Boolean(text); color: Theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            }
                        }
                    }
                }
            }
        }
    }
}
