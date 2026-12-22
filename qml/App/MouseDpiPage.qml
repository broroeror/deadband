import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import App 1.0

// Mouse sensor page: the DPI stages (each snapped to the sensor's step), which
// stage is Active (and Sniper, on the G502 X), and the report rate. The Model D
// Wireless can also change how many stages it has, shows each stage's colour, and
// adds lift-off, debounce and sleep. Everything stages into the
// SAME queue as the Buttons tab, so DPI + button edits apply together in one write.
// Configuring distinct stages here is what makes the DPI Up / DPI Down buttons
// (assignable on the Buttons tab) actually step through resolutions.
Item {
    id: page

    // shown value = staged (unsaved) if present, else the value read from the device
    function dpiVal(i) {
        var s = mouse.pendingSensor["dpi:" + i]
        if (s !== undefined) return s
        var c = mouse.dpiStages[i]
        return c !== undefined ? c : 0
    }
    function activeIdx() {
        var s = mouse.pendingSensor["dpi_default"]
        return s !== undefined ? s : mouse.dpiDefault
    }
    function sniperIdx() {
        var s = mouse.pendingSensor["dpi_shift"]
        return s !== undefined ? s : mouse.dpiShift
    }
    function stageCount() {
        var s = mouse.pendingSensor["dpi_count"]
        return s !== undefined ? s : mouse.dpiStages.length
    }
    function sensorVal(key, committed) {
        var s = mouse.pendingSensor[key]
        return s !== undefined ? s : committed
    }
    function rateVal() {
        var s = mouse.pendingSensor["report_rate"]
        return s !== undefined ? s : mouse.reportRate
    }

    // ---------------------------------------------- not connected / no access
    MouseConnectState {}

    // ---------------------------------------------- connected: sensor settings
    QQC.ScrollView {
        id: scroll
        FastWheel { flick: scroll.contentItem }
        visible: mouse.present && !mouse.needsProfileSetup
        anchors.top: parent.top; anchors.topMargin: 16
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: pbar.visible ? pbar.top : parent.bottom
        anchors.leftMargin: 20; anchors.rightMargin: 20; anchors.bottomMargin: 16
        clip: true
        contentWidth: availableWidth
        QQC.ScrollBar.horizontal.policy: QQC.ScrollBar.AlwaysOff

        Column {
            width: scroll.availableWidth
            spacing: 16
            // freeze the controls while a write is in flight (matches the Buttons
            // tab) so an edit staged mid-apply can't be cleared out from under it.
            enabled: !mouse.busy
            opacity: mouse.busy ? 0.55 : 1

            // ---- DPI stages ----
            Card {
                width: parent.width
                title: qsTranslate("UI", "DPI stages")
                headerValue: mouse.dpiMin + "–" + mouse.dpiMax + qsTranslate("UI", " DPI  ·  step ") + mouse.dpiStep

                Column {
                    width: parent.width
                    spacing: 8
                    // how many stages (Model D Wireless: 1-6)
                    RowLayout {
                        visible: mouse.canChangeStageCount
                        width: parent.width; spacing: 10
                        Text {
                            text: qsTranslate("UI", "Stages")
                            color: Theme.textDim
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                        }
                        PillButton {
                            label: "−"; enabled: page.stageCount() > 1
                            onClicked: mouse.stageDpiCount(page.stageCount() - 1)
                        }
                        Text {
                            text: page.stageCount()
                            color: mouse.pendingSensor["dpi_count"] !== undefined ? Theme.accent : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM; font.weight: Font.DemiBold
                        }
                        PillButton {
                            label: "+"; enabled: page.stageCount() < mouse.dpiStageMax
                            onClicked: mouse.stageDpiCount(page.stageCount() + 1)
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Repeater {
                        model: mouse.canChangeStageCount ? page.stageCount() : 5
                        delegate: Item {
                            id: row
                            required property int index
                            width: parent.width
                            height: 40
                            readonly property bool isActive: page.activeIdx() === index
                            readonly property bool isSniper: page.sniperIdx() === index
                            readonly property bool isStagedVal:
                                mouse.pendingSensor["dpi:" + index] !== undefined

                            RowLayout {
                                anchors.fill: parent
                                spacing: 12

                                // the stage's colour (the mouse's DPI light)
                                Rectangle {
                                    visible: mouse.dpiColors.length > row.index
                                    Layout.preferredWidth: 12; Layout.preferredHeight: 12
                                    radius: 6
                                    color: mouse.dpiColors[row.index] || "transparent"
                                    border.color: Theme.cardBorder; border.width: 1
                                }
                                Text {
                                    Layout.preferredWidth: 20
                                    text: (row.index + 1)
                                    color: Theme.textDim
                                    font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                                    font.weight: Font.DemiBold
                                }

                                AccentSlider {
                                    id: sl
                                    Layout.fillWidth: true
                                    from: mouse.dpiMin; to: mouse.dpiMax; integer: true
                                    value: page.dpiVal(row.index)
                                    onMoved: function (v) { mouse.stageDpi(row.index, v) }
                                    // AccentSlider breaks its value binding on drag; re-sync
                                    // it whenever the staged/committed value changes (e.g.
                                    // Discard, a refresh, or the snap after a drag).
                                    Connections {
                                        target: mouse
                                        function onPendingChanged() { sl.value = page.dpiVal(row.index) }
                                        function onSensorChanged()  { sl.value = page.dpiVal(row.index) }
                                    }
                                }

                                // fine −/+ by one sensor step
                                PillButton {
                                    label: "−"
                                    onClicked: mouse.stageDpi(row.index, page.dpiVal(row.index) - mouse.dpiStep)
                                }
                                Text {
                                    Layout.preferredWidth: 56
                                    horizontalAlignment: Text.AlignRight
                                    text: page.dpiVal(row.index)
                                    color: row.isStagedVal ? Theme.accent : Theme.text
                                    font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                                    font.weight: Font.DemiBold
                                }
                                PillButton {
                                    label: "+"
                                    onClicked: mouse.stageDpi(row.index, page.dpiVal(row.index) + mouse.dpiStep)
                                }

                                // which stage is Active (boot) vs Sniper (shift-DPI)
                                PillButton {
                                    label: qsTranslate("UI", "Active"); highlight: row.isActive
                                    onClicked: mouse.stageDpiDefault(row.index)
                                }
                                PillButton {
                                    visible: mouse.hasSniper
                                    label: qsTranslate("UI", "Sniper"); highlight: row.isSniper
                                    onClicked: mouse.stageDpiShift(row.index)
                                }
                            }
                        }
                    }
                }
            }

            // ---- Report rate ----
            Card {
                width: parent.width
                title: qsTranslate("UI", "Report rate")
                headerValue: page.rateVal() + " Hz"

                Flow {
                    width: parent.width; spacing: 8
                    Repeater {
                        model: mouse.reportRates
                        delegate: PillButton {
                            required property var modelData
                            label: modelData + " Hz"
                            highlight: page.rateVal() === modelData
                            onClicked: mouse.stageReportRate(modelData)
                        }
                    }
                }
            }

            // ---- lift-off, debounce, sleep (Model D Wireless) ----
            Card {
                visible: mouse.hasExtraPerformance
                width: parent.width
                title: qsTranslate("UI", "Performance")
                GridLayout {
                    width: parent.width
                    columns: 2; columnSpacing: 16; rowSpacing: 10
                    Text {
                        text: qsTranslate("UI", "Lift-off distance")
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                    }
                    Flow {
                        Layout.fillWidth: true; spacing: 8
                        PillButton { label: qsTranslate("UI", "Low")
                                     highlight: page.sensorVal("lift_off", mouse.liftOff) === 0
                                     onClicked: mouse.stageLiftOff(0) }
                        PillButton { label: qsTranslate("UI", "High")
                                     highlight: page.sensorVal("lift_off", mouse.liftOff) === 1
                                     onClicked: mouse.stageLiftOff(1) }
                    }
                    Text {
                        text: qsTranslate("UI", "Debounce")
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        PillButton { label: "−"; enabled: page.sensorVal("debounce", mouse.debounceMs) > 0
                                     onClicked: mouse.stageDebounce(page.sensorVal("debounce", mouse.debounceMs) - 1) }
                        Text {
                            text: page.sensorVal("debounce", mouse.debounceMs) + " ms"
                            color: mouse.pendingSensor["debounce"] !== undefined ? Theme.accent : Theme.text
                            font.family: Theme.fontFamily; font.pixelSize: Theme.fontM; font.weight: Font.DemiBold
                        }
                        PillButton { label: "+"; enabled: page.sensorVal("debounce", mouse.debounceMs) < 16
                                     onClicked: mouse.stageDebounce(page.sensorVal("debounce", mouse.debounceMs) + 1) }
                        Item { Layout.fillWidth: true }
                    }
                    Text {
                        text: qsTranslate("UI", "Sleep after")
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontM
                    }
                    Flow {
                        Layout.fillWidth: true; spacing: 8
                        Repeater {
                            model: mouse.sleepChoices
                            delegate: PillButton {
                                required property var modelData
                                label: modelData === 0 ? qsTranslate("UI", "Never")
                                                       : modelData + qsTranslate("UI", " min")
                                highlight: page.sensorVal("sleep", mouse.sleepMinutes) === modelData
                                onClicked: mouse.stageSleep(modelData)
                            }
                        }
                    }
                }
            }

            // ---- how it works ----
            Card {
                width: parent.width
                title: qsTranslate("UI", "How the DPI buttons work")
                Text {
                    width: parent.width; wrapMode: Text.WordWrap
                    color: Theme.textDim
                    font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                    text: mouse.hasSniper
                          ? qsTranslate("UI", "Active is the DPI the mouse boots into. A button set to DPI Up / DPI Down / DPI Cycle (on the Buttons tab) steps through the stages above — so give them distinct values to feel the change. A Sniper button drops to the Sniper stage only while it's held.")
                          : qsTranslate("UI", "Active is the DPI the mouse starts in. A button set to DPI Up / DPI Down / DPI Cycle (on the Buttons tab) steps through the stages above — so give them distinct values to feel the change.")
                }
            }
        }
    }

    // shared queue bar (buttons + sensor); one Apply writes everything
    MousePendingBar {
        id: pbar
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.leftMargin: 20; anchors.rightMargin: 20; anchors.bottomMargin: 20
    }
}
