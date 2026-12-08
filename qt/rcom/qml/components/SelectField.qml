import QtQuick
import QtQuick.Controls

ComboBox {
    id: root
    implicitHeight: 50
    implicitWidth: 230
    leftPadding: 14
    rightPadding: 40
    font.pixelSize: 15
    opacity: enabled ? 1 : 0.4
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.base: Theme.background
    palette.text: Theme.text
    palette.highlight: Theme.accentSurface
    palette.highlightedText: Theme.text
    contentItem: Text {
        text: root.displayText
        font: root.font
        color: Theme.text
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    indicator: NavIcon {
        name: "chevron-down"
        color: root.popup.visible ? Theme.accent : Theme.muted
        width: 20; height: 20
        x: root.width-width-12; y: (root.height-height)/2
    }
    background: Rectangle {
        radius: 9
        color: root.down ? Theme.pressed : Theme.background
        border.color: root.activeFocus || root.popup.visible ? Theme.accent : Theme.line
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        objectName: root.objectName ? root.objectName+"Option"+index : ""
        width: ListView.view ? ListView.view.width : root.width-12
        implicitHeight: 50
        padding: 12
        highlighted: root.highlightedIndex===index
        contentItem: Text {
            text: root.textRole ? option.modelData[root.textRole] : String(option.modelData)
            color: option.enabled ? Theme.text : Theme.muted
            font: root.font
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle { radius: 6; color: option.down ? Theme.pressed : option.highlighted || option.hovered ? Theme.accentSurface : "transparent" }
    }
    popup: Popup {
        y: root.height+6
        width: root.width
        implicitHeight: Math.min(320,contentItem.implicitHeight+12)
        padding: 6; margins: 12
        background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 9 }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: root.delegateModel
            currentIndex: root.highlightedIndex
            ScrollBar.vertical: ScrollBar { }
        }
    }
}
