pragma Singleton
import QtQuick

// Proton VPN Windows client dark theme (Common.UI/Styles/Colors.xaml, Typography.xaml).
QtObject {
    // "dark" | "light" | "system" (set from the app setting in Main.qml)
    property string mode: "dark"
    readonly property bool light: mode === "light" ||
        (mode === "system" && Qt.styleHints.colorScheme === Qt.ColorScheme.Light)

    // backgrounds
    readonly property color bgNorm: light ? "#FFFFFF" : "#16141C"
    readonly property color bgWeak: light ? "#F5F4F2" : "#292733"
    readonly property color bgStrong: light ? "#E5E4E1" : "#3F3B4C"
    readonly property color bgNormHover: light ? "#F5F4F2" : "#2E2C33"
    readonly property color bgWeakHover: light ? "#EAE9E6" : "#3F3D48"
    readonly property color bgStrongHover: light ? "#DCDBD8" : "#534F5E"
    // text
    readonly property color textNorm: light ? "#0C0C14" : "#FFFFFF"
    readonly property color textWeak: light ? "#B30C0C14" : "#B3FFFFFF"
    readonly property color textHint: light ? "#990C0C14" : "#80FFFFFF"     // light: 5.0:1 on bgWeak
    readonly property color textDisabled: light ? "#4D0C0C14" : "#4DFFFFFF"
    readonly property color textInvert: light ? "#FFFFFF" : "#1C1B24"
    readonly property color textOnAccent: "#FFFFFF"                           // on interactionNorm: 5.2:1
    // interaction
    readonly property color primary: light ? "#6D4AFF" : "#8A6EFF"
    readonly property color interactionNorm: light ? "#6D4AFF" : "#6D4AFF"
    readonly property color interactionNormHover: light ? "#5B38E6" : "#7C5CFF"
    readonly property color interactionNormActive: light ? "#4E2FCC" : "#8A6EFF"
    readonly property color interactionWeak: light ? "#E5E4E1" : "#4A4658"
    readonly property color interactionWeakHover: light ? "#DCDBD8" : "#5C5969"
    readonly property color interactionWeakActive: light ? "#D1CFCD" : "#6E6B79"
    readonly property color interactionDefault: light ? "#0A0C0C14" : "#0DFFFFFF"
    readonly property color interactionDefaultHover: light ? "#140C0C14" : "#1AFFFFFF"
    readonly property color interactionDefaultActive: light ? "#240C0C14" : "#33FFFFFF"
    readonly property color link: light ? "#6D4AFF" : "#9880FF"
    // borders
    readonly property color borderNorm: light ? "#260C0C14" : "#33FFFFFF"
    readonly property color borderWeak: light ? "#140C0C14" : "#1AFFFFFF"
    readonly property color borderFocus: "#6D4AFF"
    // outline of controls whose fill alone doesn't separate them (toggle off, text field): >= 3:1
    readonly property color borderControl: light ? "#858380" : "#7D798C"
    // signals
    readonly property color danger: light ? "#B71432" : "#F7607B"
    readonly property color warning: light ? "#985000" : "#FFAD33"     // light: 4.97:1 on the map
    readonly property color success: light ? "#0A735A" : "#4BB99D"
    readonly property color vpnGreen: light ? "#0A735A" : "#2CFFCC"    // light: 4.79:1 on the map
    readonly property color disruptiveHover: light ? "#F2C6CE" : "#995B70"
    readonly property color disruptivePressed: light ? "#EBB0BB" : "#A4667A"
    readonly property color backdrop: light ? "#4D000000" : "#7A000000"
    // map
    readonly property color mapBackground: light ? "#EAE9E6" : "#292733"
    readonly property color mapLand: light ? "#FFFFFF" : "#3E3A4A"
    readonly property color mapOutline: light ? "#C9C7C3" : "#676278"
    readonly property color pinNeutral: light ? "#7A7875" : "#898990"
    readonly property color mapPinRing: light ? "#FFFFFF" : "#CCFFFFFF"
    readonly property color mapArcIdle: light ? "#8A6EFF" : "#B9A8FF"
    readonly property color loginGlow: Qt.alpha(vpnGreen, light ? 0.18 : 0.25)

    // typography — Segoe UI Variable on Windows; Inter/Noto Sans here
    property string language: "en"
    property string scriptFont: ""      // set for non-Latin languages (i18n.SCRIPT_FONTS)
    readonly property string latinFont: Qt.fontFamilies().indexOf("Inter") >= 0 ? "Inter" : "Noto Sans"
    readonly property string fontFamily: scriptFont !== "" && Qt.fontFamilies().indexOf(scriptFont) >= 0
        ? scriptFont : latinFont
    readonly property int titleLarge: 40
    readonly property int title: 28
    readonly property int subtitle: 20
    readonly property int bodyLarge: 18
    readonly property int bodyMedium: 16
    readonly property int body: 14
    readonly property int caption: 12
    // sidebar list rows (Windows ConnectionRow): a step between body and bodyMedium
    readonly property int listTitle: 15
    readonly property int listSubtitle: 13

    // shape and motion
    readonly property int radius: 8
    readonly property int radiusSmall: 4
    // the desktop's animation speed (KDE AnimationDurationFactor; 0 = animations off).
    // Every duration goes through ms(); looping animations stop when reducedMotion.
    property real motionScale: 1
    readonly property bool reducedMotion: motionScale <= 0
    function ms(d) { return Math.round(d * Math.max(0, motionScale)) }
    readonly property int fast: ms(167)
    readonly property int normal: ms(250)
    readonly property int slow: ms(1000)

    function loadColor(load) {
        return load > 90 ? danger : load >= 75 ? warning : success
    }
    function stateColor(state) {
        return state === "connected" ? vpnGreen
             : state === "connecting" || state === "disconnecting" ? textNorm
             : state === "error" ? warning : danger
    }
}
