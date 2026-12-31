import QtQuick
import QtQuick.Layouts
import App 1.0

// 8BitDo Ultimate 2 device info and whole-record backups.
U2Page {
    id: page
    needsProfile: false

    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Controller")
        Repeater {
            model: [[qsTranslate("UI", "Model"), "8BitDo Ultimate 2 Wireless"],
                    [qsTranslate("UI", "Firmware"), u2.firmware],
                    [qsTranslate("UI", "Receiver firmware"), u2.receiverFirmware || "—"],
                    [qsTranslate("UI", "Battery"), u2.battery >= 0 ? u2.battery + "%" : "—"]]
            delegate: Row {
                required property var modelData
                spacing: 10
                Text { width: 230; text: modelData[0]; color: Theme.textDim
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
                Text { text: modelData[1]; color: Theme.text
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
            }
        }
        PillButton { label: qsTranslate("UI", "Read again from the controller"); enabled: !u2.busy; onClicked: u2.refresh() }
    }
    Card {
        Layout.fillWidth: true
        title: qsTranslate("UI", "Backups")
        U2Page.Label {
            width: parent.width
            text: qsTranslate("UI", "A backup holds all three profiles and the controller's settings. One was saved the first time this controller was found. Folder: %1").arg(u2.backupFolder)
        }
        PillButton { label: qsTranslate("UI", "Back up now"); enabled: !u2.busy; onClicked: u2.backup() }
        Repeater {
            model: u2.backups.slice(0, 6)
            delegate: Row {
                required property string modelData
                spacing: 10
                Text { width: 330; anchors.verticalCenter: parent.verticalCenter
                       text: modelData.split("/").pop(); color: Theme.text
                       font.family: Theme.fontFamily; font.pixelSize: Theme.fontS }
                ConfirmButton { label: qsTranslate("UI", "Restore"); enabled: !u2.busy
                                onConfirmed: u2.restoreBackup(modelData) }
            }
        }
    }
}
