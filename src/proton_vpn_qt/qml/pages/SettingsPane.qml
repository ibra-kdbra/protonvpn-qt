import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme
import components

// Settings pane (Windows: UI/Main/Settings/Pages/CommonSettingsPageView.xaml).
Rectangle {
    id: pane
    signal closeRequested()
    radius: Theme.radius
    color: Qt.alpha(Theme.bgNorm, 0.96)
    border.color: Theme.borderWeak

    function focusSection(key) {
        var target = { netshield: netshieldCard, killswitch: killCard, portforwarding: pfCard, split: splitCard }[key]
        if (target) flick.contentY = Math.max(0, target.mapToItem(flick.contentItem, 0, 0).y - 16)
    }

    // header
    RowLayout {
        id: header
        anchors { left: parent.left; right: parent.right; top: parent.top }
        anchors.leftMargin: 24; anchors.rightMargin: 8; anchors.topMargin: 20
        Text { textFormat: Text.PlainText
            text: qsTr("Settings")
            color: Theme.textNorm
            font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
            Layout.fillWidth: true
        }
        AbstractButton {
            id: closeBtn
            width: 32; height: 32
            hoverEnabled: true
            Accessible.name: qsTr("Close settings")
            onClicked: pane.closeRequested()
            contentItem: Item { Icon { anchors.centerIn: parent; name: "CrossCircleFilled"; size: 20; color: closeBtn.hovered ? Theme.textNorm : Theme.textHint } }
            background: Item { FocusRing { visible: closeBtn.visualFocus; radius: 16; gap: 0 } }
        }
    }

    component SectionTitle: Text { textFormat: Text.PlainText
        color: Theme.textNorm
        font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium; weight: Font.DemiBold }
        Layout.topMargin: 16
    }
    // Settings card: icon, title, description, control on the right
    component Card: Rectangle {
        id: c
        property string iconName
        property string title
        property string description: ""
        property bool paid: false
        property bool showFocus: false
        default property alias control: slot.data
        Layout.fillWidth: true
        implicitHeight: Math.max(54, col.implicitHeight + 24)
        radius: Theme.radius
        color: hov.hovered ? Theme.interactionDefaultHover : Theme.interactionDefault
        HoverHandler { id: hov }
        FocusRing { visible: c.showFocus }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16; anchors.rightMargin: 16
            spacing: 12
            Icon { name: c.iconName; size: 20; color: Theme.textNorm; Layout.alignment: Qt.AlignVCenter }
            Column {
                id: col
                Layout.fillWidth: true
                spacing: 2
                Row {
                    spacing: 8
                    Text { textFormat: Text.PlainText; text: c.title; color: Theme.textNorm; font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold } }
                    Rectangle {
                        visible: c.paid && vpn.isFree
                        width: plus.implicitWidth + 10; height: 18; radius: 4
                        color: Theme.interactionNorm
                        anchors.verticalCenter: parent.verticalCenter
                        Text { textFormat: Text.PlainText; id: plus; anchors.centerIn: parent; text: "Plus"; color: Theme.textOnAccent; font { family: Theme.fontFamily; pixelSize: Theme.caption; weight: Font.DemiBold } }
                    }
                }
                Text { textFormat: Text.PlainText
                    visible: c.description !== ""
                    text: c.description
                    width: parent.width
                    wrapMode: Text.WordWrap
                    color: Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.caption }
                }
            }
            Item { id: slot; Layout.preferredWidth: childrenRect.width; Layout.preferredHeight: childrenRect.height }
        }
    }
    // Segmented choice (NetShield / kill switch levels)
    component Segments: Row {
        id: seg
        property var options: []     // [[value, label], ...]
        property int value: 0
        property bool locked: false
        signal picked(int v)
        spacing: 2
        Repeater {
            model: seg.options
            AbstractButton {
                id: b
                objectName: seg.objectName ? seg.objectName + "_" + modelData[0] : ""
                readonly property bool on: seg.value === modelData[0]
                enabled: !seg.locked || modelData[0] === 0
                hoverEnabled: true
                implicitWidth: t.implicitWidth + 20
                implicitHeight: 32
                Accessible.name: modelData[1]
                Accessible.checkable: true
                Accessible.checked: b.on
                onClicked: seg.picked(modelData[0])
                contentItem: Text { textFormat: Text.PlainText
                    id: t
                    text: modelData[1]
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: b.on ? Theme.textOnAccent : b.enabled ? Theme.textWeak : Theme.textDisabled
                    font { family: Theme.fontFamily; pixelSize: Theme.caption; weight: b.on ? Font.DemiBold : Font.Normal }
                }
                background: Rectangle {
                    radius: Theme.radiusSmall
                    color: b.on ? Theme.interactionNorm : b.hovered ? Theme.interactionDefaultHover : Theme.bgWeak
                    Behavior on color { ColorAnimation { duration: Theme.fast } }
                    FocusRing { visible: b.visualFocus }
                }
            }
        }
    }

    // section bar: jump to a group; the group in view is underlined
    readonly property var sections: [[qsTr("Account"), null], [qsTr("Connection"), secConnection],
                                     [qsTr("Advanced"), secAdvanced], [qsTr("General"), secGeneral],
                                     [qsTr("Support"), secSupport]]
    // section titles are direct children of the settings column, so .y is their scroll offset (and reactive)
    function sectionY(item) { return item ? Math.max(0, item.y - 8) : 0 }
    readonly property int currentSection: {
        var y = flick.contentY + 24, cur = 0
        for (var i = 1; i < sections.length; ++i)
            if (sections[i][1] && sectionY(sections[i][1]) <= y) cur = i
        if (flick.contentHeight > flick.height && flick.contentY >= flick.contentHeight - flick.height - 1) cur = sections.length - 1
        return cur
    }
    Flow {
        id: sectionBar
        objectName: "settingsSections"
        anchors { left: parent.left; right: parent.right; top: header.bottom; leftMargin: 16; rightMargin: 16; topMargin: 8 }
        spacing: 4
        Repeater {
            model: pane.sections
            AbstractButton {
                id: sb
                objectName: "section_" + index
                readonly property bool on: pane.currentSection === index
                implicitWidth: sbt.implicitWidth + 20
                implicitHeight: 32
                hoverEnabled: true
                Accessible.name: modelData[0]
                onClicked: flick.contentY = Math.min(pane.sectionY(modelData[1]),
                                                     Math.max(0, flick.contentHeight - flick.height))
                contentItem: Text { textFormat: Text.PlainText
                    id: sbt
                    text: modelData[0]
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: sb.on ? Theme.textNorm : Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.body; weight: sb.on ? Font.DemiBold : Font.Normal }
                }
                background: Rectangle {
                    radius: Theme.radiusSmall
                    color: sb.hovered ? Theme.interactionDefaultHover : "transparent"
                    Rectangle {
                        anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
                        width: sb.on ? parent.width - 12 : 0; height: 2; radius: 1
                        color: Theme.primary
                        Behavior on width { NumberAnimation { duration: Theme.fast } }
                    }
                    FocusRing { visible: sb.visualFocus }
                }
            }
        }
    }
    Rectangle { anchors { left: parent.left; right: parent.right; top: sectionBar.bottom; topMargin: 6 } height: 1; color: Theme.borderWeak }

    Flickable {
        id: flick
        objectName: "settingsFlick"
        anchors { left: parent.left; right: parent.right; top: sectionBar.bottom; bottom: parent.bottom }
        anchors.margins: 16; anchors.topMargin: 12
        contentHeight: body.implicitHeight + 24
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Behavior on contentY { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        ScrollBar.vertical: ScrollBar { width: 6 }

        ColumnLayout {
            id: body
            width: flick.width
            spacing: 8

            // account
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 64
                radius: Theme.radius
                color: Theme.interactionDefault
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16; anchors.rightMargin: 12
                    spacing: 12
                    Rectangle {
                        width: 36; height: 36; radius: 18
                        color: Theme.interactionNorm
                        Text { textFormat: Text.PlainText
                            anchors.centerIn: parent
                            text: (vpn.accountName || "?").charAt(0).toUpperCase()
                            color: Theme.textOnAccent
                            font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium; weight: Font.DemiBold }
                        }
                    }
                    Column {
                        Layout.fillWidth: true
                        Text { textFormat: Text.PlainText; text: vpn.accountName; color: Theme.textNorm; font { family: Theme.fontFamily; pixelSize: Theme.body; weight: Font.DemiBold } }
                        Text { textFormat: Text.PlainText; text: vpn.planTitle; color: Theme.textWeak; font { family: Theme.fontFamily; pixelSize: Theme.caption } }
                    }
                    PButton { kind: "secondary"; text: qsTr("Sign out"); onClicked: { pane.closeRequested(); vpn.logout() } }
                }
            }

            SectionTitle { id: secConnection; text: qsTr("Connection") }
            Card {
                iconName: "Servers"
                title: qsTr("Protocol")
                description: qsTr("Smart picks the best protocol for your network. Stealth gets through firewalls that block VPNs.")
                ComboBox {
                    id: proto
                    width: 170
                    model: vpn.protocols
                    textRole: "label"
                    valueRole: "value"
                    currentIndex: Math.max(0, vpn.protocols.findIndex(p => p.value === vpn.protocol))
                    onActivated: vpn.setSetting("protocol", currentValue)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.body
                    palette.button: Theme.bgWeak
                    palette.buttonText: Theme.textNorm
                    palette.window: Theme.bgWeak
                    palette.text: Theme.textNorm
                    palette.highlight: Theme.interactionNorm
                    palette.base: Theme.bgWeak
                }
            }
            Card {
                iconName: "ArrowsSwitch"
                title: qsTr("Automatic failover")
                description: !vpn.autoFailover ? qsTr("Off: a server that stops answering is retried as is.")
                    : qsTr("If a server stops answering or passing traffic, connect to another one. If a protocol is cut off twice within 3 hours on this network, step down to Stealth, then OpenVPN, and remember the one that holds.")
                      + (vpn.blockedCount > 0 || vpn.networkProtocol !== ""
                         ? "\n" + qsTr("Now: %n server(s) skipped for a few hours", "", vpn.blockedCount)
                           + (vpn.networkProtocol !== "" ? qsTr(" · %1 holds best on “%2”").arg(vpn.networkProtocol).arg(vpn.networkName) : "")
                         : "")
                Row {
                    spacing: 8
                    PButton {
                        visible: vpn.autoFailover && (vpn.blockedCount > 0 || vpn.networkProtocol !== "")
                        kind: "ghost"; text: qsTr("Reset")
                        anchors.verticalCenter: parent.verticalCenter
                        onClicked: vpn.resetFailover()
                    }
                    PToggle {
                        objectName: "failoverToggle"
                        checked: vpn.autoFailover
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: vpn.setAutoFailover(checked)
                    }
                }
            }
            Card {
                id: netshieldCard
                iconName: "ShieldHalfFilled"
                title: qsTr("NetShield")
                paid: true
                description: qsTr("Blocks malware, and optionally ads and trackers, at the DNS level.")
                Segments {
                    options: [[0, qsTr("Off")], [1, qsTr("Malware")], [2, qsTr("Ads & trackers")]]
                    value: vpn.netshield
                    locked: vpn.isFree
                    onPicked: (v) => vpn.setSetting("netshield", v)
                }
            }
            Card {
                id: killCard
                iconName: "Shield2Bolt"
                title: qsTr("Kill switch")
                description: qsTr("Standard blocks traffic if the VPN drops. Advanced only allows traffic through the VPN, even when disconnected.")
                Segments {
                    options: [[0, qsTr("Off")], [1, qsTr("Standard")], [2, qsTr("Advanced")]]
                    value: vpn.killswitch
                    onPicked: (v) => vpn.setSetting("killswitch", v)
                }
            }
            Card {
                id: pfCard
                iconName: "ArrowsSwitch"
                title: qsTr("Port forwarding")
                paid: true
                description: vpn.forwardedPort > 0 ? qsTr("Active port: %1").arg(vpn.forwardedPort)
                                                   : qsTr("Opens a port on P2P servers for torrenting and hosting.")
                PToggle { checked: vpn.portForwarding; enabled: !vpn.isFree; onToggled: vpn.setSetting("portForwarding", checked) }
            }
            Card {
                iconName: "BoltFilled"
                title: qsTr("VPN Accelerator")
                paid: true
                description: qsTr("Up to 400% faster connections on distant servers.")
                PToggle { objectName: "vpnAcceleratorToggle"; checked: vpn.vpnAccelerator; enabled: !vpn.isFree; onToggled: vpn.setSetting("vpnAccelerator", checked) }
            }

            Card {
                id: splitCard
                iconName: "Filter"
                title: qsTr("Split tunneling")
                paid: true
                description: !vpn.splitTunneling ? qsTr("Choose apps or IP addresses that skip the VPN, or that are the only ones using it.")
                           : vpn.splitStarting ? qsTr("Starting Proton's split tunneling service…")
                           : vpn.splitMode === "include" ? qsTr("Only the apps and addresses below use the VPN.")
                           : qsTr("The apps and addresses below skip the VPN.")
                PToggle { checked: vpn.splitTunneling; enabled: !vpn.isFree && !vpn.splitStarting; onToggled: vpn.setSplitTunneling(checked) }
            }
            ColumnLayout {
                visible: vpn.splitTunneling
                Layout.fillWidth: true
                Layout.leftMargin: 48
                spacing: 8
                Segments {
                    readonly property var modes: ["exclude", "include"]
                    options: [[0, qsTr("Exclude these")], [1, qsTr("Only these")]]
                    value: Math.max(0, modes.indexOf(vpn.splitMode))
                    onPicked: (v) => vpn.setSplitMode(modes[v])
                }
                Repeater {
                    model: vpn.splitApps
                    Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: 40
                        radius: Theme.radiusSmall
                        color: Theme.interactionDefault
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10; anchors.rightMargin: 6
                            spacing: 10
                            Image {
                                Layout.preferredWidth: 22; Layout.preferredHeight: 22
                                source: "image://themeicon/" + (modelData.icon || "application-x-executable")
                                sourceSize: Qt.size(44, 44)
                            }
                            Text { textFormat: Text.PlainText; text: modelData.name; color: Theme.textNorm; elide: Text.ElideRight; Layout.fillWidth: true; font { family: Theme.fontFamily; pixelSize: Theme.body } }
                            AbstractButton {
                                id: removeApp
                                width: 32; height: 32
                                hoverEnabled: true
                                Accessible.name: qsTr("Remove %1").arg(modelData.name)
                                onClicked: vpn.setSplitApp(modelData.path, false)
                                contentItem: Item { Icon { anchors.centerIn: parent; name: "Cross"; size: 14; color: removeApp.hovered ? Theme.danger : Theme.textHint } }
                                background: Item { FocusRing { visible: removeApp.visualFocus; gap: 0 } }
                                ToolTip.visible: hovered; ToolTip.text: qsTr("Remove"); ToolTip.delay: 400
                            }
                        }
                    }
                }
                PButton { kind: "secondary"; iconName: "User"; text: qsTr("Add apps…"); onClicked: appPicker.open() }
                PTextField {
                    Layout.fillWidth: true
                    placeholderText: qsTr("IP addresses or ranges, e.g. 192.168.1.0/24")
                    text: vpn.splitIps
                    onEditingFinished: vpn.setSplitIps(text)
                }
                Text { textFormat: Text.PlainText
                    Layout.fillWidth: true
                    text: qsTr("Restart an app after adding it so its traffic follows the new rule.")
                    color: Theme.textHint
                    wrapMode: Text.WordWrap
                    font { family: Theme.fontFamily; pixelSize: Theme.caption }
                }
            }
            AppPicker { id: appPicker; parent: Overlay.overlay }

            SectionTitle { id: secAdvanced; text: qsTr("Advanced") }
            Card {
                iconName: "Earth"
                title: qsTr("Moderate NAT")
                paid: true
                description: qsTr("Better for gaming and peer-to-peer; strict NAT is more private.")
                PToggle { checked: vpn.moderateNat; enabled: !vpn.isFree; onToggled: vpn.setSetting("moderateNat", checked) }
            }
            Card {
                iconName: "Globe"
                title: qsTr("IPv6")
                description: qsTr("Route IPv6 traffic through the VPN.")
                PToggle { checked: vpn.ipv6; onToggled: vpn.setSetting("ipv6", checked) }
            }

            Card {
                iconName: "Servers"
                title: qsTr("Custom DNS")
                paid: true
                description: qsTr("Use your own DNS servers while connected (turns NetShield off).")
                PToggle {
                    checked: vpn.customDns
                    enabled: !vpn.isFree
                    onToggled: vpn.setCustomDns(checked, dnsField.text)
                }
            }
            PTextField {
                id: dnsField
                visible: vpn.customDns || activeFocus
                Layout.fillWidth: true
                Layout.leftMargin: 48
                placeholderText: qsTr("DNS servers, e.g. 9.9.9.9, 149.112.112.112")
                text: vpn.customDnsList
                onEditingFinished: if (vpn.customDns) vpn.setCustomDns(true, text)
            }

            SectionTitle { id: secGeneral; text: qsTr("General") }
            Card {
                iconName: "Eye"
                title: qsTr("Theme")
                Segments {
                    objectName: "themeSeg"
                    readonly property var modes: ["system", "dark", "light"]
                    options: [[0, qsTr("System")], [1, qsTr("Dark")], [2, qsTr("Light")]]
                    value: Math.max(0, modes.indexOf(vpn.themeMode))
                    onPicked: (v) => vpn.setAppSetting("theme", modes[v])
                }
            }
            Card {
                iconName: "Globe"
                title: qsTr("Language")
                description: qsTr("Arabic and Persian switch the layout to right-to-left.")
                ComboBox {
                    id: languageBox
                    objectName: "languageBox"
                    width: 210
                    // each language in its own name; "System" in the current one
                    model: vpn.languages.map(l => ({ value: l.value,
                                                     label: l.value === "system" ? qsTr("System") : l.label }))
                    textRole: "label"
                    valueRole: "value"
                    currentIndex: Math.max(0, vpn.languages.findIndex(l => l.value === vpn.language))
                    onActivated: vpn.setAppSetting("language", currentValue)
                    Accessible.name: qsTr("Language")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.body
                    palette.button: Theme.bgWeak
                    palette.buttonText: Theme.textNorm
                    palette.window: Theme.bgWeak
                    palette.text: Theme.textNorm
                    palette.highlight: Theme.interactionNorm
                    palette.base: Theme.bgWeak
                }
            }
            Card {
                iconName: "InfoCircle"
                title: qsTr("Notifications")
                description: qsTr("Tell me when I'm connected, or when the connection drops.")
                PToggle { checked: vpn.notificationsEnabled; onToggled: vpn.setAppSetting("notifications", checked) }
            }
            Card {
                iconName: "Play"
                title: qsTr("Connect on app start")
                description: qsTr("Connect automatically when the app opens.")
                Segments {
                    readonly property var modes: ["off", "fastest", "last"]
                    options: [[0, qsTr("Off")], [1, qsTr("Fastest")], [2, qsTr("Last")]]
                    value: Math.max(0, modes.indexOf(vpn.autoConnect))
                    onPicked: (v) => vpn.setAppSetting("autoConnect", modes[v])
                }
            }
            Card {
                iconName: "ArrowInToRectangle"
                title: qsTr("Launch at login")
                description: qsTr("Start in the tray when you log in.")
                PToggle { checked: vpn.launchAtLogin; onToggled: vpn.setAppSetting("launchAtLogin", checked) }
            }
            Card {
                iconName: "Eye"
                title: qsTr("Start minimized")
                description: qsTr("Open to the tray instead of showing the window.")
                PToggle { checked: vpn.startMinimized; onToggled: vpn.setAppSetting("startMinimized", checked) }
            }
            Card {
                iconName: "Lightbulb"
                title: qsTr("Anonymous crash reports")
                description: qsTr("Help fix bugs by sending anonymous crash reports.")
                PToggle { checked: vpn.crashReports; onToggled: vpn.setSetting("crashReports", checked) }
            }
            SectionTitle { id: secSupport; text: qsTr("Support") }
            component LinkCard: Card {
                id: link
                property string url: ""
                signal activated()
                function go() { url ? Qt.openUrlExternally(url) : activated() }
                activeFocusOnTab: true
                Accessible.role: url ? Accessible.Link : Accessible.Button
                Accessible.name: title
                Accessible.onPressAction: go()
                Keys.onReturnPressed: go()
                Keys.onEnterPressed: go()
                Keys.onSpacePressed: go()
                showFocus: link.activeFocus
                Icon { name: "ChevronRight"; size: 16; color: Theme.textHint }
                TapHandler { onTapped: link.go() }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
            // Keyboard shortcuts: everything the home screen does without a mouse
            Card {
                id: keysCard
                objectName: "shortcutsCard"
                iconName: "Sliders"
                title: qsTr("Keyboard shortcuts")
                description: [
                    qsTr("Ctrl+F: search countries · Down: into the list"),
                    qsTr("Up/Down: move · Enter: connect · Right: show cities"),
                    qsTr("Ctrl+1 / Ctrl+2: Countries / Profiles"),
                    qsTr("Ctrl+,: settings · Esc: close settings or clear search"),
                    qsTr("Tab: move between controls · Space: toggle")
                ].join("\n")
            }
            LinkCard { iconName: "InfoCircle"; title: qsTr("Support center"); url: "https://protonvpn.com/support" }
            LinkCard { iconName: "Lightbulb"; title: qsTr("Report an issue"); url: "https://github.com/ibra-kdbra/protonvpn-qt/issues" }   // this app's bugs go to its own tracker, not Proton
            LinkCard {
                iconName: "Sliders"; title: qsTr("Debug logs")
                description: qsTr("Open the folder with the connection logs.")
                onActivated: vpn.openLogs()
            }
            Text { textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.topMargin: 12
                text: vpn.versionInfo + "\n" + qsTr("Unofficial open-source client · GPL-3.0 · assets © Proton AG")
                color: Theme.textHint
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                font { family: Theme.fontFamily; pixelSize: Theme.caption }
            }
        }
    }
}
