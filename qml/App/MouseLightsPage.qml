import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import App 1.0

// Mouse lighting (Model D Wireless): effect, colour, speed and brightness for the
// profile being edited. The mouse accepts lighting but can't report it back, so
// this page shows what Deadband last sent (remembered per profile) and says so.
// Edits stage into the same queue as the Buttons and DPI tabs.
Item {
    id: page

    // effect names come from the mouse backend; listed here so they get translated
    readonly property var _effectNames: [
        QT_TRANSLATE_NOOP("UI", "Off"), QT_TRANSLATE_NOOP("UI", "Glorious mode"),
        QT_TRANSLATE_NOOP("UI", "Seamless breathing"), QT_TRANSLATE_NOOP("UI", "Breathing"),
        QT_TRANSLATE_NOOP("UI", "Single colour"), QT_TRANSLATE_NOOP("UI", "Breathing single colour"),
        QT_TRANSLATE_NOOP("UI", "Tail"), QT_TRANSLATE_NOOP("UI", "Rave"), QT_TRANSLATE_NOOP("UI", "Wave")
    ]
    readonly property var shown: mouse.lights || ({})
    readonly property int effect: page.shown.effect !== undefined ? page.shown.effect : -1
    readonly property var effectInfo: {
        var list = mouse.lightEffects
        for (var i = 0; i < list.length; i++) if (list[i].code === page.effect) return list[i]
        return null
    }
    function stageWith(changes) {
        var e = changes.effect !== undefined ? changes.effect : (page.effect >= 0 ? page.effect : 4)
        var s = changes.speed !== undefined ? changes.speed : (page.shown.speed !== undefined ? page.shown.speed : 50)
        var c = changes.color !== undefined ? changes.color : (page.shown.color || "#ff0000")
        var c2 = changes.color2 !== undefined ? changes.color2 : (page.shown.color2 || "#0000ff")
        var b = changes.brightness !== undefined ? changes.brightness
              : (page.shown.brightness >= 0 ? page.shown.brightness : 100)
        mouse.stageLights(e, s, c, c2, b)
    }

    MouseConnectState {}

    RowLayout {
        visible: mouse.present
        anchors.top: parent.top; anchors.topMargin: 16
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: pbar.visible ? pbar.top : parent.bottom
        anchors.leftMargin: 20; anchors.rightMargin: 20; anchors.bottomMargin: 16
        spacing: 16

        QQC.ScrollView {
            id: scroll
            FastWheel { flick: scroll.contentItem }
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            QQC.ScrollBar.horizontal.policy: QQC.ScrollBar.AlwaysOff

            Column {
                width: scroll.availableWidth
                spacing: 16
                enabled: !mouse.busy
                opacity: mouse.busy ? 0.55 : 1

                // what we know about the current lighting
                Rectangle {
                    width: parent.width
                    height: note.implicitHeight + 20
                    radius: 8
                    color: Theme.card; border.color: Theme.cardBorder; border.width: 1
                    Text {
                        id: note
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: 12; anchors.rightMargin: 12
                        wrapMode: Text.WordWrap
                        color: Theme.textDim
                        font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                        text: page.shown.known
                              ? qsTranslate("UI", "Last set by Deadband. The mouse can't report its lighting, so if another app changed it since, this may be out of date.")
                              : qsTranslate("UI", "Deadband hasn't set this profile's lighting yet, and the mouse can't report it. Pick an effect to set it.")
                    }
                }

                Card {
                    width: parent.width
                    title: qsTranslate("UI", "Effect")
                    Flow {
                        width: parent.width; spacing: 8
                        Repeater {
                            model: mouse.lightEffects
                            delegate: PillButton {
                                required property var modelData
                                label: qsTranslate("UI", modelData.name)
                                highlight: page.effect === modelData.code
                                onClicked: page.stageWith({ effect: modelData.code })
                            }
                        }
                    }
                }

                Card {
                    width: parent.width
                    visible: page.effectInfo !== null && page.effectInfo.colors > 0
                    title: qsTranslate("UI", "Colour")
                    Flow {
                        width: parent.width; spacing: 16
                        ColorField {
                            label: qsTranslate("UI", "Colour")
                            value: page.shown.color || "#ff0000"
                            onPicked: function (c) { page.stageWith({ color: c.toString() }) }
                        }
                        // Rave alternates between two colours
                        ColorField {
                            visible: page.effectInfo !== null && page.effectInfo.colors > 1
                            label: qsTranslate("UI", "Second colour")
                            value: page.shown.color2 || "#0000ff"
                            onPicked: function (c) { page.stageWith({ color2: c.toString() }) }
                        }
                    }
                }

                Card {
                    width: parent.width
                    visible: page.effectInfo !== null && page.effectInfo.speed
                    title: qsTranslate("UI", "Speed")
                    headerValue: (page.shown.speed !== undefined ? page.shown.speed : 50) + "%"
                    AccentSlider {
                        id: speedSl
                        width: parent.width
                        from: 0; to: 100; integer: true
                        value: page.shown.speed !== undefined ? page.shown.speed : 50
                        onMoved: function (v) { page.stageWith({ speed: Math.round(v) }) }
                        Connections {
                            target: mouse
                            function onLightsChanged() {
                                speedSl.value = page.shown.speed !== undefined ? page.shown.speed : 50
                            }
                        }
                    }
                }

                Card {
                    width: parent.width
                    visible: page.effect !== 0
                    title: qsTranslate("UI", "Brightness")
                    headerValue: page.shown.brightness >= 0 ? page.shown.brightness + "%" : "—"
                    AccentSlider {
                        id: brightSl
                        width: parent.width
                        from: 0; to: 100; integer: true
                        value: page.shown.brightness >= 0 ? page.shown.brightness : 100
                        onMoved: function (v) { page.stageWith({ brightness: Math.round(v) }) }
                        Connections {
                            target: mouse
                            function onLightsChanged() {
                                brightSl.value = page.shown.brightness >= 0 ? page.shown.brightness : 100
                            }
                        }
                    }
                }
            }
        }

        // the mouse, with its light strips in the chosen colour
        Item {
            Layout.preferredWidth: 220; Layout.fillHeight: true
            visible: mouse.kind === "glorious"
            ModelDView {
                anchors.centerIn: parent
                height: Math.min(parent.height - 16, 400)
                width: height * aspect
                lightsOn: page.effect !== 0
                stripColor: page.effectInfo !== null && page.effectInfo.colors > 0 && page.shown.color
                            ? page.shown.color : Theme.accent
            }
        }
    }

    MousePendingBar {
        id: pbar
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.leftMargin: 20; anchors.rightMargin: 20; anchors.bottomMargin: 20
    }
}
