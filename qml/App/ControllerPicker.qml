import QtQuick
import QtQuick.Controls as QQC
import App 1.0

// Top-bar selector for WHICH device the app drives: any connected controller
// (bridge.controllers) and — when present — the Logitech G502 X mouse. Emits
// pickController(id) / pickMouse() so the parent (Main) owns the active-device
// state and the controller switch; this component only presents the choices.
//
// The dropdown is a QQC.Popup so it renders in the window overlay and receives
// taps correctly (a plain child would overflow the 58px bar and never get the tap).
Item {
    id: root
    property var list: bridge.controllers
    property string current: bridge.selectedController
    // {usb port id: friendly name} — user-assigned, owned/persisted by Main.
    property var names: ({})

    // Mouse device (driven by MouseBridge via Main).
    // Connected mice: [{kind, name}] (MouseHub.mice), and which one is shown.
    property var mice: []
    property string mouseKind: ""
    property bool mouseActive: false
    readonly property bool mousePresent: mice.length > 0
    readonly property string mouseName: {
        for (var i = 0; i < mice.length; i++) if (mice[i].kind === mouseKind) return mice[i].name
        return mice.length ? mice[0].name : ""
    }

    // Original Tarantula Pro (driven by T3ProBridge via Main).
    property bool t3Present: false
    property bool t3Active: false
    property string t3Name: "Tarantula Pro"
    property int t3Count: 0              // dongles plugged in (one row each when there are several)
    property int t3Index: -1             // the one shown
    // 8BitDo Ultimate 2 (driven by Ultimate2Bridge via Main).
    property bool u2Present: false
    property bool u2Active: false
    property string u2Name: "Ultimate 2"
    property int u2Count: 0
    property int u2Index: -1

    signal pickController(string id)
    signal pickMouse(string kind)
    signal pickT3(int index)
    signal pickU2(int index)
    // "Tarantula Pro" alone, "Tarantula Pro #2" when there are several
    function padLabel(name, count, index) { return count > 1 && index >= 0 ? name + " #" + (index + 1) : name }
    readonly property int t3Rows: t3Count > 1 ? t3Count : (t3Present ? 1 : 0)
    readonly property int u2Rows: u2Count > 1 ? u2Count : (u2Present ? 1 : 0)

    readonly property bool multi: list.length > 1
    readonly property bool canPick: multi || mousePresent || t3Rows > 0 || u2Rows > 0   // dropdown worth opening?
    readonly property int mouseCount: mice.length

    // A user name wins over the model label. Names are keyed by USB PORT (identical
    // units are indistinguishable over USB — see Main's ctrlNames note).
    function displayFor(e) {
        if (!e) return ""
        var n = names[e.id]
        return (n && n.length) ? n : e.label
    }

    visible: list.length > 0 || mousePresent || t3Rows > 0 || u2Rows > 0
    implicitWidth: btn.width
    implicitHeight: btn.height
    onCanPickChanged: if (!canPick) menu.close()

    function entryFor(id) {
        for (var i = 0; i < list.length; i++)
            if (list[i].id === id) return list[i]
        return list.length > 0 ? list[0] : null
    }
    function labelFor(id) { return root.displayFor(root.entryFor(id)) }

    Rectangle {
        id: btn
        readonly property int pad: root.canPick ? 62 : 46
        width: Math.min(210, Math.max(120, txt.implicitWidth + pad))
        height: 32; radius: 8
        color: (hov.hovered || menu.opened) ? Theme.cardHover : Theme.card
        border.color: Theme.cardBorder; border.width: 1
        Behavior on color { ColorAnimation { duration: 120 } }
        Row {
            anchors.verticalCenter: parent.verticalCenter
            anchors.horizontalCenter: root.canPick ? undefined : parent.horizontalCenter
            anchors.left: root.canPick ? parent.left : undefined
            anchors.leftMargin: 12
            spacing: 8
            // mouse glyph when the mouse is the active device, else the controller's
            // wired/wireless indicator
            Text {
                visible: root.mouseActive
                anchors.verticalCenter: parent.verticalCenter
                text: "🖱"; font.pixelSize: 14; color: Theme.accent
            }
            ConnIcon {
                visible: root.t3Active || root.u2Active
                anchors.verticalCenter: parent.verticalCenter
                wired: false; live: true; tint: Theme.accent
            }
            ConnIcon {
                visible: !root.mouseActive && !root.t3Active && !root.u2Active
                anchors.verticalCenter: parent.verticalCenter
                property var cur: root.entryFor(root.current)
                wired: cur ? cur.wired : null
                live: cur ? cur.live : true
                tint: (cur && !cur.live) ? Theme.warn : Theme.accent
            }
            Text {
                id: txt
                anchors.verticalCenter: parent.verticalCenter
                text: root.mouseActive ? root.mouseName
                    : root.t3Active ? root.padLabel(root.t3Name, root.t3Count, root.t3Index)
                    : root.u2Active ? root.padLabel(root.u2Name, root.u2Count, root.u2Index) : root.labelFor(root.current)
                color: Theme.text
                width: Math.min(implicitWidth, btn.width - btn.pad)
                elide: Text.ElideRight
                font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
            }
        }
        Text {
            visible: root.canPick
            anchors.verticalCenter: parent.verticalCenter
            anchors.right: parent.right; anchors.rightMargin: 10
            text: menu.opened ? "▴" : "▾"; color: Theme.textDim; font.pixelSize: 12
        }
        HoverHandler { id: hov }
        TapHandler { enabled: root.canPick; onTapped: menu.opened ? menu.close() : menu.open() }
    }

    // Dropdown list — a Popup so it overlays the content below the bar and gets taps.
    QQC.Popup {
        id: menu
        y: btn.height + 4
        width: Math.max(btn.width, 220)
        padding: 4
        closePolicy: QQC.Popup.CloseOnPressOutsideParent | QQC.Popup.CloseOnEscape
        background: Rectangle {
            color: Theme.card; radius: 8
            border.color: Theme.cardBorder; border.width: 1
        }
        contentItem: Column {
            spacing: 0
            Repeater {
                model: root.list
                delegate: Rectangle {
                    required property var modelData
                    width: menu.availableWidth
                    height: 32; radius: 6
                    property bool sel: !root.mouseActive && !root.t3Active && !root.u2Active && modelData.id === root.current
                    color: sel ? Theme.accent
                                : (ihov.hovered ? Theme.cardHover : "transparent")
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left; anchors.leftMargin: 10
                        anchors.right: parent.right; anchors.rightMargin: 10
                        spacing: 8
                        ConnIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            wired: modelData.wired
                            live: modelData.live
                            tint: parent.parent.sel ? Theme.textOnAccent
                                                    : (modelData.live ? Theme.text : Theme.warn)
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.displayFor(modelData)
                            opacity: modelData.live ? 1 : 0.6
                            color: parent.parent.sel ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            visible: !modelData.live || modelData.supported === false
                            text: "— " + (modelData.supported === false
                                          ? qsTranslate("UI", "not supported yet")
                                          : modelData.status)
                            color: parent.parent.sel ? Theme.textOnAccent : Theme.warn
                            opacity: parent.parent.sel ? 0.9 : 1
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                        }
                    }
                    HoverHandler { id: ihov }
                    TapHandler {
                        onTapped: { root.pickController(modelData.id); menu.close() }
                    }
                }
            }
            // One row per connected mouse.
            Repeater {
              model: root.mice
              delegate: Rectangle {
                required property var modelData
                width: menu.availableWidth
                height: 32; radius: 6
                property bool sel: root.mouseActive && modelData.kind === root.mouseKind
                color: sel ? Theme.accent : (mhov.hovered ? Theme.cardHover : "transparent")
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.left: parent.left; anchors.leftMargin: 10
                    spacing: 8
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "🖱"; font.pixelSize: 14
                        color: parent.parent.sel ? Theme.textOnAccent : Theme.accent
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.name
                        color: parent.parent.sel ? Theme.textOnAccent : Theme.text
                        font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                    }
                }
                HoverHandler { id: mhov }
                TapHandler { onTapped: { root.pickMouse(modelData.kind); menu.close() } }
              }
            }
            // Tarantula Pro rows -- one per dongle when there are several, else only while its pad answers.
            Repeater {
                model: root.t3Rows
                delegate: Rectangle {
                    required property int index
                    width: menu.availableWidth
                    height: 32; radius: 6
                    property bool sel: root.t3Active && (root.t3Count <= 1 || root.t3Index === index)
                    color: sel ? Theme.accent : (hov.hovered ? Theme.cardHover : "transparent")
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left; anchors.leftMargin: 10
                        spacing: 8
                        ConnIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            wired: false; live: true
                            tint: parent.parent.sel ? Theme.textOnAccent : Theme.accent
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.padLabel(root.t3Name, root.t3Count, index)
                            color: parent.parent.sel ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                        }
                    }
                    HoverHandler { id: hov }
                    TapHandler { onTapped: { root.pickT3(index); menu.close() } }
                }
            }
            // 8BitDo Ultimate 2 rows -- one per receiver when there are several.
            Repeater {
                model: root.u2Rows
                delegate: Rectangle {
                    required property int index
                    width: menu.availableWidth
                    height: 32; radius: 6
                    property bool sel: root.u2Active && (root.u2Count <= 1 || root.u2Index === index)
                    color: sel ? Theme.accent : (hov.hovered ? Theme.cardHover : "transparent")
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left; anchors.leftMargin: 10
                        spacing: 8
                        ConnIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            wired: false; live: true
                            tint: parent.parent.sel ? Theme.textOnAccent : Theme.accent
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: root.padLabel(root.u2Name, root.u2Count, index)
                            color: parent.parent.sel ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                        }
                    }
                    HoverHandler { id: hov }
                    TapHandler { onTapped: { root.pickU2(index); menu.close() } }
                }
            }
        }
    }
}
