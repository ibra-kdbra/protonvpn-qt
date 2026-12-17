import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import theme
import components

// Sign-in and two-factor screens (Windows: UI/Login/LoginPageView.xaml).
Item {
    id: page
    property string message: ""

    Connections {
        target: vpn
        function onLoginFailed(msg) { page.message = msg; codeRow.clear() }
        function onPhaseChanged() { page.message = "" }
    }

    // Protected-green glow across the top, like the Windows sign-in window.
    Rectangle {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 375
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.loginGlow }
            GradientStop { position: 1; color: Qt.alpha(Theme.loginGlow, 0) }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 32
        spacing: 32

        // ── left: form pane ──
        Rectangle {
            Layout.preferredWidth: 452
            Layout.fillHeight: true
            radius: Theme.radius
            color: Qt.alpha(Theme.bgNorm, 0.85)
            border.color: Theme.borderWeak

            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 32
                anchors.rightMargin: 32
                anchors.topMargin: 24
                anchors.bottomMargin: 24
                spacing: 0

                Row {   // our own mark: this is an unofficial client, not Proton's app
                    objectName: "brand"
                    Layout.preferredHeight: 45
                    Layout.bottomMargin: 36
                    spacing: 10
                    Image {
                        source: assetsUrl + "/icons/app.svg"
                        sourceSize: Qt.size(80, 80); width: 40; height: 40
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        Text { textFormat: Text.PlainText
                            text: "ProtonVPN Qt"
                            color: Theme.textNorm
                            font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.Bold }
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Unofficial client")
                            color: Theme.textHint
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                        }
                    }
                }

                StackLayout {
                    Layout.fillWidth: true
                    currentIndex: vpn.phase === "twofa" ? 1 : vpn.phase === "verify" ? 2 : 0

                    // sign in
                    ColumnLayout {
                        spacing: 10
                        Text { textFormat: Text.PlainText
                            text: qsTr("Sign in")
                            color: Theme.textNorm
                            font { family: Theme.fontFamily; pixelSize: Theme.title; weight: Font.DemiBold }
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Enter your Proton Account details.")
                            color: Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.body }
                            Layout.bottomMargin: 14
                        }
                        Text { textFormat: Text.PlainText; text: qsTr("Email or username"); color: Theme.textWeak; font { family: Theme.fontFamily; pixelSize: Theme.caption } }
                        PTextField {
                            id: user
                            objectName: "userField"
                            Layout.fillWidth: true
                            focus: vpn.phase === "login"
                            enabled: !vpn.busy
                            onAccepted: pass.forceActiveFocus()
                        }
                        Text { textFormat: Text.PlainText; text: qsTr("Password"); color: Theme.textWeak; font { family: Theme.fontFamily; pixelSize: Theme.caption }
                Layout.topMargin: 4 }
                        PTextField {
                            id: pass
                            objectName: "passField"
                            Layout.fillWidth: true
                            echoMode: reveal.checked ? TextInput.Normal : TextInput.Password
                            enabled: !vpn.busy
                            trailingSpace: 40
                            onAccepted: signIn.clicked()
                            AbstractButton {
                                id: reveal
                                checkable: true
                                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                                width: 32; height: 32
                                anchors.rightMargin: 4
                                Accessible.name: reveal.checked ? qsTr("Hide password") : qsTr("Show password")
                                contentItem: Item { Icon { anchors.centerIn: parent; name: reveal.checked ? "EyeSlash" : "Eye"; size: 16; color: Theme.textWeak } }
                                background: Item { FocusRing { visible: reveal.visualFocus; gap: 0 } }
                            }
                        }
                        Text { textFormat: Text.PlainText
                            visible: page.message !== ""
                            text: page.message
                            color: Theme.danger
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                        }
                        PButton {
                            id: signIn
                            objectName: "signInButton"
                            Layout.fillWidth: true
                            Layout.topMargin: 14
                            large: true
                            text: vpn.busy ? qsTr("Signing in…") : qsTr("Sign in")
                            enabled: !vpn.busy && user.text.length > 0 && pass.text.length > 0
                            onClicked: { page.message = ""; vpn.login(user.text, pass.text) }
                        }
                        PButton {
                            Layout.fillWidth: true
                            kind: "secondary"
                            large: true
                            text: qsTr("Create account")
                            onClicked: Qt.openUrlExternally("https://account.protonvpn.com/signup")
                        }
                    }

                    // two-factor
                    ColumnLayout {
                        spacing: 10
                        PButton {
                            kind: "ghost"
                            iconName: "ArrowLeft"
                            text: qsTr("Back")
                            onClicked: vpn.cancelTwoFactor()
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Two-factor authentication")
                            color: Theme.textNorm
                            font { family: Theme.fontFamily; pixelSize: Theme.title; weight: Font.DemiBold }
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Enter the 6-digit code from your authenticator app.")
                            color: Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.body }
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            Layout.bottomMargin: 10
                        }
                        // One hidden input holds the code; six boxes display it (paste works natively).
                        Item {
                            id: codeRow
                            implicitWidth: 6 * 52 + 5 * 8 + 16
                            implicitHeight: 56
                            function clear() { codeInput.text = ""; codeInput.forceActiveFocus() }
                            function code() { return codeInput.text }
                            TextInput {
                                id: codeInput
                                objectName: "codeInput"
                                anchors.fill: parent
                                opacity: 0
                                maximumLength: 6
                                focus: vpn.phase === "twofa"
                                inputMethodHints: Qt.ImhDigitsOnly
                                validator: RegularExpressionValidator { regularExpression: /[0-9]{0,6}/ }
                                cursorVisible: false
                                onTextEdited: if (text.length === 6) vpn.submitTwoFactor(text)
                            }
                            Row {
                                spacing: 8
                                Repeater {
                                    model: 6
                                    Rectangle {
                                        width: 52
                                        height: 56
                                        x: 0
                                        radius: Theme.radius
                                        color: Theme.bgWeak
                                        readonly property bool current: codeInput.activeFocus &&
                                            (codeInput.text.length === index || (index === 5 && codeInput.text.length === 6))
                                        border.width: current ? 2 : 1
                                        border.color: current ? Theme.borderFocus : Theme.borderWeak
                                        // 16px extra gap after the third box, like Windows
                                        transform: Translate { x: index >= 3 ? 16 : 0 }
                                        Text { textFormat: Text.PlainText
                                            anchors.centerIn: parent
                                            text: codeInput.text.charAt(index)
                                            color: Theme.textNorm
                                            font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
                                        }
                                    }
                                }
                            }
                            MouseArea { anchors.fill: parent; onClicked: codeInput.forceActiveFocus() }
                        }
                        Text { textFormat: Text.PlainText
                            visible: page.message !== ""
                            text: page.message
                            color: Theme.danger
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                        }
                        PButton {
                            Layout.fillWidth: true
                            Layout.topMargin: 14
                            large: true
                            text: vpn.busy ? qsTr("Authenticating…") : qsTr("Authenticate")
                            enabled: !vpn.busy && codeRow.code().length === 6
                            onClicked: vpn.submitTwoFactor(codeRow.code())
                        }
                    }

                    // human verification (CAPTCHA or an email/SMS code), done in the browser
                    ColumnLayout {
                        objectName: "verifyStep"
                        spacing: 10
                        PButton {
                            kind: "ghost"
                            iconName: "ArrowLeft"
                            text: qsTr("Back")
                            onClicked: vpn.cancelVerification()
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Verify it's you")
                            color: Theme.textNorm
                            font { family: Theme.fontFamily; pixelSize: Theme.title; weight: Font.DemiBold }
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        Text { textFormat: Text.PlainText
                            text: qsTr("Proton asks for a quick check. Complete it in the browser page that opened, then continue here.")
                            color: Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.body }
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            Layout.bottomMargin: 10
                        }
                        Text { textFormat: Text.PlainText
                            visible: page.message !== ""
                            text: page.message
                            color: Theme.danger
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                            font { family: Theme.fontFamily; pixelSize: Theme.caption }
                        }
                        PButton {
                            objectName: "continueVerification"
                            Layout.fillWidth: true
                            Layout.topMargin: 14
                            large: true
                            focus: vpn.phase === "verify"
                            text: vpn.busy ? qsTr("Signing in…") : qsTr("Continue")
                            enabled: !vpn.busy
                            onClicked: { page.message = ""; vpn.continueVerification() }
                        }
                        PButton {
                            Layout.fillWidth: true
                            kind: "secondary"
                            large: true
                            text: qsTr("Open the page again")
                            onClicked: vpn.openVerification()
                        }
                    }
                }
                Item { Layout.fillHeight: true }
                Text {
                    text: "<a href='https://account.proton.me/reset-password'>" + qsTr("Forgot password?") + "</a>"
                    textFormat: Text.StyledText
                    linkColor: Theme.link
                    font { family: Theme.fontFamily; pixelSize: Theme.body }
                    onLinkActivated: (url) => Qt.openUrlExternally(url)
                }
            }
        }

        // ── right: illustration ──
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 24
            Item { Layout.fillHeight: true }
            Image {
                source: assetsUrl + "/icons/globe-illustration.png"
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: Math.min(parent.width * 0.75, 340)
                Layout.preferredHeight: Layout.preferredWidth * 1140 / 1290
                fillMode: Image.PreserveAspectFit
                smooth: true
                mipmap: true
            }
            Text { textFormat: Text.PlainText
                text: qsTr("An open-source Linux client for Proton VPN")
                color: Theme.textNorm
                font { family: Theme.fontFamily; pixelSize: Theme.titleLarge * 0.85; weight: Font.DemiBold }
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }
            // one row when the three badges fit (English), stacked when they don't (longer languages)
            GridLayout {
                id: badges
                Layout.alignment: Qt.AlignHCenter
                Layout.maximumWidth: parent.width
                readonly property real rowWidth: {
                    var w = 0
                    for (var i = 0; i < children.length; ++i) w += children[i].implicitWidth
                    return w + columnSpacing * 2
                }
                columns: rowWidth <= parent.width ? 3 : 1
                columnSpacing: 24
                rowSpacing: 10
                Repeater {
                    model: [["open-source", qsTr("Open-source")]]
                    Row {
                        Layout.alignment: Qt.AlignHCenter
                        spacing: 8
                        Image {
                            source: assetsUrl + "/icons/" + modelData[0] + ".png"
                            width: 24; height: 24
                            sourceSize: Qt.size(48, 48)
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text { textFormat: Text.PlainText
                            text: modelData[1]
                            color: Theme.textWeak
                            font { family: Theme.fontFamily; pixelSize: Theme.bodyMedium }
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }
            Item { Layout.fillHeight: true }
        }
    }
}
