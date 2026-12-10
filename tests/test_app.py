"""Unit tests for proton_vpn_qt.app: tray icon/menu/notifications, title-bar colours, main() wiring.

The tray icon class is replaced with a subclass that never registers with the desktop and
records notifications; main() runs against a recording backend (tools/preview.py DemoBackend)
with QApplication.exec patched, so nothing blocks, logs to disk or touches the real VPN.
"""
import os
import shutil
import signal
import subprocess
import sys
import types
import warnings
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from PySide6.QtCore import QObject, Qt, QTranslator, Signal  # noqa: E402
from PySide6.QtGui import QGuiApplication, QIcon  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

APP = QApplication.instance() or QApplication([])

from proton_vpn_qt import app as app_mod  # noqa: E402
from proton_vpn_qt import i18n  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from i18n import find_tool  # noqa: E402  (tools/i18n.py)
LRELEASE = find_tool("lrelease") or "lrelease"


class FakeTrayIcon(QSystemTrayIcon):
    """Never shows a real tray item; records notifications."""
    available = False

    def __init__(self, *a):
        super().__init__(*a)
        self.messages, self.shown = [], 0

    def show(self):
        self.shown += 1

    def showMessage(self, title, msg, icon, msecs):
        self.messages.append((title, msg, icon, msecs))

    @classmethod
    def isSystemTrayAvailable(cls):
        return cls.available


class FakeBackend(QObject):
    recentsChanged = Signal(); profilesChanged = Signal(); accountChanged = Signal()
    languageChanged = Signal(); connectionChanged = Signal(); phaseChanged = Signal()

    def __init__(self, state="disconnected", phase="ready"):
        super().__init__()
        self.connectionState, self.phase = state, phase
        self.calls = []
        self.recents, self.profiles = [], []
        self.notificationsEnabled = True
        self.userDisconnected = False
        self.connectionError = ""
        self.countryCode, self.serverName = "CH", "CH#4"

    def quickConnect(self):
        self.calls.append(("quickConnect",))

    def disconnect(self):  # noqa: A003 — mirrors the backend slot name
        self.calls.append(("disconnect",))

    def connectRecent(self, i):
        self.calls.append(("connectRecent", i))

    def connectProfile(self, pid):
        self.calls.append(("connectProfile", pid))

    def countryName(self, cc):
        return {"CH": "Switzerland", "DE": "Germany"}.get(cc, "")

    def set(self, state=None, phase=None):
        if state is not None:
            self.connectionState = state
        if phase is not None:
            self.phase = phase
            self.phaseChanged.emit()
        self.connectionChanged.emit()


class FakeWindow:
    def __init__(self, visible=False, active=False):
        self.visible, self.active, self.log = visible, active, []

    def show(self):
        self.log.append("show")
        self.visible = True

    def raise_(self):
        self.log.append("raise")

    def requestActivate(self):
        self.log.append("activate")

    def hide(self):
        self.log.append("hide")
        self.visible = False

    def isVisible(self):
        return self.visible

    def isActive(self):
        return self.active


@pytest.fixture(autouse=True)
def english(monkeypatch):
    """Make tr() return source strings even if an earlier test left a catalogue installed."""
    if hasattr(APP, "_tr"):
        APP._tr.apply("en")
    monkeypatch.setattr(app_mod, "QSystemTrayIcon", FakeTrayIcon)
    FakeTrayIcon.available = False
    yield


@pytest.fixture
def tray():
    be, win = FakeBackend(), FakeWindow()
    t = app_mod.Tray(be, win)
    yield t, be, win
    t.icon.setContextMenu(None)


def _visible_actions(menu):
    return [a.text() for a in menu.actions() if a.isVisible() and not a.isSeparator()]


def _is(icon_a: QIcon, icon_b: QIcon):
    return icon_a.cacheKey() == icon_b.cacheKey()


