import QtQuick
import QtQuick.Layouts
import theme

// Sidebar connection row (Windows: ConnectionRowStyles.xaml / DualConnectionRowExpander).
Item {
    id: row
    property string code
    property string title
    property string subtitle: ""
    property int load: -1
    property bool p2p: false
    property bool tor: false
    property bool secureCore: false
    property bool maintenance: false
    property bool upgrade: false
    property bool active: false        // the current connection is here
    property bool expandable: false
    property bool expanded: false
    property int indent: 0
    property bool showFlag: true
    property string entryCode: ""      // Secure Core: entry country
    signal connectRequested()
    signal toggleRequested()
    signal moveRequested(int step)      // Up/Down: the list decides which row is next

    implicitHeight: 48
    height: implicitHeight

    activeFocusOnTab: visible
    Accessible.role: Accessible.Button
    Accessible.name: row.title + (row.subtitle ? ", " + row.subtitle : "")
                     + (row.active ? ", " + qsTr("connected") : "")
                     + (row.maintenance ? ", " + qsTr("under maintenance") : "")
    Accessible.description: row.expandable ? qsTr("Enter connects. Right arrow shows cities.") : qsTr("Enter connects.")
    Accessible.onPressAction: if (!row.maintenance) row.connectRequested()
    Keys.onReturnPressed: if (!row.maintenance) row.connectRequested()
    Keys.onEnterPressed: if (!row.maintenance) row.connectRequested()
    Keys.onSpacePressed: if (!row.maintenance) row.connectRequested()
    // "forward" opens the cities: Right in left-to-right, Left in right-to-left
    readonly property bool rtl: LayoutMirroring.enabled
    Keys.onRightPressed: if (row.expandable && row.expanded === rtl) row.toggleRequested()
    Keys.onLeftPressed: if (row.expandable && row.expanded !== rtl) row.toggleRequested()
    Keys.onDownPressed: row.moveRequested(1)
    Keys.onUpPressed: row.moveRequested(-1)
    // keep the focused row in view when it sits in a scrolling list
    onActiveFocusChanged: {
        if (!activeFocus) return
        for (var f = parent; f; f = f.parent) {
            if (f.contentItem !== undefined && f.contentY !== undefined && f.flickableDirection !== undefined) {
                var y = row.mapToItem(f.contentItem, 0, 0).y
                if (y < f.contentY) f.contentY = y
                else if (y + row.height > f.contentY + f.height) f.contentY = y + row.height - f.height
                return
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: row.indent
        radius: Theme.radius
        color: main.pressed ? Theme.interactionDefaultActive
             : (main.containsMouse || chevron.containsMouse) ? Theme.interactionDefaultHover : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        FocusRing { visible: row.activeFocus; gap: -1 }

        MouseArea {
            id: main
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: row.maintenance ? Qt.ArrowCursor : Qt.PointingHandCursor
            onClicked: if (!row.maintenance) row.connectRequested()
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 4
            spacing: 0

            Item {
                Layout.preferredWidth: row.showFlag ? 30 : 0
                Layout.preferredHeight: 16
                visible: row.showFlag
                // anchored (not x) so the gap after the flag follows the reading direction
                Flag { anchors.left: parent.left; code: row.code; width: 24; height: 16; opacity: row.maintenance ? 0.4 : 1 }
                Flag {   // Secure Core: small entry flag behind
                    visible: row.entryCode !== ""
                    code: row.entryCode
                    width: 14; height: 10; y: 9
                    anchors.left: parent.left; anchors.leftMargin: 16
                }
            }
            Column {
                Layout.fillWidth: true
                spacing: 0
                Row {
                    spacing: 6
                    width: parent.width
                    Text { textFormat: Text.PlainText
                        text: row.title
                        color: row.maintenance ? Theme.textHint : Theme.textNorm
                        font { family: Theme.fontFamily; pixelSize: Theme.listTitle }
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, parent.width - tags.width - 6)
                    }
                    Row {
                        id: tags
                        spacing: 2
                        anchors.verticalCenter: parent.verticalCenter
                        Icon { visible: row.p2p; name: "ArrowRightArrowLeft"; size: 14; color: Theme.textHint }
                        Icon { visible: row.tor; name: "BrandTor"; size: 14; color: Theme.textHint }
                        Icon { visible: row.maintenance; name: "Wrench"; size: 14; color: Theme.textHint }
                    }
                }
                Text { textFormat: Text.PlainText
                    visible: row.subtitle !== ""
                    text: row.subtitle
                    color: Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.listSubtitle }
                    elide: Text.ElideRight
                    width: parent.width
                }
            }
            Rectangle {   // active connection dot
                visible: row.active
                Layout.preferredWidth: 8; Layout.preferredHeight: 8; radius: 4
                Layout.rightMargin: 8
                color: Theme.vpnGreen
            }
            // right side: load bar normally, action text on hover
            Item {
                Layout.preferredWidth: 68
                Layout.fillHeight: true
                LoadBar {
                    visible: row.load >= 0 && !main.containsMouse && !row.activeFocus && !row.maintenance
                    load: row.load
                    anchors.right: parent.right
                    anchors.rightMargin: 4
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text { textFormat: Text.PlainText
                    visible: (main.containsMouse || row.activeFocus) && !row.maintenance
                    anchors.right: parent.right
                    anchors.rightMargin: 4
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.upgrade ? qsTr("Plus") : row.active ? qsTr("Connected") : qsTr("Connect")
                    color: row.upgrade ? Theme.warning : Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold }
                }
            }
            Item {   // expand chevron (secondary button)
                visible: row.expandable
                Layout.preferredWidth: 32
                Layout.fillHeight: true
                Rectangle {
                    anchors.centerIn: parent
                    width: 28; height: 28; radius: Theme.radiusSmall
                    color: chevron.containsMouse ? Theme.interactionDefaultHover : "transparent"
                }
                Icon {
                    anchors.centerIn: parent
                    name: "ChevronRight"
                    size: 16
                    color: chevron.containsMouse ? Theme.textNorm : Theme.textHint
                    rotation: row.expanded ? 90 : row.rtl ? 180 : 0
                    Behavior on rotation { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                }
                MouseArea {
                    id: chevron
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: row.toggleRequested()
                }
            }
        }
    }
}
