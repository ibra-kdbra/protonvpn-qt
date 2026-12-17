#!/usr/bin/env python3
"""Render the UI headless with sample data and save screenshots (no Proton account needed).

  QT_QPA_PLATFORM=offscreen python3 tools/preview.py OUT_DIR [state ...]

States: login, twofa, disconnected, connecting, connected, securecore, degraded, settings, narrow
"""
import time as _time
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QTimer, QUrl, Property, QObject, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402,F401  (typed root window)
from PySide6.QtWidgets import QApplication  # noqa: E402

from proton.vpn.session.servers.types import ServerFeatureEnum as F, TierEnum  # noqa: E402
from proton_vpn_qt.i18n import SCRIPT_FONTS  # noqa: E402
from proton_vpn_qt.models import CityModel, CountryFilter, CountryModel  # noqa: E402

HERE = Path(__file__).resolve().parents[1] / "src" / "proton_vpn_qt"

SAMPLE = {  # code: (lat, lon, cities)
    "CH": (46.9, 7.4, ["Zurich", "Geneva"]), "DE": (52.5, 13.4, ["Berlin", "Frankfurt"]),
    "NL": (52.4, 4.9, ["Amsterdam"]), "US": (39.0, -98.0, ["New York", "Los Angeles", "Chicago", "Miami"]),
    "UK": (51.5, -0.1, ["London", "Manchester"]), "FR": (48.9, 2.3, ["Paris"]),
    "JP": (35.7, 139.7, ["Tokyo", "Osaka"]), "SE": (59.3, 18.1, ["Stockholm"]),
    "IS": (64.1, -21.9, ["Reykjavik"]), "CA": (45.4, -75.7, ["Toronto", "Vancouver"]),
    "AU": (-33.9, 151.2, ["Sydney", "Melbourne"]), "BR": (-23.5, -46.6, ["São Paulo"]),
    "SG": (1.35, 103.8, ["Singapore"]), "AE": (25.2, 55.3, ["Dubai"]), "TR": (41.0, 29.0, ["Istanbul"]),
    "ES": (40.4, -3.7, ["Madrid"]), "IT": (41.9, 12.5, ["Milan", "Rome"]), "PL": (52.2, 21.0, ["Warsaw"]),
    "RO": (44.4, 26.1, ["Bucharest"]), "ZA": (-26.2, 28.0, ["Johannesburg"]), "IN": (19.1, 72.9, ["Mumbai"]),
    "MX": (19.4, -99.1, ["Mexico City"]), "AR": (-34.6, -58.4, ["Buenos Aires"]), "NO": (59.9, 10.8, ["Oslo"]),
    "FI": (60.2, 24.9, ["Helsinki"]), "AT": (48.2, 16.4, ["Vienna"]), "HK": (22.3, 114.2, ["Hong Kong"]),
    "KR": (37.6, 127.0, ["Seoul"]), "EG": (30.0, 31.2, ["Cairo"]), "NZ": (-36.8, 174.8, ["Auckland"]),
}
FREE = {"NL", "JP", "US", "PL", "RO"}


def fake_server_list():
    logicals, n = [], 0
    for cc, (lat, lon, cities) in SAMPLE.items():
        for city in cities:
            for i in range(3):
                n += 1
                feats = []
                if i == 1 and cc in ("CH", "NL", "SE", "IS", "DE"):
                    feats.append(F.P2P)
                if i == 2 and cc in ("CH", "IS"):
                    feats.append(F.TOR)
                logicals.append(types.SimpleNamespace(
                    name=f"{cc}#{n}", exit_country=cc, entry_country=cc, features=feats,
                    tier=TierEnum.FREE if (cc in FREE and i == 0) else TierEnum.PLUS,
                    enabled=not (cc == "EG" and i == 2), load=(n * 37) % 97, score=n % 7,
                    city=city, location=city, host_country=None, latitude=lat, longitude=lon))
        if cc in ("US", "DE", "JP", "UK"):
            for entry in ("CH", "IS", "SE"):
                n += 1
                logicals.append(types.SimpleNamespace(
                    name=f"{entry}-{cc}#{n}", exit_country=cc, entry_country=entry,
                    features=[F.SECURE_CORE], tier=TierEnum.PLUS, enabled=True,
                    load=(n * 13) % 90, score=1, city="", location="", host_country=None,
                    latitude=lat, longitude=lon))
    return types.SimpleNamespace(logicals=logicals)


