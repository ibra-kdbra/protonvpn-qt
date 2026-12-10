import QtQuick
import QtQuick.Controls.Basic
import theme
import components
import "pages"

ApplicationWindow {
    id: win
    title: "ProtonVPN Qt"
    color: Theme.bgNorm
    minimumWidth: 566
    minimumHeight: 609
    width: 1200
    height: 760
    visible: false
    font.family: Theme.fontFamily
    Binding { target: Theme; property: "mode"; value: vpn.themeMode }
    Binding { target: Theme; property: "language"; value: vpn.uiLanguage || "en" }
    Binding { target: Theme; property: "scriptFont"; value: vpn.uiFont || "" }
    Binding { target: Theme; property: "motionScale"; value: typeof motionScale !== "undefined" ? motionScale : 1 }

    // Sign-in uses the Windows login window size.
    readonly property bool signedIn: vpn.phase === "ready"
    onSignedInChanged: if (!signedIn) { width = 1016; height = 659 }

    // Closing hides to the tray while signed in, like the Windows app.
    onClosing: (close) => {
        if (trayAvailable) { close.accepted = false; win.hide() }
    }

    Loader {
        anchors.fill: parent
        // Arabic: the whole interface mirrors (sidebar right, widgets left), except the map
        LayoutMirroring.enabled: Qt.application.layoutDirection === Qt.RightToLeft
        LayoutMirroring.childrenInherit: true
        sourceComponent: vpn.phase === "starting" ? splash
                       : vpn.phase === "problem" ? problemC
                       : vpn.phase === "ready" ? homeC : loginC
    }
    Component { id: loginC; LoginPage {} }
    Component { id: homeC; HomePage { objectName: "homePage" } }
    Component {
        id: problemC
        Item {
            id: problem
            // seconds until the automatic retry; -1 while a retry is running
            property int secondsLeft: -1
            function tick() {
                secondsLeft = vpn.problemRetryAt > 0
                    ? Math.max(0, Math.ceil((vpn.problemRetryAt - Date.now()) / 1000)) : -1
            }
            Component.onCompleted: tick()
            Connections { target: vpn; function onProblemChanged() { problem.tick() } }
            Timer { interval: 1000; repeat: true; running: true; onTriggered: problem.tick() }

            Column {
                anchors.centerIn: parent
                width: Math.min(parent.width - 64, 460)
                spacing: 16
                Image {
                    anchors.horizontalCenter: parent.horizontalCenter
                    source: assetsUrl + "/icons/proton-vpn-off.svg"
                    sourceSize: Qt.size(128, 128); width: 56; height: 56
                }
                Text { textFormat: Text.PlainText
                    width: parent.width
                    text: qsTr("Can't reach Proton")
                    horizontalAlignment: Text.AlignHCenter
                    color: Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.subtitle; weight: Font.DemiBold }
                }
                Text { textFormat: Text.PlainText
                    objectName: "problemText"
                    width: parent.width
                    text: vpn.problem
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    color: Theme.textNorm
                    font { family: Theme.fontFamily; pixelSize: Theme.body }
                }
                Text { textFormat: Text.PlainText
                    objectName: "problemStatus"
                    width: parent.width
                    text: (problem.secondsLeft < 0 ? qsTr("Trying again now…")
                           : qsTr("Trying again automatically in %n s.", "", problem.secondsLeft))
                          + " " + qsTr("You're still signed in.")
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    color: Theme.textWeak
                    font { family: Theme.fontFamily; pixelSize: Theme.body }
                }
                PButton {
                    objectName: "retryButton"
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qsTr("Retry now")
                    enabled: problem.secondsLeft >= 0
                    onClicked: vpn.retryStartup()
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 4
                    PButton {
                        objectName: "copyProblemButton"
                        kind: "ghost"
                        text: qsTr("Copy details")
                        visible: vpn.problemDetail !== ""
                        onClicked: vpn.copyText(vpn.problem + "\n" + vpn.problemDetail)
                    }
                    PButton { objectName: "openLogsButton"; kind: "ghost"; text: qsTr("Open logs"); onClicked: vpn.openLogs() }
                    PButton { objectName: "problemSignOut"; kind: "ghost"; text: qsTr("Sign out"); onClicked: vpn.logout() }
                }
            }
        }
    }
    Component {
        id: splash
        Item {
            Image {
                anchors.centerIn: parent
                source: assetsUrl + "/icons/app.svg"
                sourceSize: Qt.size(128, 128)
                width: 64; height: 64
                SequentialAnimation on opacity {
                    running: !Theme.reducedMotion
                    loops: Animation.Infinite
                    NumberAnimation { from: 1; to: 0.4; duration: Theme.ms(700); easing.type: Easing.InOutSine }
                    NumberAnimation { from: 0.4; to: 1; duration: Theme.ms(700); easing.type: Easing.InOutSine }
                }
            }
        }
    }

    // error / info toast
    Rectangle {
        id: toast
        property string text: ""
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 24 }
        width: Math.min(parent.width - 48, msg.implicitWidth + 48)
        height: 44
        radius: Theme.radius
        color: Qt.alpha(Theme.bgWeak, 0.97)
        border.color: Theme.borderNorm
        opacity: text !== "" ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        Text { textFormat: Text.PlainText
            id: msg
            anchors.centerIn: parent
            width: parent.width - 32
            text: toast.text
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
            color: Theme.textNorm
            font.pixelSize: Theme.body
        }
        Timer { id: hideToast; interval: 5000; onTriggered: { toast.text = ""; vpn.clearError() } }
        function show(t) { text = t; hideToast.restart() }
    }
    Connections {
        target: vpn
        function onToast(t) { toast.show(t) }
        function onErrorChanged() { if (vpn.error) toast.show(vpn.error) }
    }
}
