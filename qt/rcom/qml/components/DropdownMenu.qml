import QtQuick
import QtQuick.Controls

Menu {
    id: root
    popupType: Popup.Item
    padding: 6
    margins: 12
    palette.window: Theme.surface
    palette.windowText: Theme.text
    palette.text: Theme.text
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.highlight: Theme.accentSurface
    palette.highlightedText: Theme.text
    delegate: DropdownMenuItem { }
    background: Rectangle { color: Theme.surface; border.color: Theme.line; radius: 9 }
}
