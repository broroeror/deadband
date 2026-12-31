import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 sticks and triggers of one profile: deadzones, outer
// range, trigger travel, and the inversions and swaps.
U2Page {
    id: page
    sections: ["sticks", "triggers", "features"]

    function pct(top) { return function (v) { return Math.round(v * 100 / top) + "%" } }
    function v(sec, key) { return (page.s[sec] && page.s[sec][key]) || 0 }
    function f(key) { return !!(page.s.features && page.s.features[key]) }

    component Toggle: Row {
        id: tg
        property string key: ""
        property string text: ""
        spacing: 8
        ToggleSwitch { checked: page.f(tg.key); onToggled: function (on) { page.set("features", tg.key, on) } }
        Text { text: tg.text; anchors.verticalCenter: parent.verticalCenter; color: Theme.text
               font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
    }

    RowLayout {
        Layout.fillWidth: true; spacing: 14
        Repeater {
            model: [["left", qsTranslate("UI", "Left stick"), "ls"], ["right", qsTranslate("UI", "Right stick"), "rs"]]
            delegate: Card {
                id: sc
                required property var modelData
                Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop
                title: modelData[1]
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Inner deadzone"); to: 128
                                   format: page.pct(128); value: page.v("sticks", sc.modelData[0] + "_start")
                                   onMoved: function (x) { page.set("sticks", sc.modelData[0] + "_start", Math.round(x)) } }
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Outer range"); to: 128
                                   format: page.pct(128); value: page.v("sticks", sc.modelData[0] + "_end")
                                   onMoved: function (x) { page.set("sticks", sc.modelData[0] + "_end", Math.round(x)) } }
                Toggle { key: "invert_" + sc.modelData[2] + "_x"; text: qsTranslate("UI", "Invert horizontal") }
                Toggle { key: "invert_" + sc.modelData[2] + "_y"; text: qsTranslate("UI", "Invert vertical") }
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true; spacing: 14
        Repeater {
            model: [["left", qsTranslate("UI", "Left trigger (LT)")], ["right", qsTranslate("UI", "Right trigger (RT)")]]
            delegate: Card {
                id: tc
                required property var modelData
                Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop
                title: modelData[1]
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Start (deadzone)"); to: 255
                                   format: page.pct(255); value: page.v("triggers", tc.modelData[0] + "_start")
                                   onMoved: function (x) { page.set("triggers", tc.modelData[0] + "_start", Math.round(x)) } }
                U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "End (full press)"); to: 255
                                   format: page.pct(255); value: page.v("triggers", tc.modelData[0] + "_end")
                                   onMoved: function (x) { page.set("triggers", tc.modelData[0] + "_end", Math.round(x)) } }
            }
        }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Swaps")
        Toggle { key: "swap_sticks"; text: qsTranslate("UI", "Swap the sticks") }
        Toggle { key: "swap_triggers"; text: qsTranslate("UI", "Swap the triggers") }
        Toggle { key: "swap_ls_dpad"; text: qsTranslate("UI", "Swap the left stick and the d-pad") }
    }
}
