import QtQuick
import theme

// Country flag (assets/flags/<CC>.svg, 24x16 artwork) with the 1px light outline.
Rectangle {
    id: root
    property string code
    property bool fastest: false
    implicitWidth: 24
    implicitHeight: 16
    radius: height > 20 ? 4 : 3
    color: "transparent"
    border.color: Theme.borderWeak
    border.width: 1
    Image {
        anchors.fill: parent
        anchors.margins: 0
        z: -1
        source: root.fastest ? assetsUrl + "/flags/_fastest.svg"
              : root.code ? assetsUrl + "/flags/" + (root.code.toUpperCase() === "GB" ? "UK" : root.code.toUpperCase()) + ".svg" : ""
        sourceSize: Qt.size(root.width * 2, root.height * 2)
        fillMode: Image.PreserveAspectCrop
        smooth: true
        asynchronous: true
    }
}
