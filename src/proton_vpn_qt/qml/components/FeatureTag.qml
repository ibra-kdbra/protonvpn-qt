import QtQuick
import theme

// Small feature chip (P2P, Tor, Secure Core, Smart routing).
Rectangle {
    property string iconName
    property string label: ""
    implicitWidth: row.implicitWidth + (label ? 12 : 4)
    implicitHeight: 20
    radius: Theme.radiusSmall
    color: label ? Theme.interactionDefault : "transparent"
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 4
        Icon { name: iconName; size: 16; color: Theme.textWeak; anchors.verticalCenter: parent.verticalCenter }
        Text { textFormat: Text.PlainText
            visible: label !== ""
            text: label
            color: Theme.textWeak
            font.family: Theme.fontFamily
            font.pixelSize: Theme.caption
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
