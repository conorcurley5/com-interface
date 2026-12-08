import QtQuick

Item {
    id: root
    property bool running: false
    property real speed: 0
    Rectangle { anchors.centerIn: parent; width: Math.min(parent.width,parent.height)-16; height: width; radius: width/2; color: Theme.sidebar; border.width: 1; border.color: Theme.line }
    Item {
        id: rotor
        width: Math.min(parent.width,parent.height)-44
        height: width
        anchors.centerIn: parent
        RotationAnimator on rotation { from: 0; to: root.speed < 0 ? -360 : 360; duration: 4000; loops: Animation.Infinite; running: root.running }
        Repeater {
            model: 8
            Item {
                required property int index
                anchors.fill: parent
                rotation: index*45
                Rectangle { width: 22; height: rotor.height*0.29; radius: 7; color: index===0 ? Theme.accent : "#414a51"; anchors.horizontalCenter: parent.horizontalCenter; y: 8 }
            }
        }
        Rectangle { anchors.centerIn: parent; width: parent.width*0.29; height: width; radius: width/2; color: Theme.raised; border.color: "#59646b"; border.width: 1
            Rectangle { anchors.centerIn: parent; width: 14; height: 14; radius: 7; color: Theme.accent }
        }
    }
}
