import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme

// Searchable list of installed applications with check marks (split tunneling).
Popup {
    id: picker
    modal: true
    focus: true
    padding: 0
    width: Math.min(480, parent ? parent.width - 32 : 480)
    height: Math.min(560, parent ? parent.height - 64 : 560)
    anchors.centerIn: Overlay.overlay
    property var apps: []
    onOpened: { apps = vpn.installedApps(); filter.text = ""; filter.forceActiveFocus() }

    Overlay.modal: Rectangle { color: Theme.backdrop }
    background: Rectangle { radius: Theme.radius; color: Theme.bgNorm; border.color: Theme.borderNorm }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            Text { textFormat: Text.PlainText
                text: qsTr("Choose apps")
                color: Theme.textNorm
                font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
                Layout.fillWidth: true
            }
            AbstractButton {
                id: pickerClose
                width: 32; height: 32
                Accessible.name: qsTr("Close")
                onClicked: picker.close()
                contentItem: Item { Icon { anchors.centerIn: parent; name: "CrossCircleFilled"; size: 20; color: Theme.textHint } }
                background: Item { FocusRing { visible: pickerClose.visualFocus; radius: 16; gap: 0 } }
            }
        }
        PTextField {
            id: filter
            Layout.fillWidth: true
            placeholderText: qsTr("Search apps…")
            leadingIcon: "Magnifier"
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { width: 6 }
            model: picker.apps.filter(a => filter.text === "" || a.name.toLowerCase().indexOf(filter.text.toLowerCase()) >= 0)
            delegate: AbstractButton {
                id: row
                required property var modelData
                property bool chosen: modelData.chosen
                width: list.width
                height: 44
                hoverEnabled: true
                onClicked: { chosen = !chosen; vpn.setSplitApp(modelData.path, chosen) }
                background: Rectangle { radius: Theme.radiusSmall; color: row.hovered ? Theme.interactionDefaultHover : "transparent" }
                contentItem: RowLayout {
                    spacing: 12
                    Image {
                        Layout.leftMargin: 8
                        Layout.preferredWidth: 24; Layout.preferredHeight: 24
                        source: "image://themeicon/" + (row.modelData.icon || "application-x-executable")
                        sourceSize: Qt.size(48, 48)
                        asynchronous: true
                    }
                    Column {
                        Layout.fillWidth: true
                        Text { textFormat: Text.PlainText; text: row.modelData.name; color: Theme.textNorm; elide: Text.ElideRight; width: parent.width; font { family: Theme.fontFamily; pixelSize: Theme.body } }
                        Text { textFormat: Text.PlainText; text: row.modelData.path; color: Theme.textHint; elide: Text.ElideMiddle; width: parent.width; font { family: Theme.fontFamily; pixelSize: Theme.caption } }
                    }
                    Rectangle {
                        Layout.rightMargin: 8
                        width: 20; height: 20; radius: 4
                        color: row.chosen ? Theme.interactionNorm : "transparent"
                        border.color: row.chosen ? Theme.interactionNorm : Theme.borderNorm
                        border.width: 1.5
                        Icon { anchors.centerIn: parent; visible: row.chosen; name: "Checkmark"; size: 14; color: Theme.textOnAccent }
                    }
                }
            }
        }
        PButton { Layout.alignment: Qt.AlignRight; text: qsTr("Done"); onClicked: picker.close() }
    }
}
