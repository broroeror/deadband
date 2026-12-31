import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 profiles: three custom slots stored in the pad, plus its
// built-in profile. The active one is what the pad uses; the other tabs edit
// the one picked at their top.
U2Page {
    id: page
    needsProfile: false

    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Profiles stored in the controller")
        Repeater {
            model: u2.profiles
            delegate: Item {
                id: row
                required property var modelData
                width: parent.width; height: 44
                RowLayout {
                    anchors.fill: parent; spacing: 8
                    Text {
                        Layout.preferredWidth: 90
                        text: qsTranslate("UI", "Slot %1").arg(row.modelData.slot + 1)
                        color: Theme.textDim; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                    }
                    QQC.TextField {
                        id: nameField
                        Layout.preferredWidth: 200
                        enabled: !u2.busy
                        maximumLength: 16
                        text: row.modelData.name
                        placeholderText: row.modelData.enabled ? qsTranslate("UI", "Profile %1").arg(row.modelData.slot + 1)
                                                               : qsTranslate("UI", "(empty)")
                        color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fontS
                        background: Rectangle { radius: 6; color: Theme.track; border.color: Theme.cardBorder }
                    }
                    PillButton {
                        visible: row.modelData.enabled && nameField.text !== row.modelData.name
                        label: qsTranslate("UI", "Rename"); enabled: !u2.busy
                        onClicked: u2.renameProfile(row.modelData.slot, nameField.text)
                    }
                    PillButton {
                        visible: !row.modelData.enabled
                        label: qsTranslate("UI", "Create"); enabled: !u2.busy
                        onClicked: u2.createProfile(row.modelData.slot, nameField.text)
                    }
                    PillButton {
                        visible: row.modelData.enabled
                        label: row.modelData.active ? qsTranslate("UI", "In use") : qsTranslate("UI", "Use")
                        highlight: row.modelData.active
                        enabled: !u2.busy && !row.modelData.active
                        onClicked: u2.activateProfile(row.modelData.slot)
                    }
                    PillButton {
                        visible: row.modelData.enabled
                        label: qsTranslate("UI", "Edit"); enabled: u2.editSlot !== row.modelData.slot
                        onClicked: u2.setEditSlot(row.modelData.slot)
                    }
                    ConfirmButton {
                        visible: row.modelData.enabled
                        label: qsTranslate("UI", "Delete"); enabled: !u2.busy
                        onConfirmed: u2.deleteProfile(row.modelData.slot)
                    }
                    Item { Layout.fillWidth: true }
                }
            }
        }
        Row {
            spacing: 8
            PillButton {
                label: u2.curSlot === 3 ? qsTranslate("UI", "Built-in profile in use") : qsTranslate("UI", "Use the built-in profile")
                highlight: u2.curSlot === 3
                enabled: !u2.busy && u2.curSlot !== 3
                onClicked: u2.activateProfile(3)
            }
        }
        U2Page.Label {
            width: parent.width
            text: qsTranslate("UI", "The built-in profile is the controller's own setup and can't be edited. A new profile starts with every button as itself and the extra buttons (PR, PL, L4, R4) doing nothing.")
        }
    }
}
