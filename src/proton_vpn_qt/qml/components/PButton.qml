import QtQuick
import QtQuick.Controls.Basic
import theme

// kind: primary | secondary | disruptive | ghost ; large: Windows "Large" button metrics
Button {
    id: control
    property string kind: "primary"
    property bool large: false
    property string iconName: ""
    font.family: Theme.fontFamily
    font.pixelSize: large ? Theme.bodyMedium : Theme.body
    font.weight: Font.DemiBold
    leftPadding: kind === "ghost" ? 8 : large ? 24 : 16
    rightPadding: leftPadding
    topPadding: large ? 8 : 5
    bottomPadding: large ? 10 : 6
    hoverEnabled: true
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()

    readonly property color bg: {
        if (!enabled) return kind === "ghost" ? "transparent" : Theme.interactionWeak
        switch (kind) {
        case "primary": return down ? Theme.interactionNormActive : hovered ? Theme.interactionNormHover : Theme.interactionNorm
        case "secondary": return down ? Theme.interactionWeakActive : hovered ? Theme.interactionWeakHover : Theme.interactionWeak
        // light theme: white with a visible border (grey-on-grey vanished over the map)
        case "disruptive": return down ? Theme.disruptivePressed : hovered ? Theme.disruptiveHover
                                : Theme.light ? Theme.bgNorm : Theme.interactionWeak
        default: return down ? Theme.interactionDefaultActive : hovered ? Theme.interactionDefaultHover : "transparent"
        }
    }

    contentItem: Item {
      implicitWidth: inner.implicitWidth
      implicitHeight: inner.implicitHeight
      Row {
        id: inner
        anchors.centerIn: parent
        spacing: 8
        Icon {
            visible: control.iconName !== ""
            name: control.iconName
            size: 16
            color: label.color
            anchors.verticalCenter: parent.verticalCenter
        }
        Text { textFormat: Text.PlainText
            id: label
            text: control.text
            font: control.font
            color: !control.enabled ? Theme.textDisabled
                 : control.kind === "primary" ? Theme.textOnAccent : Theme.textNorm
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
        }
      }
    }
    background: Rectangle {
        implicitHeight: control.large ? 40 : 32
        radius: control.large ? Theme.radius : Theme.radiusSmall
        color: control.bg
        border.width: control.kind === "disruptive" && control.enabled ? 1 : 0
        border.color: Theme.light ? Theme.borderControl : Theme.borderNorm
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        FocusRing { visible: control.visualFocus }
    }
}
