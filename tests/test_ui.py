"""Automated UI tests: real mouse clicks and typing on the real QML, offscreen.

A recording backend (tools/preview.py DemoBackend) stands in for Proton's libraries, so
each test asserts what the interface asked the backend to do. No account, no network,
no VPN changes.

    QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_ui.py
"""
import json
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem, QQuickWindow  # noqa: E402,F401
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

HERE = ROOT / "src" / "proton_vpn_qt"
APP = QApplication.instance() or QApplication([])


class Ui:
    def __init__(self, state, size=(1280, 800), motion=1.0, theme="dark", lang="en"):
        from preview import DemoBackend
        from proton_vpn_qt.models import CountryFilter
        from proton_vpn_qt.splittunnel import ThemeIconProvider
        from proton_vpn_qt.i18n import Translations
        if not hasattr(APP, "_tr"):
            APP._tr = Translations(APP)
        APP._tr.apply(lang)
        self.be = DemoBackend(state)
        self.be._theme = theme
        self.be._lang = lang
        self.be.countries.relabel()
        self.countries = CountryFilter(self.be.countries)
        self.eng = QQmlApplicationEngine()
        self.eng.addImportPath(str(HERE / "qml"))
        self.eng.addImageProvider("themeicon", ThemeIconProvider())
        self.warnings = []
        self.eng.warnings.connect(lambda ws: self.warnings.extend(w.toString() for w in ws))
        ctx = self.eng.rootContext()
        for k, v in {"vpn": self.be, "countryList": self.countries, "cityList": self.be.cities,
                     "assetsUrl": QUrl.fromLocalFile(str(HERE / "assets")).toString(),
                     "iconPaths": json.loads((HERE / "assets/icons/paths.json").read_text()),
                     "mapMeta": json.loads((HERE / "assets/map/meta.json").read_text()),
                     "mapTiles": json.loads((HERE / "assets/map/tiles/index.json").read_text()),
                     "trayAvailable": False, "motionScale": motion}.items():
            ctx.setContextProperty(k, v)
        self.eng.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
        assert self.eng.rootObjects(), "QML failed to load: " + "\n".join(self.warnings)
        self.win = self.eng.rootObjects()[0]
        self.win.setWidth(size[0])
        self.win.setHeight(size[1])
        self.win.show()
        self.be.accountChanged.emit()
        QTest.qWait(400)

    def item(self, name) -> QQuickItem:
        """Find by objectName in the visual tree (delegates are not QObject children)."""
        stack = [self.win.contentItem()]
        while stack:
            it = stack.pop()
            if it.objectName() == name:
                return it
            stack.extend(it.childItems())
        it = self.win.findChild(QQuickItem, name)
        assert it is not None, f"no item named {name!r}"
        return it

    def click(self, name, dx=0.5, dy=0.5):
        it = self.item(name)
        assert it.isVisible(), f"{name} is not visible"
        p = it.mapToScene(QPointF(it.width() * dx, it.height() * dy)).toPoint()
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, p)
        QTest.qWait(250)

    def keys(self, text):
        for ch in text:
            for kind in (QEvent.KeyPress, QEvent.KeyRelease):
                APP.sendEvent(self.win, QKeyEvent(kind, 0, Qt.NoModifier, ch))
        QTest.qWait(150)

    def type(self, name, text):
        self.click(name)
        self.keys(text)

    def calls(self, name):
        return [args for n, args in self.be.calls if n == name]

    def errors(self):
        return [w for w in self.warnings if "TypeError" in w or "ReferenceError" in w or "polish()" in w]

    def close(self):
        self.win.close()
        for o in self.eng.rootObjects():
            o.deleteLater()
        QTest.qWait(50)


