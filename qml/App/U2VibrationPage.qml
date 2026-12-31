import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 rumble of one profile: grip motor strength, and the
// trigger rumble with how much of each trigger's travel it covers.
U2Page {
    id: page
    sections: ["rumble", "trigger_rumble", "features"]

    function v(sec, key) { return (page.s[sec] && page.s[sec][key]) || 0 }
    readonly property bool trig: !!(page.s.features && page.s.features.trigger_rumble)

    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Grip motors")
        U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Left grip"); to: 100; stepSize: 20; suffix: "%"
                           value: Math.round(page.v("rumble", "left") * 100)
                           onMoved: function (x) { page.set("rumble", "left", Math.round(x) / 100) } }
        U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Right grip"); to: 100; stepSize: 20; suffix: "%"
                           value: Math.round(page.v("rumble", "right") * 100)
                           onMoved: function (x) { page.set("rumble", "right", Math.round(x) / 100) } }
        U2Page.Label { width: parent.width; text: qsTranslate("UI", "0 % turns that motor off.") }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Trigger rumble")
        Row {
            spacing: 8
            ToggleSwitch { checked: page.trig; onToggled: function (on) { page.set("features", "trigger_rumble", on) } }
            Text { text: qsTranslate("UI", "Rumble in the triggers"); anchors.verticalCenter: parent.verticalCenter
                   color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
        }
        Repeater {
            model: [["left", "LT"], ["right", "RT"]]
            delegate: Column {
                id: rc
                required property var modelData
                visible: page.trig
                width: parent.width; spacing: 4
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "%1 from").arg(rc.modelData[1]); from: 1; to: 100
                                   suffix: "%"; value: page.v("trigger_rumble", rc.modelData[0] + "_start")
                                   onMoved: function (x) { page.set("trigger_rumble", rc.modelData[0] + "_start", Math.round(x)) } }
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "%1 to").arg(rc.modelData[1]); from: 1; to: 100
                                   suffix: "%"; value: page.v("trigger_rumble", rc.modelData[0] + "_end")
                                   onMoved: function (x) { page.set("trigger_rumble", rc.modelData[0] + "_end", Math.round(x)) } }
            }
        }
        U2Page.Label { width: parent.width
                       text: qsTranslate("UI", "Turns the game's rumble into rumble in the triggers, over this part of their travel.") }
    }
}
