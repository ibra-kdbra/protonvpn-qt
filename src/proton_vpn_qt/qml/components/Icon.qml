import QtQuick
import QtQuick.Shapes
import theme

// Proton icon-set glyph drawn as a vector path (assets/icons/paths.json).
Item {
    id: root
    property string name
    property color color: Theme.textNorm
    property int size: 16
    readonly property var paths: iconPaths[name] || ({})
    readonly property int grid: size >= 20 && paths["20"] ? 20 : size >= 24 && paths["24"] ? 24 : 16
    implicitWidth: size
    implicitHeight: size

    Shape {
        width: root.grid
        height: root.grid
        scale: root.size / root.grid
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: root.color
            strokeColor: "transparent"
            fillRule: ShapePath.OddEvenFill   // XAML path markup defaults to EvenOdd
            PathSvg { path: root.paths[String(root.grid)] || "" }
        }
    }
}