# ── construction / menu ──────────────────────────────────────────────────
def test_tray_builds_menu(tray):
    t, be, win = tray
    assert t.icon.shown == 1
    assert t.icon.contextMenu() is t.menu
    assert set(t.icons) == {"disconnected", "connected", "error"}
    assert all(not i.isNull() for i in t.icons.values())
    texts = [a.text() for a in t.menu.actions() if not a.isSeparator()]
    assert texts == ["Disconnected", "Quick connect", "Disconnect", "Recents", "Profiles",
                     "Show window", "Quit"]
    assert not t.status.isEnabled()
    assert _visible_actions(t.menu) == ["Disconnected", "Quick connect", "Show window", "Quit"]
    assert _is(t.icon.icon(), t.icons["disconnected"])
    assert t.icon.toolTip() == "ProtonVPN Qt — Disconnected"


def test_menu_actions_call_backend(tray):
    t, be, win = tray
    t.connect.trigger()
    t.disconnect.trigger()
    assert be.calls == [("quickConnect",), ("disconnect",)]
    t.show_action.trigger()
    assert win.log == ["show", "raise", "activate"]


# ── state → icon, status, actions ────────────────────────────────────────
@pytest.mark.parametrize("state, icon, status, connect_vis, disconnect_vis", [
    ("connected", "connected", "Connected · Switzerland CH#4", False, True),
    ("connecting", "disconnected", "Connecting…", False, True),
    ("disconnecting", "disconnected", "Disconnecting…", False, True),
    ("disconnected", "disconnected", "Disconnected", True, False),
    ("error", "error", "Connection error", True, False),
])
def test_update_per_state(tray, state, icon, status, connect_vis, disconnect_vis):
    t, be, _ = tray
    be.set(state)
    assert _is(t.icon.icon(), t.icons[icon])
    assert t.status.text() == status
    assert t.icon.toolTip() == f"ProtonVPN Qt — {status}"
    assert t.connect.isVisible() is connect_vis
    assert t.disconnect.isVisible() is disconnect_vis


@pytest.mark.parametrize("phase", ["login", "twofa", "problem", "starting"])
def test_no_connect_actions_until_ready(tray, phase):
    t, be, _ = tray
    for state in ("disconnected", "connected"):
        be.set(state, phase=phase)
        assert not t.connect.isVisible() and not t.disconnect.isVisible()


# ── recents / profiles submenus ──────────────────────────────────────────
def test_recents_and_profiles_menus(tray):
    t, be, _ = tray
    assert not t.recents_menu.menuAction().isVisible()
    assert not t.profiles_menu.menuAction().isVisible()
    be.recents = [{"title": f"Country {i}", "subtitle": "Fastest" if i % 2 else ""} for i in range(9)]
    be.recentsChanged.emit()
    acts = t.recents_menu.actions()
    assert [a.text() for a in acts] == ["Country 0", "Country 1 — Fastest", "Country 2",
                                        "Country 3 — Fastest", "Country 4", "Country 5 — Fastest"]
    assert t.recents_menu.menuAction().isVisible()
    acts[3].trigger()
    assert be.calls[-1] == ("connectRecent", 3)

    be.profiles = [{"id": "a1", "name": "Streaming"}, {"id": "b2", "name": "Work"}]
    be.profilesChanged.emit()
    pacts = t.profiles_menu.actions()
    assert [a.text() for a in pacts] == ["Streaming", "Work"]
    assert t.profiles_menu.menuAction().isVisible()
    pacts[1].trigger()
    assert be.calls[-1] == ("connectProfile", "b2")

    be.recentsChanged.emit()                     # refilling does not duplicate entries
    assert len(t.recents_menu.actions()) == 6


