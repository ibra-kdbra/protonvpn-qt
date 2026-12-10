import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme

// Create / edit a connection profile (Windows: Profiles page editor).
Popup {
    id: ed
    modal: true
    focus: true
    padding: 20
    width: Math.min(460, parent ? parent.width - 32 : 460)
    anchors.centerIn: Overlay.overlay
    property var profile: ({})
    readonly property var colors: ["#8A6EFF", "#2CFFCC", "#F7607B", "#FFAD33", "#4BB99D", "#5BA0FF", "#FF7AD9"]
    readonly property var targets: [["fastest", qsTr("Fastest country")], ["country", qsTr("Fastest in a country")],
        ["city", qsTr("City")], ["securecore", qsTr("Secure Core")], ["p2p", qsTr("Fastest P2P")], ["server", qsTr("Specific server")]]
    property var countries: []

    function openFor(p) {
        profile = p ? JSON.parse(JSON.stringify(p)) : { name: "", color: colors[0], target: "fastest", cc: "", city: "", server: "", protocol: "", netshield: -1 }
        countries = vpn.countryOptions()
        nameField.text = profile.name || ""
        open()
    }
    function set(key, value) { var p = profile; p[key] = value; profile = p }

    Overlay.modal: Rectangle { color: Theme.backdrop }
    background: Rectangle { radius: Theme.radius; color: Theme.bgNorm; border.color: Theme.borderNorm }

    component Label_: Text { textFormat: Text.PlainText
        color: Theme.textWeak
        font { family: Theme.fontFamily; pixelSize: Theme.caption }
        Layout.topMargin: 6
    }
    component Combo: ComboBox {
        Layout.fillWidth: true
        font.family: Theme.fontFamily
        font.pixelSize: Theme.body
        palette.button: Theme.bgWeak; palette.buttonText: Theme.textNorm; palette.window: Theme.bgWeak
        palette.text: Theme.textNorm; palette.highlight: Theme.interactionNorm; palette.base: Theme.bgWeak
    }

    contentItem: ColumnLayout {
        spacing: 6
        Text { textFormat: Text.PlainText
            text: ed.profile.id ? qsTr("Edit profile") : qsTr("New profile")
            color: Theme.textNorm
            font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
        }
        Label_ { text: qsTr("Name") }
        PTextField { id: nameField; Layout.fillWidth: true; placeholderText: qsTr("e.g. Streaming, Work, Gaming"); onTextEdited: ed.set("name", text) }
        Label_ { text: qsTr("Colour") }
        Row {
            spacing: 8
            Repeater {
                model: ed.colors
                AbstractButton {
                    id: swatch
                    readonly property bool on: ed.profile.color === modelData
                    width: 32; height: 32
                    Accessible.name: qsTr("Colour %1").arg(index + 1)
                    Accessible.checkable: true
                    Accessible.checked: on
                    onClicked: ed.set("color", modelData)
                    background: Rectangle {
                        radius: 16
                        color: modelData
                        // selected: a ring in the text colour with a gap, visible on light and dark
                        border.width: swatch.on ? 2 : 0
                        border.color: Theme.bgNorm
                        Rectangle {
                            visible: swatch.on
                            anchors.fill: parent; anchors.margins: -2
                            radius: 18; color: "transparent"
                            border.width: 2; border.color: Theme.textNorm
                        }
                        FocusRing { visible: swatch.visualFocus; radius: 16; gap: 4 }
                    }
                }
            }
        }
        Label_ { text: qsTr("Connect to") }
        Combo {
            model: ed.targets.map(t => t[1])
            currentIndex: Math.max(0, ed.targets.findIndex(t => t[0] === ed.profile.target))
            onActivated: (i) => ed.set("target", ed.targets[i][0])
        }
        Label_ { visible: countryCombo.visible; text: ed.profile.target === "p2p" ? qsTr("Country (optional)") : qsTr("Country") }
        Combo {
            id: countryCombo
            visible: ["country", "city", "securecore", "p2p"].indexOf(ed.profile.target) >= 0
            model: (ed.profile.target === "p2p" ? [qsTr("Any country")] : []).concat(ed.countries.map(c => c.name))
            readonly property int offset: ed.profile.target === "p2p" ? 1 : 0
            currentIndex: {
                var i = ed.countries.findIndex(c => c.code === ed.profile.cc)
                return i < 0 ? (offset ? 0 : -1) : i + offset
            }
            onActivated: (i) => ed.set("cc", i - offset < 0 ? "" : ed.countries[i - offset].code)
        }
        Label_ { visible: ed.profile.target === "city"; text: qsTr("City") }
        Combo {
            visible: ed.profile.target === "city"
            model: ed.profile.cc ? vpn.cityOptions(ed.profile.cc) : []
            currentIndex: model.indexOf(ed.profile.city)
            onActivated: (i) => ed.set("city", model[i])
        }
        Label_ { visible: ed.profile.target === "server"; text: qsTr("Server name") }
        PTextField {
            visible: ed.profile.target === "server"
            Layout.fillWidth: true
            placeholderText: "CH#10"
            text: ed.profile.server || ""
            onTextEdited: ed.set("server", text.toUpperCase())
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            ColumnLayout {
                Layout.fillWidth: true
                Label_ { text: qsTr("Protocol") }
                Combo {
                    model: [qsTr("Default")].concat(vpn.protocols.map(p => p.label))
                    currentIndex: ed.profile.protocol ? vpn.protocols.findIndex(p => p.value === ed.profile.protocol) + 1 : 0
                    onActivated: (i) => ed.set("protocol", i === 0 ? "" : vpn.protocols[i - 1].value)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Label_ { text: qsTr("NetShield") }
                Combo {
                    model: [qsTr("Default"), qsTr("Off"), qsTr("Malware"), qsTr("Ads & trackers")]
                    currentIndex: (ed.profile.netshield === undefined || ed.profile.netshield < 0) ? 0 : ed.profile.netshield + 1
                    onActivated: (i) => ed.set("netshield", i - 1)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 14
            PButton {
                visible: !!ed.profile.id
                kind: "ghost"
                text: qsTr("Delete")
                onClicked: { vpn.deleteProfile(ed.profile.id); ed.close() }
            }
            Item { Layout.fillWidth: true }
            PButton { kind: "secondary"; text: qsTr("Cancel"); onClicked: ed.close() }
            PButton {
                text: qsTr("Save")
                enabled: (ed.profile.name || "").trim() !== ""
                         && (["country", "city", "securecore"].indexOf(ed.profile.target) < 0 || ed.profile.cc)
                         && (ed.profile.target !== "city" || ed.profile.city)
                         && (ed.profile.target !== "server" || ed.profile.server)
                onClicked: if (vpn.saveProfile(ed.profile) !== "") ed.close()
            }
        }
    }
}
