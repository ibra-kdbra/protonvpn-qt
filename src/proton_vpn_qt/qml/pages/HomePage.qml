import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme
import components

// Home (Windows: UI/Main/MainPageView + Home/HomeComponentView).
Item {
    id: home
    function rate(bps) {   // bytes/s -> "4.2 MB/s" (same units as the backend's human_rate)
        var u = ["B/s", "KB/s", "MB/s", "GB/s"], i = 0
        while (bps >= 1024 && i < u.length - 1) { bps /= 1024; ++i }
        return (i === 0 ? Math.round(bps) : bps.toFixed(1)) + " " + u[i]
    }
    property bool settingsOpen: false
    readonly property bool wide: width >= 1000
    readonly property bool sidebarExpanded: width >= 885 || sidebarPinnedOpen
    property bool sidebarPinnedOpen: false
    property string sidebarPage: "countries"   // countries | profiles
    readonly property real sidebarWidth: sidebarExpanded ? 320 : 62
    readonly property real widgetsWidth: wide ? 110 : 72
    readonly property string st: vpn.connectionState
    readonly property bool linked: st === "connected" || st === "connecting" || st === "disconnecting"
    // Advanced (permanent) kill switch blocks traffic while disconnected, like Windows warns
    readonly property bool ksBlocking: vpn.killswitch === 2 && (st === "disconnected" || st === "error")
    readonly property bool otherVpn: vpn.otherVpn !== "" && (st === "disconnected" || st === "error")

    // Up/Down through the country list: recents, countries, and open cities/servers, in screen order.
    // Rows outside the viewport may not exist yet, so scroll one step and look again.
    function moveFocus(from, step, retried) {
        var rows = []
        function walk(it) {
            for (var i = 0; i < it.children.length; ++i) {
                var c = it.children[i]
                if (c.moveRequested !== undefined) { if (c.visible && c.height > 0) rows.push(c) }
                else walk(c)
            }
        }
        walk(list.contentItem)
        rows.sort(function (a, b) { return a.mapToItem(list.contentItem, 0, 0).y - b.mapToItem(list.contentItem, 0, 0).y })
        var i = rows.indexOf(from) + step
        if (i >= 0 && i < rows.length) { rows[i].forceActiveFocus(); return }
        if (step < 0) { search.forceActiveFocus(); return }
        if (!retried && !list.atYEnd) {
            list.contentY = Math.min(list.contentY + from.height, list.contentHeight - list.height + list.originY)
            Qt.callLater(home.moveFocus, from, step, true)
        }
    }
    function focusFirstRow() {
        list.positionViewAtBeginning()
        Qt.callLater(function () {
            var first = null
            function walk(it) {
                for (var i = 0; i < it.children.length && !first; ++i) {
                    var c = it.children[i]
                    if (c.moveRequested !== undefined) { if (c.visible && c.height > 0) first = c }
                    else walk(c)
                }
            }
            walk(list.contentItem)
            if (first) first.forceActiveFocus()
        })
    }

    // ── map, full-bleed behind everything ──
    WorldMap {
        id: map
        objectName: "worldMap"
        anchors.fill: parent
        pins: vpn.phase === "ready" ? vpn.pins : []
        activeCode: home.linked || st === "error" ? vpn.countryCode : ""
        state_: home.st
        homeCode: vpn.homeCountry
        entryCode: home.linked && vpn.secureCore ? vpn.entryCountry : ""
        health: vpn.linkHealth === "degraded" ? "degraded" : "good"
        flowing: {
            var h = vpn.trafficHistory
            return vpn.trafficAvailable && h.length > 0 && h[h.length - 1][0] + h[h.length - 1][1] > 2048
        }
        activeOutline: vpn.pins.length >= 0 && activeCode !== "" ? vpn.countryOutline(activeCode) : ""
        LayoutMirroring.enabled: false
        LayoutMirroring.childrenInherit: true
        readonly property bool rtl: home.LayoutMirroring.enabled
        leftInset: (rtl ? home.widgetsWidth : home.sidebarWidth) + 16
        rightInset: (rtl ? home.sidebarWidth : home.widgetsWidth) + 16
        topInset: card.y + card.height
        bottomInset: home.height - details.y
        onPinClicked: (code) => vpn.connectCountry(code)
        opacity: home.settingsOpen ? 0.4 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.ms(400) } }
    }

    // ── status gradient (332 px, colour follows the protection state, 1 s) ──
    Rectangle {
        id: glow
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 332
        property color tint: home.st === "connected" ? Theme.vpnGreen
                           : home.st === "connecting" || home.st === "disconnecting" ? Theme.textNorm
                           : home.st === "error" ? Theme.warning : Theme.danger
        Behavior on tint { ColorAnimation { duration: Theme.slow } }
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.alpha(glow.tint, 0.30) }
            GradientStop { position: 0.6; color: Qt.alpha(glow.tint, 0.06) }
            GradientStop { position: 1; color: "transparent" }
        }
    }
    // bottom fade so the details panel reads cleanly over the map
    Rectangle {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 264
        gradient: Gradient {
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 1; color: Theme.bgNorm }
        }
    }

    // ── sidebar: search, tabs, countries ──
    Rectangle {
        id: sidebar
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 8 }
        width: home.sidebarWidth
        Behavior on width { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        radius: Theme.radius
        color: Qt.alpha(Theme.bgNorm, 0.88)
        border.color: Theme.borderWeak
        clip: true
        z: 5

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 4
            spacing: 4
            visible: home.sidebarExpanded

            // page switch (Windows: Countries / Profiles pages, Ctrl+1 / Ctrl+2)
            Row {
                Layout.fillWidth: true
                spacing: 4
                Repeater {
                    model: [["countries", "Earth", qsTr("Countries")], ["profiles", "Bookmark", qsTr("Profiles")]]
                    AbstractButton {
                        id: pg
                        objectName: "page_" + modelData[0]
                        readonly property bool on: home.sidebarPage === modelData[0]
                        width: (parent.width - 4) / 2
                        height: 34
                        hoverEnabled: true
                        Accessible.name: modelData[2]
                        onClicked: home.sidebarPage = modelData[0]
                        // centred by anchoring, not by padding computed from the row's own width
                        // (that fed back into itself: a layout loop with longer labels)
                        contentItem: Item {
                            Row {
                                anchors.centerIn: parent
                                spacing: 8
                                Icon { name: modelData[1]; size: 16; color: pg.on ? Theme.textNorm : Theme.textWeak; anchors.verticalCenter: parent.verticalCenter }
                                Text { textFormat: Text.PlainText
                                    text: modelData[2]
                                    width: Math.min(implicitWidth, pg.width - 40)
                                    elide: Text.ElideRight
                                    color: pg.on ? Theme.textNorm : Theme.textWeak
                                    font { family: Theme.fontFamily; pixelSize: Theme.body; weight: pg.on ? Font.DemiBold : Font.Normal }
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                        }
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: pg.on ? Theme.interactionDefaultActive : pg.hovered ? Theme.interactionDefaultHover : Theme.interactionDefault
                            FocusRing { visible: pg.visualFocus }
                        }
                    }
                }
            }
            Shortcut { sequence: "Ctrl+1"; onActivated: home.sidebarPage = "countries" }
            Shortcut { sequence: "Ctrl+2"; onActivated: home.sidebarPage = "profiles" }

            ProfilesView {
                visible: home.sidebarPage === "profiles"
                Layout.fillWidth: true
                Layout.fillHeight: true
            }

            PTextField {
                id: search
                objectName: "searchField"
                visible: home.sidebarPage === "countries"
                Layout.fillWidth: true
                Accessible.name: qsTr("Search countries")
                Keys.onDownPressed: home.focusFirstRow()
                Keys.onEscapePressed: text = ""
                placeholderText: qsTr("Browse countries…")
                leadingIcon: "Magnifier"
                onTextChanged: countryList.text = text
                Shortcut { sequence: "Ctrl+F"; onActivated: search.forceActiveFocus() }
            }
            // tabs: All / Secure Core / P2P / Tor
            Row {
                visible: home.sidebarPage === "countries"
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 4
                Repeater {
                    model: [["all", qsTr("All")], ["securecore", qsTr("Secure Core")], ["p2p", "P2P"], ["tor", "Tor"]]
                    AbstractButton {
                        id: tab
                        objectName: "tab_" + modelData[0]
                        readonly property bool on: countryList.tab === modelData[0]
                        hoverEnabled: true
                        padding: 0
                        implicitWidth: lbl.implicitWidth + 20
                        implicitHeight: 32
                        Accessible.name: modelData[1]
                        onClicked: countryList.tab = modelData[0]
                        contentItem: Text { textFormat: Text.PlainText
                            id: lbl
                            text: modelData[1]
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            color: tab.on ? Theme.textNorm : Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.body; weight: tab.on ? Font.DemiBold : Font.Normal }
                        }
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: tab.hovered ? Theme.interactionDefaultHover : "transparent"
                            Rectangle {
                                anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
                                width: tab.on ? parent.width - 12 : 0; height: 2; radius: 1
                                color: Theme.primary
                                Behavior on width { NumberAnimation { duration: Theme.fast } }
                            }
                            FocusRing { visible: tab.visualFocus }
                        }
                    }
                }
            }
            ListView {
                id: list
                objectName: "countryListView"
                visible: home.sidebarPage === "countries"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: countryList
                spacing: 0
                boundsBehavior: Flickable.StopAtBounds
                property string expandedCode: ""
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }
                header: Column {
                    width: list.width
                    readonly property bool show: vpn.recents.length > 0 && countryList.tab === "all" && search.text === ""
                    Text { textFormat: Text.PlainText
                        visible: parent.show
                        text: qsTr("Recents (%n)", "", vpn.recents.length)
                        color: Theme.textWeak
                        leftPadding: 12; topPadding: 2; bottomPadding: 4
                        font { family: Theme.fontFamily; pixelSize: Theme.body }
                    }
                    Repeater {
                        model: parent.show ? vpn.recents.slice(0, 4) : []
                        CountryRow {
                            objectName: "recent_" + index
                            width: list.width
                            code: modelData.kind === "fastest" ? "" : modelData.cc
                            title: modelData.title
                            subtitle: modelData.subtitle
                            active: home.linked && modelData.cc !== "" && vpn.countryCode === modelData.cc
                            onConnectRequested: vpn.connectRecent(index)
                            onMoveRequested: (step) => home.moveFocus(this, step)
                            Flag { visible: modelData.kind === "fastest"; fastest: true; anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter } width: 24; height: 16 }
                        }
                    }
                    Rectangle { width: parent.width - 24; x: 12; height: 1; color: Theme.borderWeak; visible: parent.show }
                    Item { width: 1; height: 6; visible: parent.show }
                    RowLayout {
                        width: parent.width
                        Text { textFormat: Text.PlainText
                            text: qsTr("Countries (%n)", "", countryList.visibleCount)
                            color: Theme.textWeak
                            leftPadding: 12
                            font { family: Theme.fontFamily; pixelSize: Theme.body }
                            Layout.fillWidth: true
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Server load")
                            color: Theme.textHint
                            rightPadding: 8
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                        }
                    }
                    Item { width: 1; height: 4 }
                }
                delegate: Column {
                    id: entry
                    required property string code
                    required property string name
                    required property int load
                    required property bool upgradeRequired
                    required property bool underMaintenance
                    required property int cityCount
                    required property bool p2p
                    required property bool tor
                    required property bool secureCore
                    readonly property bool scTab: countryList.tab === "securecore"
                    readonly property bool isOpen: list.expandedCode === code
                    width: list.width

                    CountryRow {
                        objectName: "country_" + entry.code
                        width: parent.width
                        code: entry.code
                        title: entry.name
                        subtitle: entry.scTab ? qsTr("Secure Core") : entry.cityCount > 1 ? qsTr("%n cities", "", entry.cityCount) : ""
                        load: entry.load
                        p2p: false   // Proton now offers P2P in ~all countries; shown on city/server rows
                        tor: entry.tor && !entry.scTab
                        maintenance: entry.underMaintenance
                        upgrade: entry.upgradeRequired || (entry.scTab && vpn.isFree)
                        active: home.linked && vpn.countryCode === entry.code
                        expandable: true
                        expanded: entry.isOpen
                        onConnectRequested: entry.scTab ? vpn.connectSecureCore(entry.code) : vpn.connectCountry(entry.code)
                        onMoveRequested: (step) => home.moveFocus(this, step)
                        onToggleRequested: {
                            if (entry.isOpen) { list.expandedCode = "" }
                            else { vpn.showCities(entry.code); list.expandedCode = entry.code }
                        }
                    }
                    Column {
                        visible: entry.isOpen
                        width: parent.width
                        Repeater {
                            model: entry.isOpen ? cityList : null
                            CountryRow {
                                objectName: model.kind + "_" + model.name
                                readonly property string kind: model.kind
                                visible: !countryList ? false : kind === "securecore" ? countryList.tab === "securecore" : countryList.tab !== "securecore"
                                width: parent.width
                                height: visible ? (kind === "city" ? 44 : 38) : 0
                                indent: kind === "city" ? 16 : 30
                                showFlag: kind === "securecore"
                                code: kind === "securecore" ? list.expandedCode : ""
                                entryCode: kind === "securecore" ? model.entry : ""
                                title: kind === "securecore" ? qsTr("via %1").arg(vpn.countryName(model.entry)) + "  " + model.name : model.name
                                load: model.load
                                p2p: model.p2p
                                tor: model.tor
                                maintenance: model.underMaintenance
                                upgrade: model.upgradeRequired
                                active: home.linked && vpn.serverName === model.name
                                onConnectRequested: kind === "city" ? vpn.connectCity(list.expandedCode, model.city)
                                                                     : vpn.connectServer(model.name)
                                onMoveRequested: (step) => home.moveFocus(this, step)
                            }
                        }
                    }
                }
                Text { textFormat: Text.PlainText
                    anchors.centerIn: parent
                    visible: list.count === 0
                    text: vpn.busy ? qsTr("Loading servers…") : qsTr("No countries match.")
                    color: Theme.textHint
                    font { family: Theme.fontFamily; pixelSize: Theme.body }
                }
            }
        }
        // collapsed sidebar: search, profiles, then one-click recent connections
        component RailButton: AbstractButton {
            id: rb
            property string tip
            width: 44; height: 44
            hoverEnabled: true
            Accessible.name: tip
            ToolTip.visible: hovered; ToolTip.text: tip; ToolTip.delay: 400
            background: Rectangle {
                radius: Theme.radiusSmall; color: rb.down ? Theme.interactionDefaultActive : rb.hovered ? Theme.interactionDefaultHover : "transparent"
                FocusRing { visible: rb.visualFocus }
            }
        }
        Column {
            objectName: "sidebarRail"
            visible: !home.sidebarExpanded
            anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: 60 }
            spacing: 4
            RailButton {
                objectName: "railProfiles"
                tip: qsTr("Profiles")
                onClicked: { home.sidebarPage = "profiles"; home.sidebarPinnedOpen = true }
                contentItem: Item { Icon { anchors.centerIn: parent; name: "Bookmark"; size: 20; color: Theme.textNorm } }
            }
            Rectangle { width: 44; height: 1; color: Theme.borderWeak; visible: vpn.recents.length > 0 }
            Repeater {
                model: vpn.recents.slice(0, 5)
                RailButton {
                    objectName: "railRecent_" + index
                    tip: qsTr("Connect to %1").arg(modelData.title + (modelData.subtitle ? " · " + modelData.subtitle : ""))
                    onClicked: vpn.connectRecent(index)
                    contentItem: Item {
                        Flag {
                            anchors.centerIn: parent
                            width: 24; height: 16
                            code: modelData.kind === "fastest" ? "" : modelData.cc
                            fastest: modelData.kind === "fastest"
                        }
                        Rectangle {   // the current connection
                            visible: home.linked && modelData.cc !== "" && vpn.countryCode === modelData.cc
                            width: 8; height: 8; radius: 4; y: 6
                            anchors.right: parent.right; anchors.rightMargin: 4
                            color: Theme.vpnGreen
                            border.color: Theme.bgNorm; border.width: 1
                        }
                    }
                }
            }
        }
        AbstractButton {
            visible: !home.sidebarExpanded
            anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: 8 }
            width: 44; height: 44
            hoverEnabled: true
            Accessible.name: qsTr("Search countries")
            onClicked: home.sidebarPinnedOpen = true
            contentItem: Item { Icon { anchors.centerIn: parent; name: "Magnifier"; size: 20; color: Theme.textNorm } }
            background: Rectangle {
                radius: Theme.radiusSmall; color: parent.hovered ? Theme.interactionDefaultHover : Theme.interactionDefault
                FocusRing { visible: parent.parent.visualFocus }
            }
        }
    }

    // ── right widgets bar ──
    Rectangle {
        id: widgets
        anchors { right: parent.right; top: parent.top; bottom: parent.bottom; margins: 8 }
        width: home.widgetsWidth
        radius: Theme.radius
        color: Qt.alpha(Theme.bgNorm, 0.7)
        border.color: Theme.borderWeak
        z: 5
        // Windows' feature widgets: icon, name and current state; click opens that setting.
        // A narrow window keeps the icon with an on/off dot; the name and state move to the tooltip.
        component Widget: AbstractButton {
            id: w
            property string iconName
            property string label
            property string stateText: ""      // long form, for the tooltip
            property string shortState: ""    // one or two words under the name
            property bool on: false
            property bool showsState: true
            width: parent.width
            // long translations (Arabic, German...) wrap to two lines instead of being cut off
            height: home.wide ? Math.max(showsState ? 72 : 60, contentItem.implicitHeight + 12) : 48
            hoverEnabled: true
            Accessible.name: label + (stateText ? ", " + stateText : "")
            contentItem: Column {
                spacing: 2
                Item {
                    width: parent.width; height: 24
                    Icon { anchors.centerIn: parent; name: w.iconName; size: 20; color: w.on ? Theme.vpnGreen : Theme.textNorm }
                    Rectangle {   // state dot (narrow)
                        visible: !home.wide && w.showsState
                        width: 8; height: 8; radius: 4
                        anchors.horizontalCenter: parent.horizontalCenter
                        anchors.horizontalCenterOffset: home.LayoutMirroring.enabled ? -11 : 11
                        color: w.on ? Theme.vpnGreen : Theme.borderControl
                        border.color: Theme.bgNorm; border.width: 1
                    }
                }
                Text { textFormat: Text.PlainText
                    visible: home.wide
                    width: parent.width
                    text: w.label
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    color: Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.caption }
                }
                Text { textFormat: Text.PlainText
                    visible: home.wide && w.showsState
                    width: parent.width
                    text: w.shortState
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    color: w.on ? Theme.vpnGreen : Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.caption; weight: w.on ? Font.DemiBold : Font.Normal }
                }
            }
            background: Rectangle {
                radius: Theme.radiusSmall; color: w.down ? Theme.interactionDefaultActive : w.hovered ? Theme.interactionDefaultHover : "transparent"
                FocusRing { visible: w.visualFocus }
            }
            ToolTip.visible: hovered && (!home.wide || stateText !== "")
            ToolTip.text: home.wide ? stateText : label + (stateText ? ": " + stateText : "")
            ToolTip.delay: 400
        }
        Column {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 6; topMargin: 10 }
            spacing: 6
            Widget {
                objectName: "netshieldWidget"
                iconName: "ShieldHalfFilled"; label: qsTr("NetShield")
                on: vpn.netshield > 0
                shortState: vpn.netshield === 2 ? qsTr("Ads & trackers") : vpn.netshield === 1 ? qsTr("Malware") : qsTr("Off")
                stateText: vpn.netshield === 2 ? qsTr("Blocking malware, ads and trackers") : vpn.netshield === 1 ? qsTr("Blocking malware") : qsTr("Off")
                onClicked: { home.settingsOpen = true; settingsPane.focusSection("netshield") }
            }
            Widget {
                iconName: "Shield2Bolt"; label: qsTr("Kill switch")
                on: vpn.killswitch > 0
                shortState: vpn.killswitch === 2 ? qsTr("Advanced") : vpn.killswitch === 1 ? qsTr("Standard") : qsTr("Off")
                stateText: vpn.killswitch === 2 ? qsTr("Advanced") : vpn.killswitch === 1 ? qsTr("Standard") : qsTr("Off")
                onClicked: { home.settingsOpen = true; settingsPane.focusSection("killswitch") }
            }
            Widget {
                iconName: "Filter"; label: qsTr("Split tunneling")
                on: vpn.splitTunneling
                shortState: !vpn.splitTunneling ? qsTr("Off")
                          : vpn.splitApps.length > 0 ? qsTr("%n app(s)", "", vpn.splitApps.length) : qsTr("On")
                stateText: vpn.splitTunneling ? (vpn.splitMode === "include" ? qsTr("Only selected apps use the VPN") : qsTr("Selected apps skip the VPN")) : qsTr("Off")
                onClicked: { home.settingsOpen = true; settingsPane.focusSection("split") }
            }
            Widget {
                iconName: "ArrowsSwitch"; label: qsTr("Port forwarding")
                on: vpn.portForwarding
                shortState: vpn.forwardedPort > 0 ? String(vpn.forwardedPort) : vpn.portForwarding ? qsTr("On") : qsTr("Off")
                stateText: vpn.forwardedPort > 0 ? qsTr("Active port %1").arg(vpn.forwardedPort) : vpn.portForwarding ? qsTr("On") : qsTr("Off")
                onClicked: { home.settingsOpen = true; settingsPane.focusSection("portforwarding") }
            }
        }
        Column {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 6 }
            spacing: 6
            Rectangle { width: parent.width; height: 1; color: Theme.borderWeak }
            Widget { objectName: "settingsWidget"; iconName: "CogWheel"; label: qsTr("Settings"); showsState: false; onClicked: home.settingsOpen = !home.settingsOpen }
        }
    }

    // ── centre column: connection card + status/details ──
    Item {
        id: centre
        anchors { left: sidebar.right; right: widgets.left; top: parent.top; bottom: parent.bottom; leftMargin: 8; rightMargin: 8 }
        opacity: home.settingsOpen ? 0.4 : 1
        enabled: !home.settingsOpen
        Behavior on opacity { NumberAnimation { duration: Theme.ms(400) } }

        ColumnLayout {
            id: card
            anchors { top: parent.top; topMargin: 28; horizontalCenter: parent.horizontalCenter }
            width: Math.min(parent.width - 32, 800)
            spacing: 6

            // ── protection state: the first thing to read (Windows: ConnectionStatusComponent) ──
            readonly property color stateTint: home.ksBlocking || home.otherVpn ? Theme.warning
                : home.st === "connecting" || home.st === "disconnecting" ? Theme.textNorm
                : Theme.stateColor(home.st)
            RowLayout {
                objectName: "statusHero"
                Layout.alignment: Qt.AlignHCenter
                spacing: 10
                Item {
                    Layout.preferredWidth: 30; Layout.preferredHeight: 30
                    Icon {
                        visible: home.st !== "connecting" && home.st !== "disconnecting"
                        anchors.centerIn: parent
                        name: home.st === "connected" ? "LockFilled" : home.otherVpn ? "InfoCircle" : home.ksBlocking ? "Shield2Bolt" : "LockOpenFilled"
                        size: 28
                        color: card.stateTint
                    }
                    BusyIndicator {
                        visible: home.st === "connecting" || home.st === "disconnecting"
                        running: visible
                        anchors.fill: parent
                    }
                }
                Text { textFormat: Text.PlainText
                    objectName: "statusTitle"
                    text: home.otherVpn ? qsTr("%1 is connected").arg(vpn.otherVpn)
                        : home.ksBlocking ? qsTr("Internet blocked")
                        : home.st === "connected" ? qsTr("Protected") : home.st === "connecting" ? qsTr("Connecting…")
                        : home.st === "disconnecting" ? qsTr("Disconnecting…") : qsTr("Unprotected")
                    color: card.stateTint
                    font { family: Theme.fontFamily; pixelSize: Theme.title; weight: Font.DemiBold }
                }
            }
            Text { textFormat: Text.PlainText
                objectName: "statusLine"
                Layout.alignment: Qt.AlignHCenter
                Layout.maximumWidth: card.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: home.otherVpn ? qsTr("Your traffic uses it, not Proton. Disconnect it before connecting here.")
                    : home.ksBlocking ? qsTr("The advanced kill switch blocks the internet until you connect.")
                    : home.st === "connected" ? qsTr("Connected for %1").arg(vpn.sessionTime)
                    : home.st === "connecting" ? qsTr("Protecting your digital identity…")
                    : home.st === "error" ? (vpn.connectionError || qsTr("The connection failed. Your traffic is not going through the VPN."))
                    : qsTr("Your traffic is not going through the VPN.")
                color: Theme.textWeak
                font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium }
            }
            // connection activity: the latest event (stall, reconnect, server or protocol switch...) and
            // what failover has learnt on this network; opens the whole timeline
            AbstractButton {
                id: failoverNote
                objectName: "failoverNote"
                readonly property var parts: {
                    var p = []
                    if (vpn.blockedCount > 0) p.push(qsTr("%n unreachable server(s) skipped", "", vpn.blockedCount))
                    if (vpn.networkProtocol) p.push(qsTr("%1 on this network").arg(vpn.networkProtocol))
                    return p
                }
                readonly property var latest: vpn.timeline.length > 0 ? vpn.timeline[0] : null
                function kindColor(k) {
                    return k === "connected" || k === "ok" ? Theme.vpnGreen
                         : k === "lost" ? Theme.danger : k === "off" ? Theme.textHint : Theme.warning
                }
                visible: !home.otherVpn && (home.linked || home.st === "error")
                         && (latest !== null || (vpn.autoFailover && parts.length > 0))
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 4
                Layout.maximumWidth: card.width - 40
                implicitHeight: 28
                implicitWidth: noteRow.implicitWidth + 20
                hoverEnabled: true
                Accessible.name: qsTr("Connection activity") + ": " + noteText.text
                ToolTip.visible: hovered
                ToolTip.delay: 500
                ToolTip.text: qsTr("Connection activity and automatic failover")
                onClicked: timelinePopup.open()
                background: Rectangle {
                    radius: height / 2
                    color: failoverNote.hovered ? Theme.interactionWeakHover : Qt.alpha(Theme.bgNorm, 0.7)
                    border.color: Theme.borderNorm
                    FocusRing { visible: failoverNote.visualFocus }
                }
                contentItem: Item {
                    Row {
                        id: noteRow
                        anchors.centerIn: parent
                        spacing: 6
                        Rectangle {
                            visible: failoverNote.latest !== null
                            width: 8; height: 8; radius: 4
                            color: failoverNote.latest ? failoverNote.kindColor(failoverNote.latest.kind) : "transparent"
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Icon { visible: failoverNote.latest === null; name: "ArrowsSwitch"; size: 14; color: Theme.textWeak; anchors.verticalCenter: parent.verticalCenter }
                        Text { textFormat: Text.PlainText
                            id: noteText
                            text: failoverNote.latest ? failoverNote.latest.time + "  " + failoverNote.latest.text
                                                      : failoverNote.parts.join(" · ")
                            color: Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                            elide: Text.ElideRight
                            width: Math.min(implicitWidth, card.width - 100)
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }
            Popup {
                id: timelinePopup
                objectName: "timelinePopup"
                parent: Overlay.overlay
                x: Math.round((parent.width - width) / 2)
                y: card.y + failoverNote.y + failoverNote.height + 8
                width: Math.min(420, home.width - 32)
                padding: 16
                modal: false
                focus: true
                closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
                background: Rectangle {
                    radius: Theme.radius
                    color: Theme.bgNorm
                    border.color: Theme.borderNorm
                }
                contentItem: ColumnLayout {
                    spacing: 10
                    Text { textFormat: Text.PlainText
                        text: qsTr("Connection activity")
                        color: Theme.textNorm
                        font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium; weight: Font.DemiBold }
                    }
                    Text { textFormat: Text.PlainText
                        visible: vpn.timeline.length === 0
                        text: qsTr("Nothing has happened since the app started.")
                        color: Theme.textHint
                        font { family: Theme.fontFamily; pixelSize: Theme.body }
                    }
                    Repeater {
                        model: vpn.timeline
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10
                            Rectangle {
                                Layout.alignment: Qt.AlignTop
                                Layout.topMargin: 5
                                width: 8; height: 8; radius: 4
                                color: failoverNote.kindColor(modelData.kind)
                            }
                            Text { textFormat: Text.PlainText
                                Layout.alignment: Qt.AlignTop
                                text: modelData.time
                                color: Theme.textHint
                                font { family: Theme.fontFamily; pixelSize: Theme.body; features: { "tnum": 1 } }
                            }
                            Text { textFormat: Text.PlainText
                                Layout.fillWidth: true
                                text: modelData.text
                                wrapMode: Text.Wrap
                                color: Theme.textNorm
                                font { family: Theme.fontFamily; pixelSize: Theme.body }
                            }
                        }
                    }
                    Text { textFormat: Text.PlainText
                        visible: failoverNote.parts.length > 0
                        Layout.fillWidth: true
                        Layout.topMargin: 4
                        text: qsTr("On this network: %1").arg(failoverNote.parts.join(" · "))
                        wrapMode: Text.Wrap
                        color: Theme.textWeak
                        font { family: Theme.fontFamily; pixelSize: Theme.caption }
                    }
                    PButton {
                        objectName: "timelineSettings"
                        Layout.alignment: Qt.AlignRight
                        kind: "ghost"
                        text: qsTr("Failover settings")
                        onClicked: { timelinePopup.close(); home.settingsOpen = true }
                    }
                }
            }

            // ── where you are (or will be) connected ──
            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 14
                spacing: 10
                Flag {
                    Layout.preferredWidth: 36; Layout.preferredHeight: 24
                    code: home.linked || home.st === "error" ? vpn.countryCode : ""
                    fastest: !(home.linked || home.st === "error")
                    Flag {   // Secure Core: entry country flag, like Windows' ComplexCountryFlag
                        visible: home.linked && vpn.secureCore && vpn.entryCountry !== ""
                        code: vpn.entryCountry
                        width: 20; height: 13; x: 23; y: 15
                        border.color: Theme.bgNorm; border.width: 2
                    }
                }
                Text { textFormat: Text.PlainText
                    text: home.linked || home.st === "error" ? vpn.countryName(vpn.countryCode) : qsTr("Fastest country")
                    color: Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
                    elide: Text.ElideRight
                    Layout.maximumWidth: card.width - 80
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                spacing: 8
                Text { textFormat: Text.PlainText
                    text: home.linked ? (vpn.secureCore ? qsTr("Via %1").arg(vpn.countryName(vpn.entryCountry)) + " · " + vpn.serverName
                                         : (vpn.cityName ? vpn.cityName + " · " : "") + vpn.serverName)
                        : vpn.isFree ? qsTr("Auto-selected from %n free countries", "", vpn.countryCount) : qsTr("The fastest server for your location")
                    color: Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium; weight: Font.DemiBold }
                }
                FeatureTag { visible: home.linked && vpn.secureCore; iconName: "LockFilled"; label: qsTr("Secure Core") }
            }
            GridLayout {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 16
                columns: home.wide && home.st === "connected" && vpn.isFree ? 2 : 1
                columnSpacing: 8
                rowSpacing: 8
                PButton {
                    objectName: "connectButton"
                    Layout.minimumWidth: 250
                    large: true
                    kind: home.st === "disconnected" || home.st === "error" ? "primary" : "disruptive"
                    text: home.st === "connected" ? qsTr("Disconnect")
                        : home.st === "connecting" ? qsTr("Cancel")
                        : home.st === "disconnecting" ? qsTr("Disconnecting…")
                        : home.st === "error" ? qsTr("Connect to another server") : qsTr("Connect")
                    enabled: vpn.phase === "ready" && !vpn.busy && home.st !== "disconnecting"
                    // after a failure, never send the user back to the server that just failed
                    onClicked: home.st === "error" ? vpn.connectAnother()
                             : home.st === "disconnected" ? vpn.quickConnect()
                             : vpn.disconnect()
                }
                PButton {
                    objectName: "retrySameButton"
                    visible: home.st === "error" && vpn.serverName !== ""
                    Layout.alignment: Qt.AlignHCenter
                    kind: "ghost"
                    text: qsTr("Retry %1").arg(vpn.serverName)
                    onClicked: vpn.retrySame()
                }
                PButton {
                    visible: home.st === "connected" && vpn.isFree
                    Layout.minimumWidth: 180
                    large: true
                    kind: "secondary"
                    text: qsTr("Change server")
                    onClicked: vpn.quickConnect()
                }
            }
        }

        // status header + details panel
        ColumnLayout {
            id: details
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 16 }
            anchors.leftMargin: Math.max(0, (parent.width - 800) / 2)
            anchors.rightMargin: anchors.leftMargin
            spacing: 10

            // live speed chart (download green, upload in the accent; red means "unprotected" here)
            Rectangle {
                visible: home.st === "connected" && vpn.trafficAvailable
                Layout.fillWidth: true
                implicitHeight: 92
                radius: Theme.radius
                color: Qt.alpha(Theme.bgNorm, 0.82)
                border.color: Theme.borderWeak
                Row {
                    anchors { left: parent.left; top: parent.top; margins: 10 }
                    spacing: 16
                    Text { textFormat: Text.PlainText; text: "↓ " + vpn.downRate; color: Theme.success; font { family: Theme.fontFamily; pixelSize: Theme.caption; weight: Font.DemiBold } }
                    Text { textFormat: Text.PlainText; text: "↑ " + vpn.upRate; color: Theme.primary; font { family: Theme.fontFamily; pixelSize: Theme.caption; weight: Font.DemiBold } }
                }
                Text { textFormat: Text.PlainText;   // the chart's scale: what its top line means
                    objectName: "chartPeak"
                    anchors { right: parent.right; top: parent.top; margins: 10 }
                    visible: chart.peak > 1
                    text: qsTr("Peak %1").arg("\u2066" + home.rate(chart.peak) + "\u2069")   // keep "4.3 MB/s" in order in RTL
                    color: Theme.textHint
                    font { family: Theme.fontFamily; pixelSize: Theme.caption }
                }
                Canvas {
                    id: chart
                    anchors { left: parent.left; right: parent.right; bottom: parent.bottom; top: parent.top; margins: 10; topMargin: 30 }
                    renderStrategy: Canvas.Cooperative
                    property var samples: vpn.trafficHistory
                    property real peak: 0
                    onSamplesChanged: requestPaint()
                    Connections { target: Theme; function onLightChanged() { chart.requestPaint() } }
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.reset()
                        var d = samples || []
                        if (d.length < 2) return
                        var max = 1
                        for (var i = 0; i < d.length; ++i) max = Math.max(max, d[i][0], d[i][1])
                        function series(idx, stroke, fill) {
                            ctx.beginPath()
                            for (var i = 0; i < d.length; ++i) {
                                var x = width * i / 59, y = height - height * d[i][idx] / max
                                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
                            }
                            ctx.strokeStyle = stroke; ctx.lineWidth = 1.5; ctx.stroke()
                            ctx.lineTo(width * (d.length - 1) / 59, height); ctx.lineTo(0, height); ctx.closePath()
                            ctx.fillStyle = fill; ctx.fill()
                        }
                        series(0, Theme.success, Qt.alpha(Theme.success, 0.25))
                        series(1, Theme.primary, Qt.alpha(Theme.primary, 0.25))
                        chart.peak = max
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: grid.implicitHeight + 24
                radius: Theme.radius
                color: Qt.alpha(Theme.bgNorm, 0.82)
                border.color: Theme.borderWeak
                GridLayout {
                    id: grid
                    objectName: "detailsGrid"
                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 12 }
                    // as many columns as items when they fit; otherwise rows that don't strand one item
                    readonly property int items: home.st === "connected" && vpn.trafficAvailable ? 5 : 4
                    columns: centre.width >= 140 * items ? items : items === 4 && centre.width >= 400 ? 2 : 3
                    columnSpacing: 12
                    rowSpacing: 10
                    component Detail: Column {
                        property string label
                        property string value
                        property bool copyable: false
                        id: detail
                        TapHandler { enabled: parent.copyable && parent.value !== ""; onTapped: vpn.copyText(parent.value) }
                        activeFocusOnTab: copyable && value !== ""
                        Keys.onReturnPressed: vpn.copyText(value)
                        Keys.onSpacePressed: vpn.copyText(value)
                        Accessible.role: copyable ? Accessible.Button : Accessible.StaticText
                        Accessible.name: label + ", " + (value || "—") + (copyable ? ", " + qsTr("press to copy") : "")
                        FocusRing { visible: detail.activeFocus; radius: Theme.radiusSmall; gap: 4 }
                        HoverHandler { enabled: parent.copyable; cursorShape: Qt.PointingHandCursor }
                        property int barLoad: -1
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        spacing: 4
                        Text { textFormat: Text.PlainText; text: label; color: Theme.textHint; font { family: Theme.fontFamily; pixelSize: Theme.caption } }
                        Row {
                            spacing: 8
                            Text { textFormat: Text.PlainText
                                text: value || "—"
                                color: Theme.textNorm
                                font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold }
                            }
                            LoadBar { visible: barLoad >= 0; load: Math.max(0, barLoad); anchors.verticalCenter: parent.verticalCenter }
                        }
                    }
                    Detail { label: home.st === "connected" ? qsTr("VPN IP") : qsTr("Your IP address"); value: vpn.publicIp; copyable: true }
                    Detail { label: qsTr("Country"); value: home.st === "connected" ? vpn.countryName(vpn.countryCode) : vpn.countryName(vpn.publicCountry) }
                    Detail {
                        label: home.st === "connected" ? qsTr("Server load") : qsTr("Servers")
                        value: home.st === "connected" ? vpn.serverLoad + "%" : qsTr("%1 in %n countries", "", vpn.countryCount).arg(vpn.serverCount)
                        barLoad: home.st === "connected" ? vpn.serverLoad : -1
                    }
                    Detail {
                        visible: home.st === "connected" && vpn.trafficAvailable
                        label: qsTr("Total traffic")
                        value: vpn.totalTraffic
                    }
                    Detail {
                        label: home.st === "connected" && vpn.forwardedPort > 0 ? qsTr("Forwarded port") : qsTr("Protocol")
                        copyable: home.st === "connected" && vpn.forwardedPort > 0
                        value: home.st === "connected" && vpn.forwardedPort > 0 ? String(vpn.forwardedPort)
                             : home.st === "connected" ? vpn.protocolName : (vpn.protocols.find(p => p.value === vpn.protocol) || {label: vpn.protocol}).label
                    }
                }
            }
        }
    }

    // ── settings pane (slides over the centre, right of the sidebar) ──
    SettingsPane {
        id: settingsPane
        z: 6
        anchors { top: parent.top; bottom: parent.bottom; right: widgets.left; margins: 8 }
        width: Math.min(560, home.width - sidebar.width - widgets.width - 48)
        visible: home.settingsOpen || closing.running
        opacity: home.settingsOpen ? 1 : 0
        Behavior on opacity { NumberAnimation { id: closing; duration: Theme.normal } }
        onCloseRequested: home.settingsOpen = false
    }
    Shortcut { sequence: "Escape"; enabled: home.settingsOpen; onActivated: home.settingsOpen = false }
    Shortcut { sequence: "Ctrl+,"; onActivated: home.settingsOpen = !home.settingsOpen }
}
