import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import App 1.0

// Base of the 8BitDo Ultimate 2 pages that edit one profile slot (u2_gui.py).
// A page lists the sections it edits in `sections`, changes its copy `s` with
// set(), and Save sends just those sections. While there are unsaved changes,
// state read from the pad (a save from another page, the battery poll) leaves
// the copy alone.
Item {
    id: page
    property var sections: []
    property bool needsProfile: true
    property var s: ({})
    property bool dirty: false
    default property alias content: col.data

    function clone(o) { return JSON.parse(JSON.stringify(o)) }
    function seed() { s = clone(u2.slotData || {}); dirty = false }
    function set(sec, key, v) {
        var c = clone(s)
        if (key === "") c[sec] = v
        else { if (!c[sec]) c[sec] = {}; c[sec][key] = v }
        s = c; dirty = true
    }
    function save() {
        var out = {}
        for (var i = 0; i < sections.length; i++) if (s[sections[i]] !== undefined) out[sections[i]] = s[sections[i]]
        dirty = false
        u2.saveSlot(out)
    }
    readonly property bool ready: u2.present && (!needsProfile || s.enabled === true)
    Component.onCompleted: seed()
    onVisibleChanged: if (visible && !dirty) seed()
    Connections { target: u2; function onStateChanged() { if (!u2.busy && !page.dirty) page.seed() } }

    component Label: Text {
        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
        wrapMode: Text.WordWrap
    }
    component Pills: Flow {
        id: pills
        property var options: []         // [[value, label]]
        property var value
        signal chosen(var v)
        spacing: 6
        Repeater {
            model: pills.options
            delegate: PillButton {
                required property var modelData
                label: modelData[1]; highlight: pills.value === modelData[0]
                onClicked: pills.chosen(modelData[0])
            }
        }
    }
    component SliderRow: Column {
        id: sr
        property string text: ""
        property real value: 0
        property real from: 0
        property real to: 100
        property real stepSize: 1
        property string suffix: ""
        property var format: null       // function (v) -> string
        signal moved(real v)
        spacing: 2
        Item {
            width: sr.width; height: lab.implicitHeight
            Text { id: lab; text: sr.text; color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
            Text { anchors.right: parent.right; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                   text: sr.format ? sr.format(sl.value) : Math.round(sl.value) + sr.suffix }
        }
        AccentSlider { id: sl; width: sr.width; from: sr.from; to: sr.to; stepSize: sr.stepSize; value: sr.value
                       onMoved: function (v) { sr.moved(v) } }
    }

    Text {
        visible: !u2.present
        anchors.centerIn: parent
        text: qsTranslate("UI", "8BitDo Ultimate 2 not found. Plug its 2.4 GHz receiver in (XInput mode) and turn the controller on.")
        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
    }

    QQC.ScrollView {
        id: scroll
        visible: u2.present
        anchors.fill: parent; anchors.margins: 20
        clip: true; contentWidth: availableWidth
        QQC.ScrollBar.horizontal.policy: QQC.ScrollBar.AlwaysOff

        ColumnLayout {
            width: Math.min(scroll.availableWidth, 900)
            spacing: 14

            // which profile this page edits
            RowLayout {
                visible: page.needsProfile && u2.hasProfiles
                Layout.fillWidth: true; spacing: 8
                Text { text: qsTranslate("UI", "Editing profile"); color: Theme.textDim
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
                Repeater {
                    model: u2.profiles
                    delegate: PillButton {
                        required property var modelData
                        visible: modelData.enabled
                        label: (modelData.name || qsTranslate("UI", "Profile %1").arg(modelData.slot + 1))
                               + (modelData.active ? "  ●" : "")
                        highlight: u2.editSlot === modelData.slot
                        enabled: !page.dirty
                        onClicked: u2.setEditSlot(modelData.slot)
                    }
                }
                Item { Layout.fillWidth: true }
            }

            Card {
                visible: page.needsProfile && u2.present && page.s.enabled !== true
                Layout.fillWidth: true
                title: qsTranslate("UI", "No custom profile yet")
                Label {
                    width: parent.width
                    text: qsTranslate("UI", "The controller is using its built-in profile, which can't be changed. Create a profile to set buttons, sticks, triggers, rumble, gyro and lights; the Profiles tab lets you switch back at any time.")
                }
                PillButton {
                    label: qsTranslate("UI", "Create profile 1 and use it"); highlight: true
                    enabled: !u2.busy
                    onClicked: { u2.createProfile(0, ""); u2.activateProfile(0) }
                }
            }

            ColumnLayout {
                id: col
                visible: page.ready
                Layout.fillWidth: true
                spacing: 14
            }

            Row {
                visible: page.ready && page.sections.length > 0
                spacing: 8
                PillButton {
                    label: qsTranslate("UI", "Save to the controller"); highlight: true
                    enabled: page.dirty && !u2.busy
                    statusDot: page.dirty ? Theme.warn : "transparent"
                    onClicked: page.save()
                }
                PillButton {
                    label: qsTranslate("UI", "Discard changes")
                    enabled: page.dirty
                    onClicked: page.seed()
                }
            }
        }
    }
}
