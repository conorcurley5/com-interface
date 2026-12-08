import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"

ApplicationWindow {
    id: app
    width: 1280
    height: 800
    minimumWidth: 1024
    minimumHeight: 600
    visible: true
    visibility: fullScreen ? Window.FullScreen : Window.Windowed
    title: "RCOM · Instrument Control"
    color: Theme.background
    palette.window: Theme.surface
    palette.windowText: Theme.text
    palette.base: Theme.background
    palette.alternateBase: Theme.inset
    palette.text: Theme.text
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.highlight: Theme.accentSurface
    palette.highlightedText: Theme.text
    palette.mid: Theme.line
    font.family: Qt.platform.os === "osx" ? "Helvetica Neue" : "DejaVu Sans"
    font.pixelSize: 16
    property var data: backend.stateData
    property var status: data.status || ({})
    readonly property real standstillTolerance: config.standstill_tolerance===undefined ? 5 : config.standstill_tolerance
    readonly property bool reportedMoving: Boolean(status.moving) || Math.abs(status.velocityActual || 0)>standstillTolerance
    readonly property bool standstillPending: Number.isFinite(status.velocityActual) && data.standstill!==undefined && !Boolean(data.standstill.settled)
    property var config: data.config || ({max_speed:1500,min_position:-100000,max_position:100000})
    readonly property var motionUnits: ({velocity:"RPM",position:"10⁻³ rev",acceleration:"RPM/s"})
    property var run: data.run || ({state:"idle",step:0,total:0,elapsed:0})
    property int page: 0
    onPageChanged: if(notificationsReady) interaction("Navigate",{page:page})
    property real speedValue: 500
    property real positionValue: 0
    property bool available: backend.serviceConnected && Boolean(data.online)
    property bool ready: available && Boolean(data.ready) && !data.busy && !Boolean((hostSettings.updates || {}).busy) && !Boolean((hostSettings.firmware || {}).active)
    property bool idle: available && !data.busy && !status.busy && !Boolean((hostSettings.updates || {}).busy) && !Boolean((hostSettings.firmware || {}).active)
    property bool canStop: backend.serviceConnected && !data.stopping && !Boolean((hostSettings.firmware || {}).serialPaused)
    property var notifications: []
    property int unreadNotifications: 0
    property var currentToast: null
    property var toastQueue: []
    readonly property var notificationSettings: Object.assign({enabled:true,showInfo:true,showWarnings:true,showErrors:true,durationMs:3000,showProgress:true,pauseOnHover:false},hostSettings.notifications || {})
    readonly property string notificationSettingsKey: JSON.stringify(notificationSettings)
    onNotificationSettingsKeyChanged: {
        toastQueue=toastQueue.filter(function(entry){return app.popupAllowed(entry.level)})
        if(currentToast && !popupAllowed(currentToast.level)) dismissToast()
    }
    readonly property int toastDuration: notificationSettings.durationMs
    property int activeToastDuration: 3000
    property real toastRemainingMs: 0
    property real toastLastTick: 0
    onToastDurationChanged: {
        if(currentToast) { activeToastDuration=toastDuration; toastRemainingMs=toastDuration; toastLastTick=Date.now() }
    }
    property bool notificationsReady: false
    property var notificationSources: ({})
    property var seenEvents: []
    property bool eventsInitialized: false
    readonly property var notificationItems: {
        var items=[],seen={}
        notifications.concat(backend.eventsData || []).forEach(function(entry){
            var key=entry.time+"|"+entry.message
            if(!seen[key]) {seen[key]=true;items.push(entry)}
        })
        return items
    }
    readonly property string attentionText: !backend.serviceConnected ? "Control service is offline. Reconnecting automatically…" : (hostSettings.firmware || {}).active ? "Module firmware update in progress. Finish the update in Settings → Instrument → Module firmware." : !available ? (data.linkMessage || "Waiting for controller…") : data.error || (data.recoveryRequired ? "Connection requires recovery. Verify the instrument is clear, then recover to confirm zero velocity." : "")
    readonly property string motionSummary: data.stopping ? "Verifying stop…" : run.state==="running" ? "Recipe running · step "+run.step+" / "+run.total : data.busy ? "Operation in progress…" : ready ? "Ready for motion" : "Motion locked"
    property string confirmTitle: ""
    property string confirmText: ""
    property string confirmAction: "Continue"
    property var confirmCallback
    property bool editorOpen: false
    property bool mediaPreviewOpen: false
    property bool screenshotPending: false
    property string observedRunId: ""
    property string completedRunId: ""
    readonly property bool cameraPreviewActive: page===0 || page===4
    onCameraPreviewActiveChanged: cameraBackend.setPreviewActive(cameraPreviewActive)
    onRunChanged: Qt.callLater(syncRecipeRun)
    function syncRecipeRun() {
        var id=run.runId || ""
        if(!id) return
        if(id!==observedRunId) {
            observedRunId=id
            closeDialogs(); page=4; wakeDisplay()
        }
        if(run.state==="completed" && completedRunId!==id) {
            completedRunId=id
            if(run.recording && run.recording.url && !run.recording.error) {
                closeDialogs(); page=4; recipeRun.showVideo()
            }
        }
    }
    property var hostSettings: ({network:{},display:{}})
    property var networkSettings: ({})
    property var displaySettings: ({})
    property var storageSettings: ({})
    property var serialSettings: ({ports:[],busy:false,reason:"Checking serial ports…"})
    property var cameraState: cameraBackend.stateData
    function cameraSend(action, fields) { interaction("Camera command: "+action,fields || {}); cameraBackend.command(action, JSON.stringify(fields || {})) }
    property bool dimmed: false
    signal closeDialogs()
    function syncHostSettings() {
        if(data.hostSettings && JSON.stringify(data.hostSettings)!==JSON.stringify(hostSettings)) {
            if(JSON.stringify(data.hostSettings.network)!==JSON.stringify(networkSettings)) networkSettings=data.hostSettings.network || ({})
            if(JSON.stringify(data.hostSettings.display)!==JSON.stringify(displaySettings)) displaySettings=data.hostSettings.display || ({})
            if(JSON.stringify(data.hostSettings.storage)!==JSON.stringify(storageSettings)) storageSettings=data.hostSettings.storage || ({})
            if(data.hostSettings.serial && JSON.stringify(data.hostSettings.serial)!==JSON.stringify(serialSettings)) serialSettings=data.hostSettings.serial
            hostSettings=data.hostSettings
        }
    }
    Component.onCompleted: { syncHostSettings(); notificationsReady=true; syncNotificationSources(); cameraBackend.setPreviewActive(cameraPreviewActive); Qt.callLater(syncRecipeRun) }
    Component.onDestruction: { if(cameraBackend) cameraBackend.setPreviewActive(false) }
    onAttentionTextChanged: { if(notificationsReady) Qt.callLater(syncNotificationSources) }

    function send(action, params) { backend.command(action, JSON.stringify(params || {})) }
    function interaction(event,details,level) {if(backend.serviceConnected && (hostSettings.sessions || {}).available) backend.command("session_event",JSON.stringify({event:event,details:details || {},level:level || "info"}))}
    function number(title, value, low, high, whole, callback) { interaction("Number entry opened",{field:title}); numberPad.edit(title,value,low,high,whole,callback) }
    function textEntry(title, value, maximum, secret, callback, allowEmpty) {
        interaction("Text entry opened",{field:title,secret:Boolean(secret)})
        textKeyboard.heading=title; textKeyboard.placeholder=secret ? "Enter password" : "Enter a value"
        textKeyboard.value=value; textKeyboard.maximumLength=maximum; textKeyboard.passwordMode=secret
        textKeyboard.trimValue=false; textKeyboard.allowEmpty=Boolean(secret || allowEmpty); textKeyboard.applyValue=callback
        textKeyboard.caps=false; textKeyboard.symbols=false; textKeyboard.open()
    }
    function confirm(title, text, action, callback) {
        interaction("Confirmation opened",{title:title,action:action})
        confirmTitle=title; confirmText=text; confirmAction=action; confirmCallback=callback; confirmation.open()
    }
    function format(value, digits) { return value === undefined || !available ? "—" : Number(value).toLocaleString(Qt.locale("en_IE"), "f", digits || 0) }
    function popupAllowed(level) {
        return notificationSettings.enabled && (level==="error" ? notificationSettings.showErrors : level==="warning" ? notificationSettings.showWarnings : notificationSettings.showInfo)
    }
    function notify(text,error,level,when) {
        if(!text) return
        var now=Date.now()
        var severity=level || (error ? "error" : "info")
        if(notifications.some(function(item){return item.message===text && item.level===severity && now-item.createdAt<2000})) return
        interaction("Notification",{message:text},severity)
        var entry={time:when || Qt.formatTime(new Date(),"HH:mm:ss"),message:text,level:severity,createdAt:now}
        var items=notifications.slice(); items.unshift(entry); notifications=items.slice(0,40)
        if(!notificationCenter.visible) {
            unreadNotifications++
            if(popupAllowed(severity)) {
                var queue=toastQueue.slice(); queue.push(entry); toastQueue=queue.slice(-20)
                if(currentToast===null) showNextToast()
            }
        }
    }
    function showNextToast() {
        var queue=toastQueue.filter(function(entry){return app.popupAllowed(entry.level)})
        if(!queue.length) {currentToast=null;toastQueue=[];toastRemainingMs=0;return}
        currentToast=queue.shift(); toastQueue=queue
        activeToastDuration=toastDuration; toastRemainingMs=activeToastDuration; toastLastTick=Date.now()
    }
    function dismissToast() { currentToast=null; showNextToast() }
    function hideToasts() { currentToast=null; toastQueue=[]; toastRemainingMs=0 }
    function openNotifications() { notificationCenter.open() }
    function syncNotificationSources() {
        if(!notificationsReady) return
        var sources={attention:attentionText,config:data.configError || "",host:hostSettings.error || "",power:(hostSettings.power || {}).error || "",storage:storageSettings.error || "",sessionLog:(hostSettings.sessions || {}).loggingError || "",hostNotice:hostSettings.notice || "",storageNotice:storageSettings.notice || ""}
        Object.keys(sources).forEach(function(key){
            var message=sources[key]
            if(message && message!==notificationSources[key]) {
                var level=key.indexOf("Notice")>=0 ? "info" : key==="attention" && !data.error && backend.serviceConnected ? "warning" : "error"
                notify(message,level==="error",level)
            }
        })
        notificationSources=sources
        var events=backend.eventsData || []
        if(eventsInitialized) {
            events.slice().reverse().forEach(function(entry){
                var key=entry.time+"|"+entry.level+"|"+entry.message
                if(seenEvents.indexOf(key)<0) notify(entry.message,entry.level==="error",entry.level,entry.time)
            })
        }
        // Existing history is retained in the center; only newly arriving events pop up.
        var keys=events.map(function(entry){return entry.time+"|"+entry.level+"|"+entry.message})
        var unique={}
        seenEvents=keys.concat(seenEvents).filter(function(key){if(unique[key]) return false; unique[key]=true; return true}).slice(0,240)
        eventsInitialized=true
    }
    function wakeDisplay() { dimmed=false; if(idleTimer.eligible) idleTimer.restart(); else idleTimer.stop() }
    function stopMotion() { wakeDisplay(); closeDialogs(); numberPad.close(); textKeyboard.close(); confirmation.close(); notificationCenter.close(); send("stop") }
    Connections {
        target: backend
        function onMessage(text, error) { app.notify(text,error) }
    }
    Connections {
        target: cameraBackend
        function onMessage(text, error) { app.notify(text,error) }
    }

    Rectangle {
        id: navigation
        width: 94
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        color: Theme.sidebar
        Rectangle { width: 1; anchors.right: parent.right; height: parent.height; color: Theme.line }
        Column {
            y: 20; width: parent.width; spacing: 6
            Repeater {
                model: [{label:"Control",icon:"sliders"},{label:"Recipes",icon:"route"},{label:"Storage",icon:"hard-drive"},{label:"Settings",icon:"settings"}]
                Button {
                    id: navButton
                    objectName: "nav"+index
                    required property var modelData
                    required property int index
                    width: 82; height: app.height<700 ? 68 : 82; x: 6
                    onClicked: { app.page=index===1 && app.run.state==="running" ? 4 : index; if(index===2 && backend.serviceConnected && !app.storageSettings.busy) app.send("storage_refresh") }
                    readonly property bool current: app.page===index || (index===1 && app.page===4)
                    background: Rectangle { color: navButton.current ? Theme.accentSurface : navButton.down ? Theme.raised : "transparent"; radius: 10 }
                    contentItem: Column {
                        spacing: 6
                        Item {
                            width: 29; height: 29; anchors.horizontalCenter: parent.horizontalCenter
                            NavIcon { anchors.fill: parent; name: navButton.modelData.icon; color: navButton.current ? Theme.accent : Theme.muted; visible: name!=="settings" }
                            Text { text: "⚙"; visible: navButton.modelData.icon==="settings"; anchors.centerIn: parent; font.pixelSize: 29; color: navButton.current ? Theme.accent : Theme.muted }
                        }
                        Text { text: navButton.modelData.label; anchors.horizontalCenter: parent.horizontalCenter; font.pixelSize: 13; color: navButton.current ? Theme.text : Theme.muted }
                    }
                    Accessible.name: modelData.label
                }
            }
        }
        ColumnLayout {
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.margins: 8; spacing: 10
            Button {
                id: notificationButton; objectName: "notificationsButton"
                Layout.fillWidth: true; implicitHeight: 70
                onClicked: notificationCenter.open()
                background: Rectangle { radius: 9; color: notificationCenter.visible ? Theme.accentSurface : notificationButton.down ? Theme.raised : "transparent" }
                contentItem: Column {
                    spacing: 6
                    NavIcon { name: "bell"; width: 27; height: 27; color: app.attentionText || app.unreadNotifications>0 ? Theme.amber : Theme.muted; anchors.horizontalCenter: parent.horizontalCenter }
                    Text { text: "Notifications"; color: Theme.muted; font.pixelSize: 11; anchors.horizontalCenter: parent.horizontalCenter }
                }
                Rectangle {
                    anchors.top: parent.top; anchors.right: parent.right; anchors.margins: 5
                    width: 20; height: 20; radius: 10; color: app.attentionText ? Theme.danger : Theme.accent
                    visible: app.unreadNotifications>0 || Boolean(app.attentionText)
                    Text { anchors.centerIn: parent; text: Math.min(99,Math.max(app.unreadNotifications,app.attentionText ? 1 : 0)); color: Theme.ink; font.pixelSize: 11; font.weight: Font.Bold }
                }
                Accessible.name: "Notifications"
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: Theme.line }
            Button {
                objectName: "connectionIndicator"; Layout.fillWidth: true; implicitHeight: 62
                onClicked: notificationCenter.open()
                background: Rectangle { color: "transparent" }
                contentItem: Column {
                    spacing: 6
                    Rectangle { width: 8; height: 8; radius: 4; color: !backend.serviceConnected ? Theme.danger : app.available ? Theme.accent : Theme.amber; anchors.horizontalCenter: parent.horizontalCenter }
                    Text { objectName: "connectionLabel"; text: !backend.serviceConnected ? "Offline" : app.available ? "Online" : "Connecting"; color: Theme.muted; font.pixelSize: 11; anchors.horizontalCenter: parent.horizontalCenter }
                    Text { text: "SIMULATION"; visible: Boolean(app.data.simulated); color: Theme.amber; font.pixelSize: 9; font.weight: Font.Bold; anchors.horizontalCenter: parent.horizontalCenter }
                }
                Accessible.name: !backend.serviceConnected ? "Service offline" : app.available ? "Controller online" : "Controller connecting"
            }
            Text { text: "RAPID"; color: Theme.muted; font.pixelSize: 10; font.letterSpacing: 2; Layout.alignment: Qt.AlignHCenter }
        }
    }

    ColumnLayout {
        id: content
        anchors.left: navigation.right; anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
        anchors.leftMargin: (app.page===1 || app.page===3) ? 0 : 26; anchors.rightMargin: (app.page===1 || app.page===3) ? 0 : 26; anchors.topMargin: (app.page===1 || app.page===3) ? 0 : 24; anchors.bottomMargin: (app.page===1 || app.page===3) ? 0 : 24
        spacing: 14
        StackLayout {
            currentIndex: app.page
            Layout.fillWidth: true; Layout.fillHeight: true
            ControlPage { control: app }
            RecipesPage { control: app }
            ColumnLayout {
                spacing: 18
                Text { text: "Storage"; color: Theme.text; font.pixelSize: 29; font.weight: Font.Medium }
                StorageSettings { control: app; Layout.fillWidth: true; Layout.fillHeight: true }
            }
            SettingsPage { control: app }
            RecipeRunPage { id: recipeRun; control: app }
        }
    }

    Timer {
        id: toastTimer; interval: 33; repeat: true
        running: app.currentToast!==null && !(app.notificationSettings.pauseOnHover && notificationToast.hovered)
        onRunningChanged: { if(running) app.toastLastTick=Date.now() }
        onTriggered: {
            var now=Date.now()
            app.toastRemainingMs=Math.max(0,app.toastRemainingMs-(now-app.toastLastTick))
            app.toastLastTick=now
            if(app.toastRemainingMs<=0) app.dismissToast()
        }
    }
    NotificationToast { id: notificationToast; control: app }
    NotificationCenter { id: notificationCenter; control: app; sidebarWidth: navigation.width }
    NumberPad { id: numberPad }
    NameKeyboard { id: textKeyboard; objectName: "settingsKeyboard" }
    TapHandler { onPressedChanged: { if(pressed) {app.wakeDisplay(); if(!textKeyboard.visible && !numberPad.visible) app.interaction("Touch interaction",{page:app.page})} } }
    Timer {
        id: idleTimer
        interval: Math.max(1, app.hostSettings.display.idleDimSeconds || 0)*1000
        readonly property bool eligible: (app.hostSettings.display.idleDimSeconds || 0)>0 && !app.data.busy && app.run.state!=="running" && !app.reportedMoving && !app.standstillPending && !Boolean((app.hostSettings.firmware || {}).active) && !app.editorOpen && !app.mediaPreviewOpen && !textKeyboard.visible && !numberPad.visible && !confirmation.visible && !notificationCenter.visible
        running: eligible
        onTriggered: app.dimmed=true
    }
    Connections {
        target: backend
        function onChanged() {
            app.syncHostSettings(); Qt.callLater(app.syncNotificationSources)
            if(app.data.busy || app.run.state==="running" || app.reportedMoving || app.standstillPending || Boolean((app.hostSettings.firmware || {}).active) || !(app.hostSettings.display.idleDimSeconds || 0)) app.dimmed=false
        }
    }
    Rectangle {
        anchors.fill: parent; z: 5; color: "#000000"; opacity: 0.85; visible: app.dimmed
        MouseArea { objectName: "idleWakeArea"; anchors.fill: parent; onPressed: app.wakeDisplay() }
    }
    ActionButton {
        id: screenshotButton; objectName: "screenshotButton"
        parent: Overlay.overlay; z: 9999
        implicitWidth: 48; implicitHeight: 48; padding: 12
        iconName: "camera"; accessibleName: "Save screenshot to Images"
        x: overlayStop.visible ? overlayStop.x-width-12 : app.width-width-16
        y: app.height-height-(overlayStop.visible ? 16 : app.editorOpen || app.mediaPreviewOpen ? 88 : app.page===1 || app.page===2 || app.page===3 ? 112 : 16)
        opacity: app.screenshotPending ? 0 : enabled ? 0.85 : 0.35
        enabled: backend.serviceConnected && Boolean(app.storageSettings.screenshotInbox) && !app.storageSettings.busy && !app.screenshotPending
        ToolTip.visible: hovered && !app.screenshotPending
        ToolTip.text: accessibleName
        onClicked: { app.wakeDisplay(); app.screenshotPending=true; screenshotTimer.restart() }
    }
    Timer {
        id: screenshotTimer; interval: 120
        onTriggered: { backend.captureScreenshot(app); app.screenshotPending=false }
    }
    ActionButton {
        id: overlayStop
        objectName: "overlayStopButton"
        parent: Overlay.overlay
        z: 10000
        x: app.width - width - 26; y: app.height - height - 14
        width: 180; height: 56
        text: "■  Stop motion"; destructive: true
        visible: ((app.page===0 || app.page===4 || app.run.state==="running") && (numberPad.visible || textKeyboard.visible || confirmation.visible || app.dimmed)) || (app.run.state==="running" && app.mediaPreviewOpen)
        enabled: app.canStop
        onClicked: app.stopMotion()
    }
    Popup {
        id: confirmation
        width: Math.min(580, app.width-50); height: confirmBody.implicitHeight+48; anchors.centerIn: Overlay.overlay
        padding: 24; modal: true; dim: true; closePolicy: Popup.CloseOnEscape
        background: Rectangle { color: Theme.surface; radius: 16; border.color: Theme.line }
        ColumnLayout {
            id: confirmBody; width: parent.width; spacing: 22
            Text { text: app.confirmTitle; color: Theme.text; font.pixelSize: 25; font.weight: Font.Medium; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            Text { text: app.confirmText; color: Theme.muted; font.pixelSize: 17; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            RowLayout {
                Layout.fillWidth: true
                ActionButton { text: "Cancel"; Layout.fillWidth: true; onClicked: confirmation.close() }
                ActionButton { objectName: "confirmationApplyButton"; text: app.confirmAction; primary: true; Layout.fillWidth: true; onClicked: { confirmation.close(); app.confirmCallback() } }
            }
        }
    }
}
