import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes
import QtQuick.Window
import theme

// World map with country pins (Windows: Common.UI/Controls/Map, Mapsui + Skia).
// The land layer is one pre-built SVG (assets/map/world.svg, Web Mercator) that is
// re-rasterised only when a zoom settles, so panning and pin animation stay on the GPU.
Item {
    id: root
    clip: true

    property var pins: []                 // [{code, name, lat, lon, upgradeRequired}]
    property string activeCode: ""        // country of the current/target connection
    property string state_: "disconnected"
    property real leftInset: 0            // UI that covers the map (sidebar, card...)
    property real topInset: 0
    property real rightInset: 0
    property real bottomInset: 0
    property string homeCode: ""          // your real country (start of the connection line)
    property string activeOutline: ""     // SVG outline of activeCode, map pixel space
    property string entryCode: ""         // Secure Core entry country (middle hop), "" otherwise
    property string health: "good"
    property bool flowing: false          // traffic is moving (animates the route)        // good | degraded: colours the route while connected
    // the route drawn on the map: your country -> (Secure Core entry) -> exit
    readonly property var route: {
        var h = pinFor(homeCode), x = pinFor(activeCode), e = pinFor(entryCode)
        if (!h || !x || homeCode === activeCode || state_ === "disconnected") return []
        var pts = [h]
        if (e && entryCode !== activeCode && entryCode !== homeCode) pts.push(e)
        pts.push(x)
        return pts
    }
    readonly property color routeTint: state_ !== "connected" ? Theme.mapArcIdle
                                     : health === "degraded" ? Theme.warning : Theme.vpnGreen
    signal pinClicked(string code)
    readonly property real dpr: Screen.devicePixelRatio > 0 ? Screen.devicePixelRatio : 1

    readonly property real mapW: mapMeta.width
    readonly property real mapH: mapMeta.height
    readonly property real minZoom: Math.max(width / mapW, height / mapH) * 1.0
    property real zoom: minZoom
    property real cx: mapW / 2            // map point at the centre of the visible area
    property real cy: mapH * 0.42

    readonly property color stateTint: state_ === "connected" ? (health === "degraded" ? Theme.warning : Theme.vpnGreen)
                                     : state_ === "error" ? Theme.warning : Theme.interactionNormActive
    function pinFor(code) {
        if (!code) return null
        for (var i = 0; i < pins.length; ++i) if (pins[i].code === code) return pins[i]
        return null
    }
    // ── tiles ──
    readonly property string theme: Theme.light ? "light" : "dark"
    property var present: ({})
    property var baseTiles: []
    property var detailTiles: []
    function tilesFor(level, x0, y0, x1, y1) {
        var info = mapTiles.levels[level], t = mapTiles.tile
        var k = mapW / info.width, s = t * k, out = []
        var c0 = Math.max(0, Math.floor(x0 / s)), c1 = Math.min(info.cols - 1, Math.floor(x1 / s))
        var r0 = Math.max(0, Math.floor(y0 / s)), r1 = Math.min(info.rows - 1, Math.floor(y1 / s))
        for (var c = c0; c <= c1; ++c)
            for (var r = r0; r <= r1; ++r) {
                var key = theme + "/" + level + "/" + c + "_" + r
                if (present[key])
                    out.push({ x: c * s, y: r * s, s: s, src: assetsUrl + "/map/tiles/" + key + ".png" })
            }
        return out
    }
    function refreshTiles() {
        if (width <= 0 || zoom <= 0 || !mapTiles) return
        var maxLevel = Object.keys(mapTiles.levels).length - 1
        var level = Math.max(0, Math.min(maxLevel, Math.ceil(Math.log(mapW * zoom * dpr / 2048) / Math.LN2)))
        var vw = width / zoom, vh = height / zoom, m = 0.15
        detailTiles = level === 0 ? [] : tilesFor(level, cx - vw * (0.5 + m), cy - vh * (0.5 + m),
                                                   cx + vw * (0.5 + m), cy + vh * (0.5 + m))
    }
    function rebuildBase() {
        var p = {}
        for (var i = 0; i < mapTiles.present.length; ++i) p[mapTiles.present[i]] = true
        present = p
        baseTiles = tilesFor(0, 0, 0, mapW, mapH)
        refreshTiles()
    }
    onThemeChanged: rebuildBase()

    function mercY(lat) {
        lat = Math.max(Math.min(lat, 89.5), -89.5)
        return Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))
    }
    readonly property real yTop: mercY(mapMeta.latMax)
    readonly property real yBot: mercY(mapMeta.latMin)
    function px(lon) { return (lon + 180) / 360 * mapW }
    function py(lat) { return (yTop - mercY(lat)) / (yTop - yBot) * mapH }

    // visible-area centre in view coordinates, excluding the covered insets
    readonly property real viewCx: leftInset + (width - leftInset - rightInset) / 2
    readonly property real viewCy: topInset + (height - topInset - bottomInset) / 2

    function clampCenter() {
        var halfW = width / 2 / zoom, halfH = height / 2 / zoom
        cx = Math.max(halfW, Math.min(mapW - halfW, cx))
        cy = Math.max(halfH, Math.min(mapH - halfH, cy))
    }

    function flyTo(code) {
        if (width <= 0 || height <= 0) return
        for (var i = 0; i < pins.length; ++i) {
            if (pins[i].code === code) {
                var z = Math.max(minZoom * 2.6, Math.min(minZoom * 4, 1.6))
                // offset so the pin lands in the middle of the uncovered area
                fly.cx = px(pins[i].lon) - (viewCx - width / 2) / z
                fly.cy = py(pins[i].lat) - (viewCy - height / 2) / z
                fly.zoom = z
                fly.restart()
                return
            }
        }
    }
    // Fit the whole route (and the arcs' lift) into the uncovered part of the map.
    function fitRoute() {
        if (width <= 0 || height <= 0 || route.length < 2) return false
        var x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9
        for (var i = 0; i < route.length; ++i) {
            var x = px(route[i].lon), y = py(route[i].lat)
            x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y)
        }
        y0 -= Math.hypot(x1 - x0, y1 - y0) * 0.28 / 2          // room for the arc's curve
        var pad = 48
        var aw = Math.max(80, width - leftInset - rightInset - 2 * pad)
        var ah = Math.max(80, height - topInset - bottomInset - 2 * pad)
        var z = Math.min(aw / Math.max(1, x1 - x0), ah / Math.max(1, y1 - y0))
        z = Math.max(minZoom, Math.min(z, Math.max(minZoom * 4, 1.6)))
        fly.cx = (x0 + x1) / 2 - (viewCx - width / 2) / z
        fly.cy = (y0 + y1) / 2 - (viewCy - height / 2) / z
        fly.zoom = z
        fly.restart()
        return true
    }
    function overview() {
        if (width <= 0 || height <= 0) return
        fly.zoom = minZoom
        fly.cx = mapW / 2
        fly.cy = mapH * 0.45
        fly.restart()
    }

    ParallelAnimation {
        id: fly
        property real cx; property real cy; property real zoom
        NumberAnimation { target: root; property: "zoom"; to: fly.zoom; duration: Theme.ms(1200); easing.type: Easing.InOutCubic }
        NumberAnimation { target: root; property: "cx"; to: fly.cx; duration: Theme.ms(1200); easing.type: Easing.InOutCubic }
        NumberAnimation { target: root; property: "cy"; to: fly.cy; duration: Theme.ms(1200); easing.type: Easing.InOutCubic }
        onFinished: root.clampCenter()
    }

    // Once the user pans or zooms, layout and route updates stop moving the map under them;
    // a new connection target or the fit button hands it back.
    property bool userMoved: false
    function autoFocus() { if (!userMoved) refocus() }
    function refocus() {
        if (width <= 0 || height <= 0) return
        if (fitRoute()) return
        if (activeCode) flyTo(activeCode); else overview()
    }
    onActiveCodeChanged: { userMoved = false; Qt.callLater(refocus) }
    onRouteChanged: Qt.callLater(autoFocus)
    onTopInsetChanged: Qt.callLater(autoFocus)
    onBottomInsetChanged: Qt.callLater(autoFocus)
    onPinsChanged: Qt.callLater(autoFocus)
    onMinZoomChanged: {
        if (!isFinite(minZoom) || minZoom <= 0) return
        if (zoom < minZoom || !isFinite(zoom) || zoom <= 0) { zoom = minZoom; clampCenter() }
        Qt.callLater(autoFocus)
    }
    Component.onCompleted: { rebuildBase(); Qt.callLater(refocus) }

    // ocean: soft vertical gradient instead of a flat fill
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.darker(Theme.mapBackground, Theme.light ? 1.0 : 1.18) }
            GradientStop { position: 1; color: Theme.mapBackground }
        }
    }

    Item {
        id: canvas
        width: root.mapW * root.zoom
        height: root.mapH * root.zoom
        x: root.width / 2 - root.cx * root.zoom
        y: root.height / 2 - root.cy * root.zoom

        // Everything in `world` is in map units (mapW x mapH) and scaled by the zoom.
        Item {
            id: world
            width: root.mapW
            height: root.mapH
            scale: root.zoom
            transformOrigin: Item.TopLeft

            // Tiled land (tools/build_tiles.py): level 0 (whole world) always underneath,
            // plus the on-screen tiles of the level matching zoom x screen density on top.
            Repeater {
                model: root.baseTiles
                Image {
                    required property var modelData
                    x: modelData.x; y: modelData.y; width: modelData.s; height: modelData.s
                    source: modelData.src
                    smooth: true
                    asynchronous: true
                }
            }
            Repeater {
                model: root.detailTiles
                Image {
                    required property var modelData
                    x: modelData.x; y: modelData.y; width: modelData.s; height: modelData.s
                    source: modelData.src
                    smooth: true
                    asynchronous: true
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Theme.ms(150) } }
                }
            }
            // connected / target country lit up (vector, crisp at any zoom)
            Shape {
                anchors.fill: parent
                visible: root.activeOutline !== ""
                preferredRendererType: Shape.CurveRenderer
                opacity: root.state_ === "connected" ? 1 : 0.7
                Behavior on opacity { NumberAnimation { duration: Theme.ms(600) } }
                ShapePath {
                    fillColor: Qt.alpha(root.stateTint, Theme.light ? 0.22 : 0.16)
                    strokeColor: Qt.alpha(root.stateTint, 0.85)
                    strokeWidth: 1.2 / root.zoom
                    fillRule: ShapePath.OddEvenFill
                    joinStyle: ShapePath.RoundJoin
                    PathSvg { path: root.activeOutline }
                }
            }
        }

        // the route: one arc per hop (you -> Secure Core entry -> exit). Solid and tinted by health
        // while connected (green, amber when traffic stalls), dashed while connecting; dashes flow
        // along it while traffic moves.
        Repeater {
            id: hops
            objectName: "routeHops"
            model: root.route.length > 1 ? root.route.length - 1 : 0
            delegate: Shape {
                id: arc
                required property int index
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                readonly property var a: root.route[index]
                readonly property var b: root.route[index + 1]
                readonly property bool last: index === root.route.length - 2
                readonly property real ax: a ? root.px(a.lon) * root.zoom : 0
                readonly property real ay: a ? root.py(a.lat) * root.zoom : 0
                readonly property real bx: b ? root.px(b.lon) * root.zoom : 0
                readonly property real by: b ? root.py(b.lat) * root.zoom : 0
                readonly property real lift: Math.hypot(bx - ax, by - ay) * 0.28
                LinearGradient {
                    id: arcGradient
                    x1: arc.ax; y1: arc.ay; x2: arc.bx; y2: arc.by
                    GradientStop { position: 0; color: arc.index === 0 ? Theme.primary : root.routeTint }
                    GradientStop { position: 1; color: root.routeTint }
                }
                ShapePath {
                    id: arcPath
                    strokeWidth: 2.5
                    capStyle: ShapePath.RoundCap
                    fillColor: "transparent"
                    strokeStyle: root.state_ === "connecting" ? ShapePath.DashLine : ShapePath.SolidLine
                    dashPattern: [3, 3]
                    strokeColor: root.routeTint   // Qt < 6.10 has no strokeGradient: flat colour there
                    Component.onCompleted: if ("strokeGradient" in arcPath) arcPath.strokeGradient = arcGradient
                    startX: arc.ax; startY: arc.ay
                    PathQuad { x: arc.bx; y: arc.by; controlX: (arc.ax + arc.bx) / 2; controlY: Math.min(arc.ay, arc.by) - arc.lift }
                }
                // own Shape: the moving dashes are re-tessellated each frame, the solid arc
                // (curve renderer, gradient) is not
                Shape {
                    anchors.fill: parent
                    visible: flow.running
                ShapePath {   // traffic flowing toward you
                    id: flow
                    readonly property bool running: root.state_ === "connected" && root.flowing && !Theme.reducedMotion
                    strokeWidth: 2.5
                    capStyle: ShapePath.FlatCap
                    fillColor: "transparent"
                    strokeColor: Qt.alpha(Theme.textNorm, 0.55)
                    strokeStyle: ShapePath.DashLine
                    dashPattern: [1.5, 7]
                    startX: arc.ax; startY: arc.ay
                    PathQuad { x: arc.bx; y: arc.by; controlX: (arc.ax + arc.bx) / 2; controlY: Math.min(arc.ay, arc.by) - arc.lift }
                    NumberAnimation on dashOffset {
                        running: flow.running
                        loops: Animation.Infinite
                        from: 0; to: 8.5; duration: Theme.ms(900)
                    }
                }
                }
                opacity: 0
                NumberAnimation on opacity { from: 0; to: 1; duration: Theme.ms(600); running: true }
            }
        }
        // home marker
        Rectangle {
            readonly property var h: root.pinFor(root.homeCode)
            visible: root.route.length > 1
            x: h ? root.px(h.lon) * root.zoom - 5 : 0
            y: h ? root.py(h.lat) * root.zoom - 5 : 0
            width: 10; height: 10; radius: 5
            color: Theme.primary
            border.color: Theme.mapPinRing; border.width: 2
            z: 4
        }

        Repeater {
            model: root.pins
            delegate: Item {
                id: pin
                required property var modelData
                readonly property bool active: modelData.code === root.activeCode
                readonly property bool entry: root.route.length > 2 && modelData.code === root.entryCode
                readonly property bool hot: hover.hovered
                x: root.px(modelData.lon) * root.zoom
                y: root.py(modelData.lat) * root.zoom
                z: active ? 3 : hot ? 2 : 1
                readonly property color centre: active ? (root.state_ === "connected" ? root.routeTint
                                              : root.state_ === "connecting" ? Theme.interactionNormActive
                                              : Theme.danger) : Theme.pinNeutral

                Shape {   // halo: radial glow, breathes while protected
                    id: halo
                    property real r: pin.active ? 56 : pin.hot ? 16 : 0
                    visible: r > 0
                    width: r * 2; height: r * 2; x: -r; y: -r
                    Behavior on r { NumberAnimation { duration: Theme.ms(400); easing.type: Easing.OutCubic } }
                    preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        strokeColor: "transparent"
                        fillGradient: RadialGradient {
                            centerX: halo.r; centerY: halo.r; centerRadius: halo.r
                            focalX: halo.r; focalY: halo.r
                            GradientStop { position: 0; color: Qt.alpha(pin.centre, pin.active ? 0.55 : 0.25) }
                            GradientStop { position: 0.45; color: Qt.alpha(pin.centre, pin.active ? 0.18 : 0.08) }
                            GradientStop { position: 1; color: Qt.alpha(pin.centre, 0) }
                        }
                        PathAngleArc { centerX: halo.r; centerY: halo.r; radiusX: halo.r; radiusY: halo.r; startAngle: 0; sweepAngle: 360 }
                    }
                    SequentialAnimation on scale {
                        running: pin.active && root.state_ === "connected" && !Theme.reducedMotion
                        loops: Animation.Infinite
                        NumberAnimation { from: 0.92; to: 1.08; duration: Theme.ms(1800); easing.type: Easing.InOutSine }
                        NumberAnimation { from: 1.08; to: 0.92; duration: Theme.ms(1800); easing.type: Easing.InOutSine }
                    }
                }
                Rectangle {   // Secure Core entry: the middle hop, a ring in the route's colour
                    visible: pin.entry
                    width: 16; height: 16; radius: 8; x: -8; y: -8
                    color: Theme.bgNorm
                    border.color: root.routeTint; border.width: 3
                }
                Rectangle {   // ring
                    visible: !pin.entry
                    readonly property real r: pin.active ? 12 : pin.hot ? 8 : 3
                    width: r * 2; height: width; radius: r
                    x: -r; y: -r
                    color: pin.active ? Qt.alpha(pin.centre, 0.35) : pin.hot ? Theme.textNorm : Theme.pinNeutral
                    Behavior on width { NumberAnimation { duration: Theme.ms(200); easing.type: Easing.OutCubic } }
                }
                Rectangle {   // centre dot
                    readonly property real r: pin.active ? 5 : pin.hot ? 4 : 0
                    width: r * 2; height: width; radius: r
                    x: -r; y: -r
                    color: pin.centre
                    Behavior on width { NumberAnimation { duration: Theme.ms(200) } }
                }
                Rectangle {   // connecting pulse (3 x 1.3 s, like Windows)
                    id: pulse
                    objectName: "connectingPulse"
                    visible: pin.active && root.state_ === "connecting" && !Theme.reducedMotion
                    width: 24; height: 24; radius: 12; x: -12; y: -12
                    color: "transparent"
                    border.color: Theme.interactionNormActive
                    border.width: 2
                    SequentialAnimation on scale {
                        running: pulse.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 1; to: 3.5; duration: Theme.ms(1300); easing.type: Easing.OutCubic }
                        PauseAnimation { duration: Theme.ms(700) }
                    }
                    opacity: 1.2 - scale / 3.5
                }

                HoverHandler { id: hover; margin: 14; cursorShape: Qt.PointingHandCursor }
                TapHandler { margin: 14; onTapped: root.pinClicked(pin.modelData.code) }

                // callout
                Rectangle {
                    visible: opacity > 0
                    opacity: pin.hot ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Theme.ms(200) } }
                    x: -width / 2
                    y: pin.hot ? -height - 18 : -height - 10
                    Behavior on y { NumberAnimation { duration: Theme.ms(200) } }
                    width: row.implicitWidth + 24
                    height: 36
                    radius: Theme.radius
                    color: Qt.alpha(Theme.bgNorm, 0.92)
                    border.color: Theme.borderWeak
                    Row {
                        id: row
                        anchors.centerIn: parent
                        spacing: 8
                        Flag { code: pin.modelData.code; width: 24; height: 16; anchors.verticalCenter: parent.verticalCenter }
                        Text { textFormat: Text.PlainText
                            text: pin.modelData.name
                            color: Theme.textNorm
                            font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold }
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text { textFormat: Text.PlainText
                            text: pin.modelData.upgradeRequired ? qsTr("Plus") : qsTr("Connect")
                            color: pin.modelData.upgradeRequired ? Theme.warning : Theme.link
                            font { family: Theme.fontFamily; pixelSize: Theme.body }
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }
        }
    }

    // pan (mouse drag / one finger), zoom (wheel / pinch)
    DragHandler {
        id: drag
        target: null
        property real startCx; property real startCy
        onActiveChanged: if (active) { fly.stop(); root.userMoved = true; startCx = root.cx; startCy = root.cy }
        onTranslationChanged: {
            root.cx = startCx - translation.x / root.zoom
            root.cy = startCy - translation.y / root.zoom
            root.clampCenter()
        }
    }
    function zoomAt(factor, vx, vy) {
        fly.stop()
        userMoved = true
        var nz = Math.max(minZoom, Math.min(minZoom * 10, zoom * factor))
        var mx = cx + (vx - width / 2) / zoom, my = cy + (vy - height / 2) / zoom
        zoom = nz
        cx = mx - (vx - width / 2) / nz
        cy = my - (vy - height / 2) / nz
        clampCenter()
        settle.restart()
    }
    WheelHandler {
        onWheel: (e) => root.zoomAt(Math.pow(1.0015, e.angleDelta.y), e.x, e.y)
    }
    PinchHandler {
        target: null
        property real last: 1
        onActiveChanged: last = 1
        onActiveScaleChanged: {
            root.zoomAt(activeScale / last, centroid.position.x, centroid.position.y)
            last = activeScale
        }
    }
    Timer { id: settle; interval: 60; onTriggered: root.refreshTiles() }
    onCxChanged: settle.restart()
    onCyChanged: settle.restart()
    onWidthChanged: settle.restart()

    // zoom controls (wheel, pinch and drag also work)
    function zoomStep(factor) {
        fly.stop()
        userMoved = true
        var nz = Math.max(minZoom, Math.min(minZoom * 10, zoom * factor))
        stepAnim.to = nz
        stepAnim.restart()
    }
    NumberAnimation { id: stepAnim; target: root; property: "zoom"; duration: Theme.ms(300); easing.type: Easing.OutCubic
        onFinished: root.clampCenter() }
    Column {
        objectName: "mapZoomControls"
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: root.rightInset + 8; bottomMargin: root.bottomInset + 8 }
        spacing: 1
        component ZoomButton: AbstractButton {
            id: zb
            property string iconName
            property string tip
            width: 34; height: 34
            hoverEnabled: true
            Accessible.name: tip
            contentItem: Item { Icon { anchors.centerIn: parent; name: zb.iconName; size: 16; color: zb.enabled ? Theme.textNorm : Theme.textDisabled } }
            background: Rectangle {
                color: zb.down ? Theme.bgStrongHover : zb.hovered ? Theme.bgStrong : Qt.alpha(Theme.bgNorm, 0.88)
                border.color: Theme.borderWeak
                radius: Theme.radiusSmall
                FocusRing { visible: zb.visualFocus }
            }
            ToolTip.visible: hovered; ToolTip.text: tip; ToolTip.delay: 500
        }
        ZoomButton { objectName: "zoomIn"; iconName: "Plus"; tip: qsTr("Zoom in"); enabled: root.zoom < root.minZoom * 10; onClicked: root.zoomStep(1.6) }
        ZoomButton { objectName: "zoomOut"; iconName: "Minus"; tip: qsTr("Zoom out"); enabled: root.zoom > root.minZoom * 1.01; onClicked: root.zoomStep(1 / 1.6) }
        ZoomButton { objectName: "zoomFit"; iconName: "ArrowsToCenter"; tip: root.activeCode ? qsTr("Back to my connection") : qsTr("Whole world"); onClicked: { root.userMoved = false; root.refocus() } }
    }
    onZoomChanged: settle.restart()
}
