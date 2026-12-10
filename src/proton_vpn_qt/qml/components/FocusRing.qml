import QtQuick
import theme

// Keyboard focus outline (Windows: FocusVisualPrimaryBrush, 2 px outside the control).
// Put it inside a control's background and bind `visible` to the control's visualFocus.
Rectangle {
    property real gap: 4         // 2 px border + 2 px clear space, so it reads next to purple fills
    anchors.fill: parent
    anchors.margins: -gap
    radius: (parent && parent.radius !== undefined ? parent.radius : Theme.radiusSmall) + gap
    color: "transparent"
    border.width: 2
    border.color: Theme.borderFocus
    z: 100
}
