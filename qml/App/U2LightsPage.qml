import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 stick-ring lights. The theme is the pad's own setting and
// changes at once; the colours of each theme belong to the profile and are
// saved with it.
U2Page {
    id: page
    sections: ["lights"]
    readonly property var l: page.s.lights || ({})

    function col(sec, key) { return (page.l[sec] && page.l[sec][key]) || "#000000" }
    function hex(c) { return c.toString().substring(0, 7) }
    function setLight(sec, key, v) {
        var c = JSON.parse(JSON.stringify(page.l))
        c[sec][key] = v
        page.set("lights", "", c)
    }

    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Light theme")
        U2Page.Pills {
            width: parent.width; value: u2.theme
            options: u2.themes
            onChosen: function (v) { u2.setTheme(v) }
        }
        U2Page.Label { width: parent.width
                       text: qsTranslate("UI", "The theme applies right away to every profile. The colours below are this profile's.") }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Dynamic")
        Row {
            spacing: 24
            ColorField { label: qsTranslate("UI", "Colour"); value: page.col("dynamic", "color")
                         onPicked: function (c) { page.setLight("dynamic", "color", page.hex(c)) } }
            ColorField { label: qsTranslate("UI", "Background"); value: page.col("dynamic", "background")
                         onPicked: function (c) { page.setLight("dynamic", "background", page.hex(c)) } }
        }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Wheel")
        Row {
            spacing: 24
            ColorField { label: qsTranslate("UI", "Colour"); value: page.col("hotwheel", "color")
                         onPicked: function (c) { page.setLight("hotwheel", "color", page.hex(c)) } }
            ColorField { label: qsTranslate("UI", "Background"); value: page.col("hotwheel", "background")
                         onPicked: function (c) { page.setLight("hotwheel", "background", page.hex(c)) } }
        }
        U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Speed"); from: 1; to: 15
                           value: (page.l.hotwheel && page.l.hotwheel.speed) || 1
                           onMoved: function (x) { page.setLight("hotwheel", "speed", Math.round(x)) } }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Custom")
        ColorField {
            label: qsTranslate("UI", "Every LED")
            value: (page.l.custom && page.l.custom[0]) || "#000000"
            onPicked: function (c) {
                var all = []
                for (var i = 0; i < 24; i++) all.push(page.hex(c))
                var x = JSON.parse(JSON.stringify(page.l)); x.custom = all
                page.set("lights", "", x)
            }
        }
        U2Page.Label { width: parent.width; text: qsTranslate("UI", "One colour for all 24 LEDs of both rings.") }
    }
}
