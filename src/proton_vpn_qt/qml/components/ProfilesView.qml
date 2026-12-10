import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme

// Sidebar "Profiles" page: saved connections, one click to connect.
ColumnLayout {
    id: view
    spacing: 4
    property string activeProfile: ""     // id of the profile the current connection came from

    RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: 12; Layout.rightMargin: 4; Layout.topMargin: 6
        Text { textFormat: Text.PlainText
            text: qsTr("Profiles (%n)", "", vpn.profiles.length)
            color: Theme.textWeak
            font { family: Theme.fontFamily; pixelSize: Theme.body }
            Layout.fillWidth: true
        }
        PButton { kind: "ghost"; iconName: "Bookmark"; text: qsTr("New"); onClicked: editor.openFor(null) }
    }

    ListView {
        id: plist
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        model: vpn.profiles
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { width: 6 }
        delegate: AbstractButton {
            id: row
            objectName: "profile_" + modelData.id
            required property var modelData
            width: plist.width
            height: 56
            hoverEnabled: true
            Accessible.name: modelData.name + ", " + (modelData.subtitle || "")
            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            onClicked: vpn.connectProfile(modelData.id)
            background: Rectangle {
                radius: Theme.radius; color: row.down ? Theme.interactionDefaultActive : row.hovered ? Theme.interactionDefaultHover : "transparent"
                FocusRing { visible: row.visualFocus; gap: -1 }
            }
            contentItem: RowLayout {
                spacing: 12
                Rectangle {
                    Layout.leftMargin: 10
                    width: 32; height: 32; radius: 8
                    color: Qt.alpha(row.modelData.color || Theme.primary, 0.22)
                    border.color: row.modelData.color || Theme.primary
                    Text { textFormat: Text.PlainText
                        anchors.centerIn: parent
                        text: (row.modelData.name || "?").charAt(0).toUpperCase()
                        color: row.modelData.color || Theme.primary
                        font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium; weight: Font.DemiBold }
                    }
                }
                Column {
                    Layout.fillWidth: true
                    Text { textFormat: Text.PlainText; text: row.modelData.name; color: Theme.textNorm; elide: Text.ElideRight; width: parent.width; font { family: Theme.fontFamily; pixelSize: Theme.listTitle } }
                    Text { textFormat: Text.PlainText
                        text: row.modelData.subtitle + (row.modelData.extra ? " · " + row.modelData.extra : "")
                        color: Theme.textWeak; elide: Text.ElideRight; width: parent.width
                        font { family: Theme.fontFamily; pixelSize: Theme.caption }
                    }
                }
                Text { textFormat: Text.PlainText
                    visible: row.hovered || row.visualFocus
                    text: qsTr("Connect")
                    color: Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold }
                }
                AbstractButton {
                    id: editBtn
                    Layout.rightMargin: 4
                    width: 32; height: 32
                    hoverEnabled: true
                    Accessible.name: qsTr("Edit %1").arg(row.modelData.name)
                    onClicked: editor.openFor(row.modelData)
                    contentItem: Item { Icon { anchors.centerIn: parent; name: "ThreeDotsVertical"; size: 16; color: editBtn.hovered ? Theme.textNorm : Theme.textHint } }
                    background: Rectangle {
                        radius: Theme.radiusSmall; color: editBtn.hovered ? Theme.interactionDefaultHover : "transparent"
                        FocusRing { visible: editBtn.visualFocus }
                    }
                    ToolTip.visible: hovered; ToolTip.text: qsTr("Edit"); ToolTip.delay: 400
                }
            }
        }
        // empty state
        Column {
            anchors.centerIn: parent
            width: parent.width - 48
            visible: plist.count === 0
            spacing: 10
            Icon { name: "Bookmark"; size: 24; color: Theme.textHint; anchors.horizontalCenter: parent.horizontalCenter }
            Text { textFormat: Text.PlainText
                width: parent.width
                text: qsTr("Save the connections you use most — a country, a city, Secure Core or P2P — with their own protocol and NetShield.")
                color: Theme.textHint
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                font { family: Theme.fontFamily; pixelSize: Theme.body }
            }
            PButton { anchors.horizontalCenter: parent.horizontalCenter; text: qsTr("Create profile"); onClicked: editor.openFor(null) }
        }
    }
    ProfileEditor { id: editor; parent: Overlay.overlay }
}
