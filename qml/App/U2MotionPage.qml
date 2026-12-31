import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 gyro of one profile: the pad turns its motion into one of
// its sticks, while a button is held or toggled by it.
U2Page {
    id: page
    sections: ["gyro"]
    readonly property var g: page.s.gyro || ({})

    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Gyro")
        U2Page.Pills {
            width: parent.width; value: page.g.output
            options: [[0, qsTranslate("UI", "Off")], [1, qsTranslate("UI", "Right stick")], [2, qsTranslate("UI", "Left stick")]]
            onChosen: function (v) { page.set("gyro", "output", v) }
        }
        U2Page.Label { width: parent.width
                       text: qsTranslate("UI", "The controller moves the chosen stick as you turn it, so it works in any game.") }
    }
    Card {
        Layout.fillWidth: true
        visible: page.g.output === 1 || page.g.output === 2
        title: qsTranslate("UI", "Activation")
        U2Page.Pills {
            width: parent.width; value: page.g.activation
            options: [[1, qsTranslate("UI", "While holding the button")], [2, qsTranslate("UI", "On/off with the button")]]
            onChosen: function (v) { page.set("gyro", "activation", v) }
        }
        U2Page.Label { text: qsTranslate("UI", "Button") }
        U2Page.Pills {
            width: parent.width; value: page.g.key
            options: u2.gyroKeys.map(function (k) { return [k, k] })
            onChosen: function (v) { page.set("gyro", "key", v) }
        }
    }
    Card {
        Layout.fillWidth: true
        visible: page.g.output === 1 || page.g.output === 2
        title: qsTranslate("UI", "Response")
        U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Sensitivity"); from: 1; to: 10
                           value: page.g.sensitivity || 1
                           onMoved: function (x) { page.set("gyro", "sensitivity", Math.round(x)) } }
        U2Page.SliderRow { width: parent.width; text: qsTranslate("UI", "Deadzone compensation"); to: 100; suffix: "%"
                           value: page.g.deadzone || 0
                           onMoved: function (x) { page.set("gyro", "deadzone", Math.round(x)) } }
        U2Page.Label { width: parent.width
                       text: qsTranslate("UI", "Deadzone compensation skips the game's stick deadzone, so small movements of the controller still register.") }
    }
}
