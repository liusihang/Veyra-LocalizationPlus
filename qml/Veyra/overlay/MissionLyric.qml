// SPDX-License-Identifier: GPL-3.0-only
// One timed lyric on the 1920 x 1080 video canvas. Loaded only for story music.
pragma ComponentBehavior: Bound
import QtQuick

Item {
    id: root
    objectName: "missionLyric"
    property var song: null
    property int mode: 0
    property real bottomLimit: 1080
    property var obstacles: []
    property bool reducedMotion: false
    property string fallbackFont: "sans-serif"
    enabled: false
    focus: false
    activeFocusOnTab: false

    // The alternate edits share the typography of their parent song.
    readonly property string take: String(song?.audioId || "").replace(/^mission:/, "")
    readonly property string key: take === "8d3d71c4" ? "04" : take.replace(/^([0-9]{2})[a-z]$/, "$1")
    readonly property var cue: song?.cues?.find(c => c.index === song.currentIndex) || null
    readonly property string sourceText: String(cue?.original || "").trim()
    readonly property string translation: mode === 1 ? "" : String(cue?.translation || "").trim()
    readonly property bool bilingual: mode === 2 && !!translation && !!sourceText && translation !== sourceText
    readonly property bool han: /[\u3400-\u9fff\uf900-\ufaff]/.test(translation)
    readonly property bool vertical: key === "03" && han
    readonly property bool condensed: design.face === "cond"
    readonly property var design: profile(key)
    readonly property string original: condensed ? sourceText.toUpperCase() : sourceText
    readonly property string mainText: vertical ? Array.from(translation.replace(/　/g, "")).join("\n")
                                               : translation || original
    readonly property real pitch: vertical ? (mainText.split("\n").length - 1)*41 : 0

    // Convert the authored ASS sizes to Qt pixels using each font’s metrics.
    function style(face, tint, silver, space, tracking, cn, en, step) {
        return {face, tint, silver, space, tracking, step,
                primary: Math.round(cn * (face === "cond" ? .6906077 : .6958942)),
                source: Math.round(en * (face === "cond" ? .7412898 : .6958942))}
    }
    function profile(id) {
        switch (id) {
        case "01": return style("italic","#F9DDA4","#E2E0D8",3.41,.19,46,33,36)
        case "02": return style("italic","#FFE8C8","#F6D8C5",5.09,.32,48,33,38)
        case "03": return style("italic","#F5DAB6","#EFDDD0",3.71,.23,46,33,46)
        case "04": return style("italic","#FFD2CC","#FBECDD",3.02,.25,46,33,36)
        case "05": case "06": case "07": case "08": case "09": case "10": case "11":
            return style("roman","#FFE7BB","#F4ECDD",2.44,.33,45,32,36)
        case "12": return style("cond","#FFE7B3","#FFF0ED",2.44,2.53,48,34,37)
        case "13": return style("cond","#F2D7F0","#F6EADF",1.61,1.61,47,33,37)
        case "14": return style("roman","#F9D6CD","#E2D6D9",4.52,.67,46,32,36)
        case "15": return style("cond","#FFB688","#F6E7D7",1.44,1.33,46,33,36)
        case "16": return style("cond","#FFDD8F","#FFF3D5",1.84,1.61,46,33,36)
        case "17": return style("italic","#C8F6EE","#F2F9FF",3.36,.32,46,33,36)
        default: return style("roman","#FFE7BB","#F4ECDD",2.44,.33,45,32,36)
        }
    }

    FontLoader {
        id: chinese
        source: root.condensed ? "fonts/NotoSansCJKsc-Bold.otf" : "fonts/NotoSerifCJKsc-Medium.otf"
    }
    FontLoader {
        id: latin
        source: root.condensed ? "fonts/BarlowCondensed-SemiBold.ttf"
            : root.design.face === "italic" ? "fonts/Garamond-Italic.ttf" : "fonts/Garamond-Roman.ttf"
    }

    readonly property real firstCentre: Math.max(21, (main.implicitHeight - pitch)/2 + 3)
    readonly property real secondCentre: firstCentre + pitch + (vertical ? design.step
        : Math.max(design.step, (main.implicitHeight + sub.implicitHeight)/2 - 2))
    readonly property real textWidth: Math.max(64, main.implicitWidth, bilingual ? sub.implicitWidth : 0) + 12
    readonly property real textHeight: Math.max(64, Math.ceil(bilingual ? secondCentre + sub.implicitHeight/2 + 5
        : firstCentre + (main.implicitHeight + pitch)/2 + 5))
    readonly property real fit: Math.min(1, 1660 / textWidth, 680 / textHeight)
    readonly property rect bounds: place()
    width: bounds.width
    height: bounds.height
    visible: !!mainText
    function place() {
        const w = textWidth*fit, h = textHeight*fit
        const x = (vertical ? 1765 : 1784) - w + 6
        // Keep the entire horizontal block above dialogue and interaction prompts.
        const ceiling = Math.min(1080*.748, bottomLimit)
        let top = ceiling - h
        if (vertical) top = Math.min(top, 183 - firstCentre*fit)
        const blockers = obstacles.filter(r => r.width > 0 && r.height > 0
            && x < r.x+r.width && x+w > r.x).sort((a,b) => b.y-a.y)
        for (const r of blockers) {
            if (top < r.y+r.height && top+h > r.y) top = r.y-h-8
        }
        if (top >= 48) return Qt.rect(x,top,w,h)
        return Qt.rect(0,0,0,0)
    }

    Item {
        width: root.textWidth
        height: root.textHeight
        transformOrigin: Item.TopLeft
        scale: root.fit
        GameSubCaption.CaptionText {
            id: main
            objectName: "missionLyricPrimary"
            x: root.vertical ? parent.width - 22 - width/2 : 6
            width: root.vertical ? implicitWidth : parent.width-12
            y: root.firstCentre + root.pitch/2 - implicitHeight/2
            text: root.mainText
            color: root.design.tint
            styleColor: "#cf100d0d"
            strongOutline: false
            textFormat: Text.PlainText
            horizontalAlignment: root.vertical ? Text.AlignHCenter : Text.AlignRight
            lineHeightMode: root.vertical ? Text.FixedHeight : Text.ProportionalHeight
            lineHeight: root.vertical ? 41 : 1
            font.family: root.han ? chinese.name || root.fallbackFont
                : root.translation ? root.fallbackFont : latin.name || root.fallbackFont
            font.pixelSize: root.design.primary
            font.letterSpacing: root.han ? root.design.space : root.design.tracking
            font.weight: root.han ? (root.condensed ? Font.Bold : Font.Medium)
                : root.condensed ? Font.DemiBold : Font.Normal
            font.italic: !root.translation && root.design.face === "italic"
        }
        GameSubCaption.CaptionText {
            id: sub
            objectName: "missionLyricOriginal"
            x: 6
            width: parent.width-12
            y: root.secondCentre - implicitHeight/2
            visible: root.bilingual
            text: root.bilingual ? root.original : ""
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignRight
            color: root.design.silver
            styleColor: "#cf100d0d"
            strongOutline: false
            font.family: latin.name || root.fallbackFont
            font.pixelSize: root.design.source
            font.letterSpacing: root.design.tracking
            font.weight: root.condensed ? Font.DemiBold : Font.Normal
            font.italic: root.design.face === "italic"
        }
    }
    // Keep adjacent lines continuous. Only fade when entering from a blank.
    opacity: mainText ? 1 : 0
    Behavior on opacity {
        enabled: !root.reducedMotion && root.visible
        NumberAnimation { duration: 150 }
    }
}