def test_submenus_hidden_when_not_ready(tray):
    t, be, _ = tray
    be.recents = [{"title": "Switzerland"}]
    be.profiles = [{"id": "x", "name": "P"}]
    be.phase = "login"
    be.accountChanged.emit()
    assert t.recents_menu.actions()[0].text() == "Switzerland"
    assert not t.recents_menu.menuAction().isVisible()
    assert not t.profiles_menu.menuAction().isVisible()
    be.phase = "ready"
    be.accountChanged.emit()
    assert t.recents_menu.menuAction().isVisible() and t.profiles_menu.menuAction().isVisible()


def test_profiles_emptied(tray):
    t, be, _ = tray
    be.profiles = [{"id": "x", "name": "P"}]
    be.profilesChanged.emit()
    be.profiles = []
    be.profilesChanged.emit()
    assert t.profiles_menu.actions() == [] and not t.profiles_menu.menuAction().isVisible()


# ── window toggling ──────────────────────────────────────────────────────
def test_click_shows_hidden_window(tray):
    t, _, win = tray
    t._activated(QSystemTrayIcon.Trigger)
    assert win.log == ["show", "raise", "activate"]


def test_click_hides_active_window(tray):
    t, _, win = tray
    win.visible = win.active = True
    t._activated(QSystemTrayIcon.Trigger)
    assert win.log == ["hide"]


def test_click_raises_visible_inactive_window(tray):
    t, _, win = tray
    win.visible, win.active = True, False
    t._activated(QSystemTrayIcon.Trigger)
    assert win.log == ["show", "raise", "activate"]


@pytest.mark.parametrize("reason", [QSystemTrayIcon.Context, QSystemTrayIcon.DoubleClick,
                                    QSystemTrayIcon.MiddleClick])
def test_other_activation_reasons_ignored(tray, reason):
    t, _, win = tray
    t._activated(reason)
    assert win.log == []


def test_activated_signal_is_connected(tray):
    t, _, win = tray
    t.icon.activated.emit(QSystemTrayIcon.Trigger)
    assert win.log[0] == "show"


# ── notifications ────────────────────────────────────────────────────────
def test_notify_connected(tray):
    t, be, _ = tray
    be.set("connecting")
    assert t.icon.messages == []
    be.set("connected")
    (title, msg, icon, ms), = t.icon.messages
    assert (title, msg, ms) == ("Protected", "Connected to Switzerland · CH#4", 4000)
    assert _is(icon, t.icons["connected"])
    be.set("connected")                          # same state again: nothing new
    assert len(t.icon.messages) == 1


def test_notify_connected_without_server_trims_separator(tray):
    t, be, _ = tray
    be.countryCode, be.serverName = "", ""
    be.set("connected")
    assert t.icon.messages[0][1] == "Connected to "


def test_notify_error_uses_backend_message(tray):
    t, be, _ = tray
    be.connectionError = "CH#4 stopped answering."
    be.set("error")
    title, msg, icon, ms = t.icon.messages[-1]
    assert (title, msg, ms) == ("Connection lost", "CH#4 stopped answering.", 8000)
    assert _is(icon, t.icons["error"])


def test_notify_error_default_message(tray):
    t, be, _ = tray
    be.set("error")
    assert t.icon.messages[-1][:2] == ("Connection lost", "The VPN connection dropped.")


@pytest.mark.parametrize("prev", ["connected", "connecting"])
def test_notify_unexpected_disconnect(tray, prev):
    t, be, _ = tray
    t._last_state = prev
    be.connectionState = prev
    be.set("disconnected")
    title, msg, icon, ms = t.icon.messages[-1]
    assert (title, msg, ms) == ("Unprotected", "The VPN disconnected.", 8000)
    assert _is(icon, t.icons["disconnected"])


def test_no_notify_when_user_disconnects(tray):
    t, be, _ = tray
    be.set("connected")
    be.userDisconnected = True
    be.set("disconnected")
    assert [m[0] for m in t.icon.messages] == ["Protected"]


def test_no_notify_disconnect_from_other_states(tray):
    t, be, _ = tray
    be.set("disconnecting")
    be.set("disconnected")
    be.set("error")
    be.set("disconnected")
    assert [m[0] for m in t.icon.messages] == ["Connection lost"]


