import QtQuick
import theme

// Server load: 32x4 bar, green < 75 %, amber 75-90 %, red > 90 %.
Rectangle {
    property int load: 0
    implicitWidth: 32
    implicitHeight: 4
    radius: 2
    color: Theme.bgStrong
    Rectangle {
        width: parent.width * Math.max(0, Math.min(100, load)) / 100
        height: parent.height
        radius: 2
        color: Theme.loadColor(load)
    }
}
