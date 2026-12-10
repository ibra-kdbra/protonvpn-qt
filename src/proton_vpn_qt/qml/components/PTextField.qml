import QtQuick
import QtQuick.Controls.Basic
import theme

TextField {
    id: control
    property bool invalid: false
    property string leadingIcon: ""      // e.g. "Magnifier"; sits at the start edge
    property real trailingSpace: 0       // room for a button at the end edge (password reveal)
    readonly property bool rtl: LayoutMirroring.enabled
    readonly property real startPad: leadingIcon ? 36 : 12
    readonly property real endPad: Math.max(12, trailingSpace)
    font.family: Theme.fontFamily
    font.pixelSize: Theme.body
    color: Theme.textNorm
    placeholderTextColor: Theme.textHint
    selectionColor: Theme.interactionNorm
    selectedTextColor: Theme.textOnAccent
    leftPadding: rtl ? endPad : startPad
    rightPadding: rtl ? startPad : endPad
    topPadding: 9
    bottomPadding: 9
    hoverEnabled: true
    Icon {
        visible: control.leadingIcon !== ""
        name: control.leadingIcon
        size: 16; color: Theme.textHint
        x: control.rtl ? control.width - 28 : 12
        anchors.verticalCenter: parent.verticalCenter
    }
    background: Rectangle {
        implicitHeight: 38
        radius: Theme.radius
        color: control.hovered || control.activeFocus ? Theme.bgWeakHover : Theme.bgWeak
        border.width: control.activeFocus || control.invalid ? 2 : 1
        border.color: control.invalid ? Theme.danger : control.activeFocus ? Theme.borderFocus : Theme.borderControl
    }
}
