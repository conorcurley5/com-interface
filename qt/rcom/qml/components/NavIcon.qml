import QtQuick

Canvas {
    id: root
    property string name: "bell"
    property color color: Theme.muted
    implicitWidth: 28
    implicitHeight: 28
    antialiasing: true
    onNameChanged: requestPaint()
    onColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        var ctx=getContext("2d")
        ctx.reset()
        var size=Math.min(width,height)
        ctx.translate((width-size)/2,(height-size)/2)
        ctx.scale(size/24,size/24)
        ctx.strokeStyle=root.color
        ctx.fillStyle=root.color
        ctx.lineWidth=1.8
        ctx.lineCap="round"
        ctx.lineJoin="round"
        function line(x1,y1,x2,y2) {ctx.moveTo(x1,y1);ctx.lineTo(x2,y2)}
        function circle(x,y,r) {ctx.moveTo(x+r,y);ctx.arc(x,y,r,0,Math.PI*2)}
        function box(x,y,w,h,r) {
            ctx.moveTo(x+r,y);ctx.lineTo(x+w-r,y);ctx.quadraticCurveTo(x+w,y,x+w,y+r)
            ctx.lineTo(x+w,y+h-r);ctx.quadraticCurveTo(x+w,y+h,x+w-r,y+h)
            ctx.lineTo(x+r,y+h);ctx.quadraticCurveTo(x,y+h,x,y+h-r)
            ctx.lineTo(x,y+r);ctx.quadraticCurveTo(x,y,x+r,y)
        }
        ctx.beginPath()
        if(name==="power") {
            line(12,2,12,12)
            ctx.moveTo(18.36,5.64);ctx.arc(12,12,9,-Math.PI/4,Math.PI*1.25,false)
        } else if(name==="sliders") {
            line(3,5,10,5);line(14,5,21,5);line(14,2,14,8)
            line(3,12,7,12);line(11,12,21,12);line(7,9,7,15)
            line(3,19,12,19);line(16,19,21,19);line(16,16,16,22)
        } else if(name==="route") {
            circle(5,5,3);circle(19,19,3)
            ctx.moveTo(8,5);ctx.lineTo(17,5);ctx.bezierCurveTo(22.3,5,22.3,13,17,13)
            ctx.lineTo(7,13);ctx.bezierCurveTo(2.5,13,2.5,19,7,19);ctx.lineTo(16,19)
        } else if(name==="hard-drive") {
            ctx.moveTo(3,12);ctx.lineTo(6,5);ctx.quadraticCurveTo(6.5,4,8,4)
            ctx.lineTo(16,4);ctx.quadraticCurveTo(17.5,4,18,5);ctx.lineTo(21,12)
            box(3,12,18,8,2)
            line(7,16,7.01,16);line(11,16,11.01,16)
        } else if(name==="bell") {
            ctx.moveTo(18,8);ctx.bezierCurveTo(18,4.7,15.3,2,12,2)
            ctx.bezierCurveTo(8.7,2,6,4.7,6,8);ctx.bezierCurveTo(6,14,3,15,3,17)
            ctx.lineTo(21,17);ctx.bezierCurveTo(21,15,18,14,18,8)
            ctx.moveTo(10,21);ctx.bezierCurveTo(10.7,22.3,13.3,22.3,14,21)
        } else if(name==="computer") {
            box(4,2,16,12,2);box(2,14,20,8,2)
            line(8,6,9,6);line(12,18,18,18);line(6,18,6.01,18)
        } else if(name==="engine") {
            line(7,3,15,3);line(11,3,11,6)
            line(2,10,2,18);line(2,14,5,14)
            ctx.moveTo(5,9);ctx.lineTo(8,9);ctx.lineTo(10,6);ctx.lineTo(16,6)
            ctx.lineTo(18,10);ctx.lineTo(22,10);ctx.lineTo(22,19);ctx.lineTo(18,19)
            ctx.lineTo(16,21);ctx.lineTo(9,21);ctx.lineTo(6,18);ctx.lineTo(5,18);ctx.closePath()
        } else if(name==="wifi") {
            ctx.moveTo(2,8.8);ctx.bezierCurveTo(7.5,3.7,16.5,3.7,22,8.8)
            ctx.moveTo(5,12.3);ctx.bezierCurveTo(8.9,8.8,15.1,8.8,19,12.3)
            ctx.moveTo(8.5,15.8);ctx.bezierCurveTo(10.5,14.1,13.5,14.1,15.5,15.8)
            line(12,20,12.01,20)
        } else if(name==="monitor") {
            box(2,3,20,14,2);line(8,21,16,21);line(12,17,12,21)
        } else if(name==="maximize") {
            line(9,3,3,3);line(3,3,3,9);line(15,3,21,3);line(21,3,21,9)
            line(3,15,3,21);line(3,21,9,21);line(15,21,21,21);line(21,21,21,15)
        } else if(name==="minimize") {
            line(3,9,9,9);line(9,9,9,3);line(15,3,15,9);line(15,9,21,9)
            line(3,15,9,15);line(9,15,9,21);line(15,21,15,15);line(15,15,21,15)
        } else if(name==="camera") {
            box(2,6,20,15,2);circle(12,13,4)
            ctx.moveTo(6,6);ctx.lineTo(8,3);ctx.lineTo(16,3);ctx.lineTo(18,6)
        } else if(name==="chevron-down") {
            ctx.moveTo(6,9);ctx.lineTo(12,15);ctx.lineTo(18,9)
        } else if(name==="play") {
            ctx.moveTo(7,4);ctx.lineTo(20,12);ctx.lineTo(7,20);ctx.closePath();ctx.fill()
        } else if(name==="pause") {
            box(6,4,4,16,1);box(14,4,4,16,1);ctx.fill()
        } else if(name==="pencil") {
            ctx.moveTo(4,16);ctx.lineTo(4,21);ctx.lineTo(9,21);ctx.lineTo(21,9)
            ctx.lineTo(16,4);ctx.closePath();line(13,7,18,12);line(4,16,9,21)
        } else if(name==="trash") {
            line(3,6,21,6);box(8,2,8,4,1)
            ctx.moveTo(5,6);ctx.lineTo(6,21);ctx.lineTo(18,21);ctx.lineTo(19,6)
            line(10,10,10,17);line(14,10,14,17)
        } else if(name==="heart") {
            ctx.moveTo(12,21);ctx.lineTo(3.4,12.5);ctx.bezierCurveTo(-2,7,5,-0.5,10.5,5)
            ctx.lineTo(12,6.5);ctx.lineTo(13.5,5);ctx.bezierCurveTo(19,-0.5,26,7,20.6,12.5)
            ctx.lineTo(12,21)
        }
        ctx.stroke()
    }
}
