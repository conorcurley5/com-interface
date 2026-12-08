import QtQuick

Canvas {
    id: root
    property var values: []
    onValuesChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var max = 1
        for(var i=0;i<values.length;i++) max = Math.max(max, Math.abs(values[i]))
        max *= 1.2
        ctx.strokeStyle = Theme.line; ctx.lineWidth = 1
        for(var j=1;j<4;j++) { ctx.beginPath(); ctx.moveTo(0,height*j/4); ctx.lineTo(width,height*j/4); ctx.stroke() }
        if(values.length < 2) return
        ctx.beginPath()
        for(var n=0;n<values.length;n++) {
            var x = width*n/Math.max(119,values.length-1)
            var y = height/2 - Number(values[n])/max*(height/2-8)
            if(n===0) ctx.moveTo(x,y); else ctx.lineTo(x,y)
        }
        ctx.lineWidth = 2.5; ctx.strokeStyle = Theme.accent; ctx.stroke()
    }
}