def _rec(name, *types, result=None):
    """A Qt slot that records (name, args) in self.calls — used by the UI tests.

    PySide needs a fixed arity, so build a function with exactly len(types) arguments.
    """
    def record(self, args):
        self.calls.append((name, args))
        return "x" if result is str else ([] if result == "QVariantList" else None)
    n = len(types)
    if n == 0:
        def fn(self): return record(self, ())
    elif n == 1:
        def fn(self, a): return record(self, (a,))
    elif n == 2:
        def fn(self, a, b): return record(self, (a, b))
    else:
        raise ValueError(n)
    fn.__name__ = name
    return Slot(*types, result=result)(fn) if result else Slot(*types)(fn)


class DemoBackend(QObject):
    phaseChanged = Signal(); busyChanged = Signal(); errorChanged = Signal()
    connectionChanged = Signal(); accountChanged = Signal(); settingsChanged = Signal()
    loginFailed = Signal(str); toast = Signal(str)
    recentsChanged = Signal(); appSettingsChanged = Signal(); trafficChanged = Signal()
    problemChanged = Signal(); otherVpnChanged = Signal(); homeChanged = Signal(); failoverChanged = Signal()
    splitChanged = Signal(); profilesChanged = Signal(); languageChanged = Signal()

    def __init__(self, state):
        super().__init__()
        self.calls = []
        self.countries, self.cities = CountryModel(self), CityModel(self)
        self.sl = fake_server_list()
        self.countries.load(self.sl, TierEnum.PLUS)
        self._phase = {"login": "login", "twofa": "twofa", "verify": "verify", "problem": "problem"}.get(state, "ready")
        self._other = "Windscribe" if state == "othervpn" else ""
        self._sc = state == "securecore"
        self._health = "degraded" if state == "degraded" else "good"
        state = "disconnected" if state == "othervpn" else "connected" if state in ("securecore", "degraded") else state
        self._state = state if state in ("connecting", "connected", "error") else "disconnected"
        self._theme = "dark"
        self._lang = "en"

    phase = Property(str, lambda s: s._phase, notify=phaseChanged)
    busy = Property(bool, lambda s: False, notify=busyChanged)
    error = Property(str, lambda s: "", notify=errorChanged)
    accountName = Property(str, lambda s: "alex", notify=accountChanged)
    planTitle = Property(str, lambda s: "Proton VPN Plus", notify=accountChanged)
    isFree = Property(bool, lambda s: False, notify=accountChanged)
    publicIp = Property(str, lambda s: "198.51.100.7" if s._state == "connected" else "203.0.113.42",
                        notify=accountChanged)
    publicCountry = Property(str, lambda s: "CH" if s._state == "connected" else "PT", notify=accountChanged)
    serverCount = Property(int, lambda s: s.countries.serverCount, notify=accountChanged)
    pins = Property("QVariantList", lambda s: s.countries.pins(), notify=accountChanged)
    countryCount = Property(int, lambda s: s.countries.rowCount(), notify=accountChanged)
    connectionState = Property(str, lambda s: s._state, notify=connectionChanged)
    serverName = Property(str, lambda s: "CH#4" if s._state != "disconnected" else "", notify=connectionChanged)
    countryCode = Property(str, lambda s: "CH" if s._state != "disconnected" else "", notify=connectionChanged)
    entryCountry = Property(str, lambda s: "SE" if s._sc else "", notify=connectionChanged)
    secureCore = Property(bool, lambda s: s._sc, notify=connectionChanged)
    linkHealth = Property(str, lambda s: s._health if s._state == "connected" else s._state,
                          notify=connectionChanged)
    timeline = Property("QVariantList", lambda s: [] if s._state == "disconnected" else (
        [{"time": "14:32", "kind": "stall", "text": "No traffic on CH#4; checking the tunnel"},
         {"time": "14:20", "kind": "connected", "text": "Connected to CH#4 · WireGuard"}]
        if s._health == "degraded" else
        [{"time": "14:31", "kind": "lost", "text": "Connection lost"},
         {"time": "14:20", "kind": "connected", "text": "Connected to CH#4 · WireGuard"}]
        if s._state == "error" else
        [{"time": "14:20", "kind": "connected", "text": "Connected to CH#4 · WireGuard"},
         {"time": "14:19", "kind": "switch", "text": "Skipped CH#2; trying another server"},
         {"time": "14:19", "kind": "retry", "text": "Reconnecting to CH#2 on a fresh route"},
         {"time": "14:18", "kind": "stall", "text": "No traffic on CH#2; checking the tunnel"}]),
        notify=connectionChanged)
    cityName = Property(str, lambda s: "Zurich", notify=connectionChanged)
    serverLoad = Property(int, lambda s: 34, notify=connectionChanged)
    protocolName = Property(str, lambda s: "WireGuard", notify=connectionChanged)
    forwardedPort = Property(int, lambda s: 0, notify=connectionChanged)
    connectionError = Property(str, lambda s: "CH#4 stopped answering. The connection timed out."
                               if s._state == "error" else "", notify=connectionChanged)
    sessionTime = Property(str, lambda s: "00:12:47", notify=connectionChanged)
    protocol = Property(str, lambda s: "protun-smart", notify=settingsChanged)
    netshield = Property(int, lambda s: 2, notify=settingsChanged)
    killswitch = Property(int, lambda s: 1, notify=settingsChanged)
    portForwarding = Property(bool, lambda s: False, notify=settingsChanged)
    vpnAccelerator = Property(bool, lambda s: True, notify=settingsChanged)
    moderateNat = Property(bool, lambda s: False, notify=settingsChanged)
    ipv6 = Property(bool, lambda s: True, notify=settingsChanged)
    crashReports = Property(bool, lambda s: True, notify=settingsChanged)
    recents = Property("QVariantList", lambda s: [
        {"kind": "country", "cc": "CH", "title": "Switzerland", "subtitle": "Fastest server"},
        {"kind": "city", "cc": "US", "title": "United States", "subtitle": "New York"},
        {"kind": "fastest", "cc": "", "title": "Fastest country", "subtitle": "Quick connect"}],
        notify=recentsChanged)
    trafficAvailable = Property(bool, lambda s: s._state == "connected", notify=trafficChanged)
    downRate = Property(str, lambda s: "4.2 MB/s", notify=trafficChanged)
    upRate = Property(str, lambda s: "380.0 KB/s", notify=trafficChanged)
    totalTraffic = Property(str, lambda s: "1.3 GB", notify=trafficChanged)
    trafficHistory = Property("QVariantList", lambda s: [
        [abs(__import__("math").sin(i / 5)) * 4e6 + 5e5, abs(__import__("math").cos(i / 7)) * 4e5]
        for i in range(60)], notify=trafficChanged)
    autoConnect = Property(str, lambda s: "last", notify=appSettingsChanged)
    notificationsEnabled = Property(bool, lambda s: True, notify=appSettingsChanged)
    themeMode = Property(str, lambda s: s._theme, notify=appSettingsChanged)
    language = Property(str, lambda s: s._lang if s._lang != "en" else "system", notify=appSettingsChanged)
    uiLanguage = Property(str, lambda s: s._lang, notify=languageChanged)
    uiFont = Property(str, lambda s: SCRIPT_FONTS.get(s._lang, ""), notify=languageChanged)

    @Property("QVariantList", constant=True)
    def languages(self):
        from proton_vpn_qt.i18n import LANGUAGES
        return [{"value": v, "label": l} for v, l in LANGUAGES]
    otherVpn = Property(str, lambda s: s._other, notify=otherVpnChanged)
    homeCountry = Property(str, lambda s: "EG", notify=homeChanged)
    autoFailover = Property(bool, lambda s: True, notify=failoverChanged)
    blockedCount = Property(int, lambda s: 3, notify=failoverChanged)
    networkName = Property(str, lambda s: "HomeWiFi_5G", notify=failoverChanged)
    networkProtocol = Property(str, lambda s: "Stealth", notify=failoverChanged)

    @Slot(str, result=str)
    def countryOutline(self, cc):
        from proton_vpn_qt.mapgeo import outline
        for r in self.countries._rows:
            if r["code"] == cc:
                return outline(round(r["lat"], 3), round(r["lon"], 3))
        return ""
    problem = Property(str, lambda s: "Proton's servers or NetworkManager didn't answer in time. If you're "
                       "online, your network may be blocking Proton.", notify=problemChanged)
    problemDetail = Property(str, lambda s: "TimeoutError: ", notify=problemChanged)
    problemRetryAt = Property("qint64", lambda s: int((_time.time() + 12) * 1000), notify=problemChanged)
    splitTunneling = Property(bool, lambda s: True, notify=settingsChanged)
    splitMode = Property(str, lambda s: "exclude", notify=settingsChanged)
    splitIps = Property(str, lambda s: "192.168.1.0/24", notify=settingsChanged)
    splitReady = Property(bool, lambda s: True, notify=splitChanged)
    splitStarting = Property(bool, lambda s: False, notify=splitChanged)
    splitApps = Property("QVariantList", lambda s: [
        {"name": "Mozilla Firefox", "path": "/usr/lib/firefox/firefox", "icon": "firefox"},
        {"name": "Telegram", "path": "/usr/bin/Telegram", "icon": "org.telegram.desktop"}], notify=settingsChanged)
    profiles = Property("QVariantList", lambda s: [
        {"id": "a1", "name": "Streaming", "color": "#F7607B", "target": "country", "cc": "US",
         "subtitle": "United States", "extra": "Stealth · NetShield: ads & trackers"},
        {"id": "b2", "name": "Torrents", "color": "#2CFFCC", "target": "p2p", "cc": "",
         "subtitle": "Fastest P2P server", "extra": "WireGuard"},
        {"id": "c3", "name": "Work", "color": "#8A6EFF", "target": "securecore", "cc": "CH",
         "subtitle": "Secure Core · Switzerland", "extra": ""}], notify=profilesChanged)
    userDisconnected = Property(bool, lambda s: False, notify=connectionChanged)
    customDns = Property(bool, lambda s: True, notify=settingsChanged)
    customDnsList = Property(str, lambda s: "9.9.9.9, 149.112.112.112", notify=settingsChanged)
    versionInfo = Property(str, lambda s: "Proton VPN Qt 0.1.0 · Proton VPN core 5.8.7 · Qt 6.12.0", constant=True)
    startMinimized = Property(bool, lambda s: False, notify=appSettingsChanged)
    launchAtLogin = Property(bool, lambda s: True, notify=appSettingsChanged)

    @Property("QVariantList", constant=True)
    def protocols(self):
        from proton_vpn_qt.backend import PROTOCOLS
        return [{"value": v, "label": l} for v, l in PROTOCOLS]

    @Slot(str, result=str)
    def countryName(self, cc):
        return self.countries.name_for(cc)

    @Slot(str)
    def showCities(self, cc):
        self.cities.load(self.sl, TierEnum.PLUS, cc)

    for _n in ("quickConnect", "disconnect", "logout", "clearError", "cancelTwoFactor", "openVerification", "continueVerification", "cancelVerification", "openLogs",
               "retryStartup", "connectAnother", "retrySame"):
        locals()[_n] = _rec(_n)
    for _n in ("connectCountry", "connectServer", "connectSecureCore", "submitTwoFactor", "connectProfile",
               "deleteProfile", "setSplitMode", "setSplitIps", "copyText"):
        locals()[_n] = _rec(_n, str)
    connectCity = _rec("connectCity", str, str)
    connectRecent = _rec("connectRecent", int)
    saveProfile = Slot("QVariantMap", result=str)(lambda self, a: "x")
    setSplitTunneling = _rec("setSplitTunneling", bool)
    setAutoFailover = _rec("setAutoFailover", bool)
    resetFailover = _rec("resetFailover")
    setSplitApp = _rec("setSplitApp", str, bool)
    installedApps = Slot(result="QVariantList")(lambda self: [])
    countryOptions = Slot(result="QVariantList")(lambda self: [])
    cityOptions = Slot(str, result="QVariantList")(lambda self, a: [])
    setCustomDns = _rec("setCustomDns", bool, str)
    removeRecent = _rec("removeRecent", int)
    setAppSetting = _rec("setAppSetting", str, "QVariant")
    login = _rec("login", str, str)
    setSetting = _rec("setSetting", str, "QVariant")


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[2:] or ["login", "twofa", "disconnected", "connecting", "connected", "settings", "narrow"]
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)    # each state closes its window before the next opens
    queue = list(wanted)
    keep = []

    def shoot_next():
        if not queue:
            app.quit(); return
        state = queue.pop(0)
        base = {"settings": "disconnected", "settings2": "disconnected", "narrow": "disconnected",
                "profiles": "connected", "split": "disconnected", "light": "connected",
                "arabic": "connected", "arabic-settings": "disconnected", "arabic-login": "login",
                "arabic-error": "error"}.get(state, state)
        from proton_vpn_qt.i18n import Translations
        lang = "ar" if state.startswith("arabic") else "en"
        if not hasattr(app, "_tr"):
            app._tr = Translations(app)
        app._tr.apply(lang)
        be = DemoBackend(base)
        be._lang = lang
        be.countries.relabel()
        if state == "light":
            be._theme = "light"
        flt = CountryFilter(be.countries)
        eng = QQmlApplicationEngine()
        eng.warnings.connect(lambda ws: [print("QML:", w.toString()) for w in ws])
        eng.addImportPath(str(HERE / "qml"))
        from proton_vpn_qt.splittunnel import ThemeIconProvider
        eng.addImageProvider("themeicon", ThemeIconProvider())
        ctx = eng.rootContext()
        for k, v in {"vpn": be, "countryList": flt, "cityList": be.cities,
                     "assetsUrl": QUrl.fromLocalFile(str(HERE / "assets")).toString(),
                     "iconPaths": json.loads((HERE / "assets/icons/paths.json").read_text()),
                     "mapMeta": json.loads((HERE / "assets/map/meta.json").read_text()),
                     "mapTiles": json.loads((HERE / "assets/map/tiles/index.json").read_text()),
                     "trayAvailable": False}.items():
            ctx.setContextProperty(k, v)
        eng.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
        if not eng.rootObjects():
            print(f"{state}: QML failed to load"); app.exit(1); return
        win = eng.rootObjects()[0]
        if state in ("login", "twofa", "verify", "arabic-login"):
            win.setWidth(1016); win.setHeight(659)
        elif state == "narrow":
            win.setWidth(820); win.setHeight(700)
        else:
            win.setWidth(1280); win.setHeight(800)
        win.show()
        keep.append((be, flt, eng))
        be.accountChanged.emit()
        if state == "profiles":
            QTimer.singleShot(200, lambda: win.findChild(QObject, "homePage").setProperty("sidebarPage", "profiles"))
        if state == "split":
            def open_split():
                home = win.findChild(QObject, "homePage")
                home.setProperty("settingsOpen", True)
                flick = win.findChild(QObject, "settingsFlick")
                QTimer.singleShot(400, lambda: flick.setProperty("contentY", 520))
            QTimer.singleShot(200, open_split)
        if state in ("settings", "settings2", "arabic-settings"):
            QTimer.singleShot(300, lambda: win.findChild(QObject, "") and None)

            def open_settings():
                home = win.findChild(QObject, "homePage")
                if home is not None:
                    home.setProperty("settingsOpen", True)
                if state == "settings2":
                    flick = win.findChild(QObject, "settingsFlick")
                    QTimer.singleShot(400, lambda: flick.setProperty("contentY", flick.property("contentHeight") - flick.property("height")))
            QTimer.singleShot(200, open_settings)

        def grab():
            win.grabWindow().save(str(out / f"{state}.png"))
            print(f"{state}: saved")
            win.close()
            QTimer.singleShot(50, shoot_next)
        QTimer.singleShot(int(__import__("os").environ.get("SHOT_MS", "2200")), grab)

    QTimer.singleShot(0, shoot_next)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
