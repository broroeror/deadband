import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 button mapping of one profile. Every button can send any
// other button, a stick direction, turbo or nothing; the four extra buttons
// (PR, PL, L4, R4) can also send up to four buttons at once.
U2Page {
    id: page
    sections: ["mapping"]
    property string sel: "PR"

    function outName(v) {
        var names = { "None": qsTranslate("UI", "Nothing"), "TurboSingle": qsTranslate("UI", "Turbo (single)"),
                      "TurboAuto": qsTranslate("UI", "Turbo (auto)"), "Screenshot": qsTranslate("UI", "Screenshot"),
                      "Up": qsTranslate("UI", "D-pad up"), "Down": qsTranslate("UI", "D-pad down"),
                      "Left": qsTranslate("UI", "D-pad left"), "Right": qsTranslate("UI", "D-pad right"),
                      "LS_Up": qsTranslate("UI", "Left stick up"), "LS_Down": qsTranslate("UI", "Left stick down"),
                      "LS_Left": qsTranslate("UI", "Left stick left"), "LS_Right": qsTranslate("UI", "Left stick right"),
                      "RS_Up": qsTranslate("UI", "Right stick up"), "RS_Down": qsTranslate("UI", "Right stick down"),
                      "RS_Left": qsTranslate("UI", "Right stick left"), "RS_Right": qsTranslate("UI", "Right stick right") }
        return names[v] || v
    }
    function current(b) { return (page.s.mapping && page.s.mapping[b]) || "None" }
    function parts(b) { var v = current(b); return v === "None" ? [] : v.split("+") }
    function toggleCombo(b, name) {
        var p = parts(b).filter(function (x) { return u2.combinable.indexOf(x) >= 0 })
        var i = p.indexOf(name)
        if (i >= 0) p.splice(i, 1)
        else if (p.length < 4) p.push(name)
        var order = u2.combinable
        p.sort(function (a, b2) { return order.indexOf(a) - order.indexOf(b2) })
        page.set("mapping", b, p.length ? p.join("+") : "None")
    }

    RowLayout {
        Layout.fillWidth: true; spacing: 14
        Card {
            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop
            title: qsTranslate("UI", "Buttons")
            Repeater {
                model: u2.buttons
                delegate: Item {
                    id: br
                    required property string modelData
                    width: parent.width; height: 34
                    PillButton {
                        anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
                        width: 90
                        label: br.modelData === "Star" ? "★" : br.modelData
                        highlight: page.sel === br.modelData
                        onClicked: page.sel = br.modelData
                    }
                    Text {
                        anchors.left: parent.left; anchors.leftMargin: 104; anchors.verticalCenter: parent.verticalCenter
                        text: "→  " + page.current(br.modelData).split("+").map(page.outName).join(" + ")
                        color: page.current(br.modelData) === br.modelData ? Theme.textDim : Theme.accent
                        font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                    }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop
            spacing: 14
            Card {
                Layout.fillWidth: true
                title: qsTranslate("UI", "%1 sends").arg(page.sel === "Star" ? "★" : page.sel)
                Flow {
                    width: parent.width; spacing: 6
                    Repeater {
                        model: u2.outputs
                        delegate: PillButton {
                            required property string modelData
                            label: page.outName(modelData)
                            highlight: page.current(page.sel) === modelData
                            onClicked: page.set("mapping", page.sel, modelData)
                        }
                    }
                }
            }
            Card {
                visible: u2.extraButtons.indexOf(page.sel) >= 0
                Layout.fillWidth: true
                title: qsTranslate("UI", "Several buttons at once")
                U2Page.Label {
                    width: parent.width
                    text: qsTranslate("UI", "Pick up to four; %1 presses them together.").arg(page.sel)
                }
                Flow {
                    width: parent.width; spacing: 6
                    Repeater {
                        model: u2.combinable
                        delegate: PillButton {
                            required property string modelData
                            label: page.outName(modelData)
                            highlight: page.parts(page.sel).indexOf(modelData) >= 0
                            onClicked: page.toggleCombo(page.sel, modelData)
                        }
                    }
                }
            }
            Card {
                Layout.fillWidth: true
                title: qsTranslate("UI", "About the extra buttons")
                U2Page.Label {
                    width: parent.width
                    text: qsTranslate("UI", "PR and PL are the back paddles, L4 and R4 the small buttons beside the bumpers. In XInput mode they have no input of their own: they only do something when mapped here.")
                }
            }
        }
    }
}