def test_notifications_disabled_still_tracks_state(tray):
    t, be, _ = tray
    be.notificationsEnabled = False
    be.set("connected")
    assert t.icon.messages == [] and t._last_state == "connected"
    be.notificationsEnabled = True
    be.set("connected")
    assert t.icon.messages == []                 # state did not change since


# ── retranslate ──────────────────────────────────────────────────────────
@pytest.fixture
def german(tmp_path):
    if not find_tool("lrelease"):
        pytest.skip("lrelease not installed")
    pairs = {"Quick connect": "Schnell verbinden", "Disconnect": "Trennen", "Recents": "Zuletzt",
             "Profiles": "Profile", "Show window": "Fenster zeigen", "Quit": "Beenden",
             "Disconnected": "Getrennt"}
    msgs = "".join(f"<message><source>{s}</source><translation>{t}</translation></message>"
                   for s, t in pairs.items())
    ts = tmp_path / "t.ts"
    ts.write_text('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n<TS version="2.1" language="de">'
                  f"<context><name></name>{msgs}</context></TS>\n")
    subprocess.run([LRELEASE, "-silent", str(ts), "-qm", str(tmp_path / "t.qm")], check=True, timeout=30)
    t = QTranslator()
    assert t.load(str(tmp_path / "t.qm"))
    direction = APP.layoutDirection()
    APP.installTranslator(t)
    yield t
    APP.removeTranslator(t)
    APP.setLayoutDirection(direction)


def test_retranslate_on_language_change(tray, german):
    t, be, _ = tray
    APP.setLayoutDirection(Qt.RightToLeft)
    be.languageChanged.emit()
    assert [a.text() for a in t.menu.actions() if not a.isSeparator()] == [
        "Getrennt", "Schnell verbinden", "Trennen", "Zuletzt", "Profile", "Fenster zeigen", "Beenden"]
    assert t.menu.layoutDirection() == Qt.RightToLeft
    assert t.icon.toolTip() == "ProtonVPN Qt — Getrennt"
    APP.setLayoutDirection(Qt.LeftToRight)
    APP.removeTranslator(german)
    t.retranslate()
    assert t.connect.text() == "Quick connect" and t.menu.layoutDirection() == Qt.LeftToRight


# ── apply_titlebar_colors ────────────────────────────────────────────────
class _App:
    def __init__(self, scheme=Qt.ColorScheme.Dark):
        self.props = {}
        self._scheme = scheme

    def styleHints(self):
        return types.SimpleNamespace(colorScheme=lambda: self._scheme)

    def setProperty(self, k, v):
        self.props[k] = v


@pytest.mark.parametrize("mode, scheme, file", [
    ("light", Qt.ColorScheme.Dark, "ProtonVPN-Light.colors"),
    ("dark", Qt.ColorScheme.Light, "ProtonVPN-Dark.colors"),
    ("system", Qt.ColorScheme.Light, "ProtonVPN-Light.colors"),
    ("system", Qt.ColorScheme.Dark, "ProtonVPN-Dark.colors"),
    ("system", Qt.ColorScheme.Unknown, "ProtonVPN-Dark.colors"),
    ("bogus", Qt.ColorScheme.Light, "ProtonVPN-Dark.colors"),
])
def test_apply_titlebar_colors(mode, scheme, file):
    a = _App(scheme)
    app_mod.apply_titlebar_colors(a, mode)
    path = Path(a.props["KDE_COLOR_SCHEME_PATH"])
    assert path.name == file and path.exists()
    assert path.parent == app_mod.HERE / "assets" / "colorschemes"