def _until(pred, ms=3000):
    for _ in range(ms // 25):
        if pred():
            return True
        QTest.qWait(25)
    return pred()


@pytest.fixture
def ui(request):
    u = Ui(getattr(request, "param", "disconnected"))
    yield u
    assert not u.errors(), "QML errors:\n" + "\n".join(u.errors())
    u.close()


def test_connect_button_quick_connects(ui):
    ui.click("connectButton")
    assert ui.calls("quickConnect") == [()]


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_disconnect_button(ui):
    ui.click("connectButton")
    assert ui.calls("disconnect") == [()]


def test_search_filters_countries(ui):
    ui.type("searchField", "swi")
    assert ui.countries.visibleCount == 1
    assert ui.item("country_CH").isVisible()


def test_tabs_filter(ui):
    ui.click("tab_securecore")
    assert ui.countries.tab == "securecore" and ui.countries.visibleCount == 4
    ui.click("tab_all")
    assert ui.countries.visibleCount == 30


def test_country_row_connects(ui):
    ui.click("country_AR", dx=0.3)
    assert ui.calls("connectCountry") == [("AR",)]


def test_settings_toggle_saves(ui):
    ui.click("settingsWidget")
    assert ui.item("homePage").property("settingsOpen") is True
    QTest.qWait(400)
    ui.click("vpnAcceleratorToggle")
    assert ("vpnAccelerator", False) in ui.calls("setSetting")


def test_map_zoom_buttons(ui):
    m = ui.item("worldMap")
    z0 = m.property("zoom")
    ui.click("zoomIn")
    assert _until(lambda: m.property("zoom") > z0 * 1.4)
    ui.click("zoomOut")
    # wait for the animation to finish rather than a fixed delay (slow under load)
    assert _until(lambda: abs(m.property("zoom") - z0) / z0 < 0.05)


def test_layout_change_keeps_the_users_zoom(ui):
    m = ui.item("worldMap")
    z0 = m.property("zoom")
    ui.click("zoomIn")
    assert _until(lambda: m.property("zoom") > z0 * 1.4)
    z1 = m.property("zoom")
    m.setProperty("topInset", m.property("topInset") + 40)   # an overlay grew: queues a refocus
    QTest.qWait(1500)
    assert abs(m.property("zoom") - z1) / z1 < 0.02
    ui.click("zoomFit")
    assert m.property("userMoved") is False


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_profiles_page_connects(ui):
    ui.click("page_profiles")
    assert ui.item("homePage").property("sidebarPage") == "profiles"
    QTest.qWait(200)
    ui.click("profile_b2", dx=0.4)
    assert ui.calls("connectProfile") == [("b2",)]


@pytest.mark.parametrize("ui", ["login"], indirect=True)
def test_sign_in(ui):
    ui.type("userField", "ibra")
    ui.type("passField", "s3cret")
    ui.click("signInButton")
    assert ui.calls("login") == [("ibra", "s3cret")]


@pytest.mark.parametrize("ui", ["twofa"], indirect=True)
def test_two_factor_submits_after_six_digits(ui):
    ui.item("codeInput").forceActiveFocus()
    ui.keys("123456")
    assert ui.calls("submitTwoFactor") == [("123456",)]


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_no_qml_errors_while_resizing(ui):
    for w, h in [(566, 609), (900, 700), (1600, 1000)]:
        ui.win.setWidth(w)
        ui.win.setHeight(h)
        QTest.qWait(150)
    assert not ui.errors()


def test_expand_country_and_connect_city(ui):
    ui.type("searchField", "united s")       # bring it on screen, like a person would
    ui.click("country_US", dx=0.97)          # chevron at the right edge
    assert ui.be.cities.country == "US"
    QTest.qWait(250)
    ui.click("city_New York", dx=0.3)
    assert ui.calls("connectCity") == [("US", "New York")]


def test_recent_row_connects(ui):
    ui.click("recent_1", dx=0.3)
    assert ui.calls("connectRecent") == [(1,)]


def test_theme_switch(ui):
    ui.click("settingsWidget")
    QTest.qWait(400)
    flick = ui.item("settingsFlick")
    seg = ui.item("themeSeg_2")
    flick.setProperty("contentY", max(0, seg.mapToItem(flick.property("contentItem"), 0, 0).y() - 40))
    QTest.qWait(400)
    ui.click("themeSeg_2")
    assert ("theme", "light") in ui.calls("setAppSetting")


@pytest.mark.parametrize("ui", ["problem"], indirect=True)
def test_startup_problem_keeps_you_signed_in_and_retries(ui):
    assert ui.item("retryButton").isVisible()
    ui.click("retryButton")
    assert ui.calls("retryStartup") == [()]


@pytest.mark.parametrize("ui", ["othervpn"], indirect=True)
def test_other_vpn_warning_is_shown(ui):
    texts = []
    stack = [ui.win.contentItem()]
    while stack:
        it = stack.pop()
        t = it.property("text")
        if isinstance(t, str) and it.isVisible():
            texts.append(t)
        stack.extend(it.childItems())
    assert any("Windscribe is connected" in t for t in texts), texts[:20]


def test_failover_toggle_and_reset(ui):
    ui.click("settingsWidget")
    QTest.qWait(400)
    ui.click("failoverToggle")
    assert ui.calls("setAutoFailover") == [(False,)]


@pytest.mark.parametrize("ui", ["error"], indirect=True)
def test_error_offers_another_server_first(ui):
    assert ui.item("connectButton").property("text") == "Connect to another server"
    ui.click("connectButton")
    assert ui.calls("connectAnother") == [()]
    assert ui.calls("connectServer") == []           # never straight back to the failed server
    ui.click("retrySameButton")
    assert ui.calls("retrySame") == [()]


@pytest.mark.parametrize("ui", ["problem"], indirect=True)
def test_problem_screen_explains_and_counts_down(ui):
    assert "TimeoutError" not in ui.item("problemText").property("text")
    assert "automatically in" in ui.item("problemStatus").property("text")
    ui.click("copyProblemButton")
    assert len(ui.calls("copyText")) == 1
    ui.click("openLogsButton")
    assert ui.calls("openLogs") == [()]


@pytest.mark.parametrize("ui,title", [("connected", "Protected"), ("disconnected", "Unprotected"),
                                      ("error", "Unprotected")], indirect=["ui"])
def test_protection_state_is_the_headline(ui, title):
    hero = ui.item("statusHero")
    assert ui.item("statusTitle").property("text") == title
    assert hero.mapToScene(QPointF(0, 0)).y() < 80          # top of the screen, not under the map


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_activity_note_opens_the_timeline_then_settings(ui):
    note = ui.item("failoverNote")
    assert note.isVisible() and "Stealth on this network" in note.property("parts").toVariant()
    ui.click("failoverNote")
    QTest.qWait(300)
    assert ui.item("timelineSettings").isVisible()          # the timeline popup is open
    ui.click("timelineSettings")
    assert ui.item("homePage").property("settingsOpen") is True


def test_failover_note_hidden_while_disconnected(ui):
    assert not ui.item("failoverNote").isVisible()


# ── keyboard: everything on the home screen works without a mouse ──
def _press(ui, key, n=1):
    for _ in range(n):
        QTest.keyClick(ui.win, key)
        QTest.qWait(120)


def _focused(ui):
    return ui.win.property("activeFocusItem")


def test_keyboard_search_down_enter_connects(ui):
    ui.item("searchField").forceActiveFocus()
    ui.keys("arg")
    _press(ui, Qt.Key_Down)
    assert _focused(ui).objectName() == "country_AR"
    _press(ui, Qt.Key_Return)
    assert ui.calls("connectCountry") == [("AR",)]


def test_keyboard_walks_recents_then_countries_and_back_to_search(ui):
    ui.item("searchField").forceActiveFocus()
    _press(ui, Qt.Key_Down)
    assert _focused(ui).objectName() == "recent_0"
    _press(ui, Qt.Key_Down, 3)                     # 3 recents, then the first country
    assert _focused(ui).objectName() == "country_AR"
    _press(ui, Qt.Key_Up, 4)
    assert _focused(ui).objectName() == "searchField"


def test_keyboard_expands_cities_and_connects_one(ui):
    ui.item("searchField").forceActiveFocus()
    ui.keys("united s")
    _press(ui, Qt.Key_Down)
    assert _focused(ui).objectName() == "country_US"
    _press(ui, Qt.Key_Right)
    assert ui.be.cities.country == "US"
    QTest.qWait(250)
    _press(ui, Qt.Key_Down)
    assert _focused(ui).objectName().startswith("city_")
    _press(ui, Qt.Key_Return)
    assert len(ui.calls("connectCity")) == 1


def test_keyboard_scrolls_the_list_to_keep_focus_visible(ui):
    ui.item("searchField").forceActiveFocus()
    _press(ui, Qt.Key_Down, 20)
    row = _focused(ui)
    lv = ui.item("countryListView")
    y = row.mapToItem(lv, QPointF(0, 0)).y()
    assert row.objectName().startswith("country_") and 0 <= y and y + row.height() <= lv.height() + 1


def test_tab_reaches_the_connect_button(ui):
    ui.item("searchField").forceActiveFocus()
    for _ in range(80):
        _press(ui, Qt.Key_Tab)
        if _focused(ui).objectName() == "connectButton":
            break
    assert _focused(ui).objectName() == "connectButton"
    _press(ui, Qt.Key_Return)
    assert ui.calls("quickConnect") == [()]


def test_reduced_motion_stops_the_connecting_pulse():
    for motion, expected in ((1.0, True), (0.0, False)):
        u = Ui("connecting", motion=motion)
        try:
            pulse = [it for it in _all(u) if it.objectName() == "connectingPulse"]
            assert pulse and any(p.isVisible() for p in pulse) is expected
        finally:
            u.close()


def test_light_theme_loads_cleanly():
    u = Ui("connected", theme="light")
    try:
        QTest.qWait(300)
        assert not u.errors()
    finally:
        u.close()


def _all(u):
    out, stack = [], [u.win.contentItem()]
    while stack:
        it = stack.pop()
        out.append(it)
        stack.extend(it.childItems())
    return out


# ── layout ──
def test_settings_section_bar_tracks_and_jumps(ui):
    ui.click("settingsWidget")
    QTest.qWait(500)
    assert ui.item("section_0").property("on") is True           # top of the pane: Account
    ui.click("section_3")                                         # General
    QTest.qWait(500)
    assert ui.item("settingsFlick").property("contentY") > 0
    assert ui.item("section_3").property("on") is True


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_widgets_show_their_state(ui):
    w = ui.item("netshieldWidget")
    assert w.property("shortState") == "Ads & trackers" and w.property("on") is True


def test_narrow_rail_offers_recents_and_profiles():
    u = Ui("disconnected", size=(820, 700))
    try:
        assert u.item("sidebarRail").isVisible()
        u.click("railRecent_1")
        assert u.calls("connectRecent") == [(1,)]
        u.click("railProfiles")
        assert u.item("homePage").property("sidebarPage") == "profiles"
        assert u.item("homePage").property("sidebarExpanded") is True
    finally:
        u.close()


@pytest.mark.parametrize("size", [(820, 700), (1000, 700), (1280, 800), (1600, 900)])
def test_details_never_strand_one_item(size):
    for state in ("disconnected", "connected"):
        u = Ui(state, size=size)
        try:
            g = u.item("detailsGrid")
            n = sum(1 for c in g.childItems() if c.isVisible())
            cols = g.property("columns")
            assert n % cols != 1 or cols == 1, f"{state} {size}: {n} items in {cols} columns"
        finally:
            u.close()


# ── languages ──
def test_english_plurals_read_naturally():
    u = Ui("connected")
    try:
        texts = [it.property("text") for it in _all(u) if isinstance(it.property("text"), str)]
        assert "Countries (30)" in texts
        assert "2 apps" in texts and "1 apps" not in texts
        assert "3 unreachable servers skipped" in u.item("failoverNote").property("parts").toVariant()
    finally:
        u.close()


def test_arabic_mirrors_the_layout_but_not_the_map():
    u = Ui("connected", lang="ar")
    try:
        assert u.item("statusTitle").property("text") == "محمي"
        side = u.item("countryListView")
        x = side.mapToScene(QPointF(0, 0)).x()
        assert x > u.win.width() / 2, "sidebar should be on the right in Arabic"
        m = u.item("worldMap")
        assert m.property("leftInset") < m.property("rightInset")   # sidebar (wide) now on the right
        u.countries.setProperty("text", "سويسرا")       # bring the row on screen
        QTest.qWait(200)
        assert u.item("country_CH").property("title") == "سويسرا"
        assert not u.errors()
    finally:
        u.close()
        APP._tr.apply("en")


def test_arabic_search_finds_by_arabic_and_english_name():
    u = Ui("disconnected", lang="ar")
    try:
        u.countries.setProperty("text", "سويسرا")
        assert u.countries.visibleCount == 1
        u.countries.setProperty("text", "switz")
        assert u.countries.visibleCount == 1
    finally:
        u.close()
        APP._tr.apply("en")


def test_language_picker_offers_every_proton_language_and_saves_choice(ui):
    from proton_vpn_qt.i18n import PROTON_LANGUAGES
    ui.click("settingsWidget")
    QTest.qWait(400)
    box = ui.item("languageBox")
    assert box.property("count") == len(PROTON_LANGUAGES) + 1          # + "System"
    box.forceActiveFocus(Qt.TabFocusReason)
    QTest.qWait(100)
    _press(ui, Qt.Key_Down)                                             # System -> English
    assert ("language", "en") in ui.calls("setAppSetting")


@pytest.mark.parametrize("lang", __import__("proton_vpn_qt.i18n", fromlist=["CODES"]).CODES)
def test_every_language_loads_cleanly(lang):
    """Each language: QML loads with no errors, the headline is translated, RTL only for ar/fa."""
    from proton_vpn_qt.i18n import RTL
    u = Ui("connected", lang=lang)
    try:
        title = u.item("statusTitle").property("text")
        assert title and (lang == "en" or title != "Protected"), title
        side = u.item("countryListView").mapToScene(QPointF(0, 0)).x()
        assert (side > u.win.width() / 2) == (lang in RTL)
        assert not u.errors()
    finally:
        u.close()
        APP._tr.apply("en")


@pytest.mark.parametrize("ui", ["securecore"], indirect=True)
def test_secure_core_route_has_an_entry_hop(ui):
    assert ui.item("worldMap").property("route").toVariant().__len__() == 3     # home -> SE -> CH
    assert ui.item("routeHops").property("count") == 2


@pytest.mark.parametrize("ui", ["connected"], indirect=True)
def test_direct_route_is_one_hop_and_chart_has_a_scale(ui):
    assert ui.item("routeHops").property("count") == 1
    assert ui.item("chartPeak").property("text").startswith("Peak ")


@pytest.mark.parametrize("ui", ["degraded"], indirect=True)
def test_degraded_link_tints_the_route(ui):
    m = ui.item("worldMap")
    assert m.property("health") == "degraded"
    latest = ui.item("failoverNote").property("latest")
    latest = latest.toVariant() if hasattr(latest, "toVariant") else latest   # QJSValue on PySide 6.8
    assert "checking the tunnel" in latest["text"]
