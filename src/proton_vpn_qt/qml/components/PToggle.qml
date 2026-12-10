import QtQuick
import QtQuick.Controls.Basic
import theme

Switch {
    id: control
    hoverEnabled: true
    padding: 0
    implicitWidth: 40
    implicitHeight: 32
    indicator: Rectangle {
        implicitWidth: 40
        implicitHeight: 20
        x: 0
        y: (control.height - height) / 2
        radius: 10
        color: control.checked ? (control.hovered ? Theme.interactionNormHover : Theme.interactionNorm)
                               : (control.hovered ? Theme.interactionWeakHover : Theme.interactionWeak)
        opacity: control.enabled ? 1 : 0.4
        // off: the track fill is too faint on its own, so it gets a control outline (>= 3:1)
        border.width: control.checked ? 0 : 1
        border.color: Theme.borderControl
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        FocusRing { visible: control.visualFocus }
        Rectangle {
            width: 14; height: 14; radius: 7
            y: 3
            x: control.checked !== control.mirrored ? parent.width - width - 3 : 3
            color: control.checked || !Theme.light ? Theme.textOnAccent : Theme.borderControl
            Behavior on x { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
        }
    }
    contentItem: Item {}
}