# ── main() ───────────────────────────────────────────────────────────────
def _main_backend_cls():
    """Built lazily so DemoBackend (tools/preview.py) is only imported for main() tests."""
    from preview import DemoBackend

    class B(DemoBackend):
        languageRequested = Signal(str)
        instances = []

        def __init__(self):
            super().__init__("disconnected")
            self._lang = "en"
            self.ui_langs, self.shut = [], 0
            B.instances.append(self)

        def set_ui_language(self, lang):
            self.ui_langs.append(lang)

        def shutdown(self):
            self.shut += 1
    return B


@pytest.fixture
def main_env(monkeypatch, tmp_path):
    import proton_vpn_qt.backend as backend_mod
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))     # never touch the live app's window-state file
    B = _main_backend_cls()
    monkeypatch.setattr(backend_mod, "VpnBackend", B)
    log_calls, sigs = [], []
    monkeypatch.setattr(app_mod, "logging", types.SimpleNamespace(config=lambda **kw: log_calls.append(kw)))
    monkeypatch.setattr(app_mod, "signal", types.SimpleNamespace(
        SIGINT=signal.SIGINT, signal=lambda s, h: sigs.append((s, h))))
    monkeypatch.setattr(app_mod, "QApplication", _AppShim)
    monkeypatch.setenv("PROTON_VPN_QT_MOTION", "0.5")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["proton-vpn-qt"])

    created = []

    class T(i18n.Translations):
        def __init__(self, app):
            super().__init__(app)
            created.append(self)
    monkeypatch.setattr(app_mod, "Translations", T)

    saved = (APP.applicationName(), APP.organizationName(), APP.desktopFileName(),
             APP.quitOnLastWindowClosed(), APP.layoutDirection(), APP.property("KDE_COLOR_SCHEME_PATH"))
    env = types.SimpleNamespace(B=B, log=log_calls, sigs=sigs, exec=lambda: 0, seen={})

    def fake_exec():
        env.seen["windows"] = [w for w in QGuiApplication.topLevelWindows()
                               if w.isVisible() and w.title() == "ProtonVPN Qt" and w not in before]
        return env.exec()
    before = set(w for w in QGuiApplication.topLevelWindows() if w.isVisible())
    APP.exec = fake_exec
    yield env
    del APP.exec
    for tr in created:
        if tr._translator is not None:
            APP.removeTranslator(tr._translator)
    for b in B.instances:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)   # not connected when QML failed
            try:
                APP.aboutToQuit.disconnect(b.shutdown)
            except (RuntimeError, TypeError):
                pass
    APP.setApplicationName(saved[0])
    APP.setOrganizationName(saved[1])
    APP.setDesktopFileName(saved[2])
    APP.setQuitOnLastWindowClosed(saved[3])
    APP.setLayoutDirection(saved[4])
    APP.setProperty("KDE_COLOR_SCHEME_PATH", saved[5])
    APP.processEvents()


class _AppShim:
    """QApplication(argv) inside main() returns the test session's application."""

    def __new__(cls, argv):
        return APP

    quit = staticmethod(QApplication.quit)
    layoutDirection = staticmethod(QApplication.layoutDirection)


def test_main_starts_and_shuts_down(main_env):
    main_env.exec = lambda: 7
    assert app_mod.main() == 7
    be = main_env.B.instances[-1]
    assert main_env.log == [{"filename": "proton-vpn-qt"}]
    assert APP.applicationName() == "ProtonVPN Qt"
    assert APP.organizationName() == app_mod.APP_ID and APP.desktopFileName() == app_mod.APP_ID
    assert APP.quitOnLastWindowClosed() is True                 # no tray → closing quits
    assert be.ui_langs == ["en"]
    assert APP.property("KDE_COLOR_SCHEME_PATH").endswith("ProtonVPN-Dark.colors")
    assert len(main_env.seen["windows"]) == 1                   # shown (no tray to hide in)
    assert [s for s, _ in main_env.sigs] == [signal.SIGINT]
    assert os.environ["QT_QUICK_CONTROLS_STYLE"]
    APP.aboutToQuit.emit()
    assert be.shut == 1


def test_main_wires_language_and_theme_changes(main_env):
    seen = {}

    def exec_():
        be = main_env.B.instances[-1]
        be.languageRequested.emit("ar")
        seen["rtl"] = APP.layoutDirection()
        be._theme = "light"
        be.appSettingsChanged.emit()
        seen["scheme"] = APP.property("KDE_COLOR_SCHEME_PATH")
        be.languageRequested.emit("en")
        return 0
    main_env.exec = exec_
    assert app_mod.main() == 0
    be = main_env.B.instances[-1]
    assert be.ui_langs == ["en", "ar", "en"]
    assert seen["rtl"] == Qt.RightToLeft
    assert seen["scheme"].endswith("ProtonVPN-Light.colors")
    assert APP.layoutDirection() == Qt.LeftToRight


def test_main_with_tray_starts_minimized(main_env, monkeypatch):
    FakeTrayIcon.available = True
    monkeypatch.setattr(sys, "argv", ["proton-vpn-qt", "--start-minimized"])
    trays = []
    real_tray = app_mod.Tray

    def make_tray(backend, window):
        t = real_tray(backend, window)
        trays.append(t)
        return t
    monkeypatch.setattr(app_mod, "Tray", make_tray)
    assert app_mod.main() == 0
    assert len(trays) == 1 and trays[0].icon.shown == 1
    assert APP.quitOnLastWindowClosed() is False                # tray keeps the app alive
    assert main_env.seen["windows"] == []                       # window stays hidden


def test_main_with_tray_not_minimized_shows_window(main_env):
    FakeTrayIcon.available = True
    assert app_mod.main() == 0
    assert len(main_env.seen["windows"]) == 1


def test_main_returns_1_when_qml_fails(main_env, monkeypatch):
    from PySide6.QtQml import QQmlApplicationEngine

    class BrokenEngine(QQmlApplicationEngine):
        def load(self, url):
            self.loaded = url
    monkeypatch.setattr(app_mod, "QQmlApplicationEngine", BrokenEngine)
    assert app_mod.main() == 1
    assert "windows" not in main_env.seen                       # never reached exec()


def test_entry_point_loads_proton_before_pyside():
    """PySide's import hook reads every later module's source: Proton's lazy imports must come first."""
    src = (Path(__file__).resolve().parents[1] / "src/proton_vpn_qt/__main__.py").read_text()
    assert src.index("is_user_logged_in()") < src.index("from .app import main")
    assert "PySide6" not in src.split("from .app import main")[0]


def test_main_records_window_visibility_and_the_quit_for_the_crash_guard(main_env):
    from proton_vpn_qt.guard import QUIT, window_state_file
    assert app_mod.main() == 0
    assert window_state_file().read_text() == QUIT      # a crash while closing is not restarted


def test_second_launch_shows_the_running_window_instead(main_env):
    from proton_vpn_qt import guard
    held = guard.claim_single_instance()                 # the copy that is already running
    try:
        assert app_mod.main() == 0
        assert "windows" not in main_env.seen            # never built a window of its own
        assert guard.runtime_file("show").exists()       # asked the running copy to show itself
    finally:
        os.close(held)
    assert app_mod.main() == 0 and "windows" in main_env.seen   # the lock is free again


def test_show_request_brings_the_window_up(main_env, monkeypatch):
    from proton_vpn_qt import guard
    FakeTrayIcon.available = True
    monkeypatch.setattr(sys, "argv", ["proton-vpn-qt", "--start-minimized"])

    def exec_():
        guard.runtime_file("show").write_text("1")       # what a second launch does
        QTest.qWait(300)
        main_env.seen["shown"] = [w for w in QGuiApplication.topLevelWindows()
                                  if w.isVisible() and w.title() == "ProtonVPN Qt"]
        return 0
    main_env.exec = exec_
    assert app_mod.main() == 0
    assert len(main_env.seen["shown"]) == 1
