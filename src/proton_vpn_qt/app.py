"""Application entry point: QML engine, tray icon, single window."""
from __future__ import annotations

import json
import os
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QMetaObject, QObject, QUrl, Qt
from PySide6.QtGui import QAction, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from proton.vpn import logging

from .i18n import Translations, tr

HERE = Path(__file__).resolve().parent
APP_ID = "proton-vpn-qt"
APP_NAME = "ProtonVPN Qt"     # unofficial client: not Proton's product name


class Tray:
    """System tray icon (StatusNotifierItem on KDE) mirroring the connection state."""

    def __init__(self, backend, window):
        self.backend, self.window = backend, window
        self.icons = {k: QIcon(str(HERE / "assets" / "icons" / f"tray-{k}.svg"))
                      for k in ("disconnected", "connected", "error")}
        self.icon = QSystemTrayIcon(self.icons["disconnected"])
        self.icon.setToolTip(APP_NAME)
        menu = QMenu()
        self.status = menu.addAction("")
        self.status.setEnabled(False)
        menu.addSeparator()
        self.connect = menu.addAction("", backend.quickConnect)
        self.disconnect = menu.addAction("", backend.disconnect)
        self.recents_menu = menu.addMenu("")
        self.profiles_menu = menu.addMenu("")
        backend.recentsChanged.connect(self._fill_menus)
        backend.profilesChanged.connect(self._fill_menus)
        backend.accountChanged.connect(self._fill_menus)
        backend.languageChanged.connect(self.retranslate)
        menu.addSeparator()
        self.show_action = menu.addAction("", self.show)
        self.quit_action = menu.addAction("", QApplication.quit)
        self.retranslate()
        self.menu = menu
        self.icon.setContextMenu(menu)
        self.icon.activated.connect(self._activated)
        backend.connectionChanged.connect(self.update)
        backend.phaseChanged.connect(self.update)
        self._last_state = backend.connectionState
        backend.connectionChanged.connect(self._notify)
        self._fill_menus()
        self.update()
        self.icon.show()

    def retranslate(self):
        self.connect.setText(tr("Quick connect"))
        self.disconnect.setText(tr("Disconnect"))
        self.recents_menu.setTitle(tr("Recents"))
        self.profiles_menu.setTitle(tr("Profiles"))
        self.show_action.setText(tr("Show window"))
        self.quit_action.setText(tr("Quit"))
        if hasattr(self, "menu"):              # first call happens while the menu is being built
            self.menu.setLayoutDirection(QApplication.layoutDirection())
            self.update()

    def _fill_menus(self):
        b = self.backend
        self.recents_menu.clear()
        for i, r in enumerate(b.recents[:6]):
            label = r["title"] + (f" — {r['subtitle']}" if r.get("subtitle") else "")
            self.recents_menu.addAction(label, lambda i=i: b.connectRecent(i))
        self.recents_menu.menuAction().setVisible(bool(b.recents) and b.phase == "ready")
        self.profiles_menu.clear()
        for p in b.profiles:
            self.profiles_menu.addAction(p["name"], lambda pid=p["id"]: b.connectProfile(pid))
        self.profiles_menu.menuAction().setVisible(bool(b.profiles) and b.phase == "ready")

    def show(self):
        self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def _activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.window.isVisible() and self.window.isActive():
                self.window.hide()
            else:
                self.show()

    def _notify(self):
        """Desktop notifications for state changes that matter (like the Windows app)."""
        b = self.backend
        st, prev = b.connectionState, self._last_state
        if st == prev:
            return
        self._last_state = st
        if not b.notificationsEnabled:
            return
        where = f"{b.countryName(b.countryCode)} · {b.serverName}".strip(" ·")
        if st == "connected":
            self.icon.showMessage(tr("Protected"), tr("Connected to {where}").format(where=where),
                                  self.icons["connected"], 4000)
        elif st == "error":
            self.icon.showMessage(tr("Connection lost"), b.connectionError or tr("The VPN connection dropped."),
                                  self.icons["error"], 8000)
        elif st == "disconnected" and prev in ("connected", "connecting") and not b.userDisconnected:
            self.icon.showMessage(tr("Unprotected"), tr("The VPN disconnected."), self.icons["disconnected"], 8000)

    def update(self):
        b = self.backend
        st = b.connectionState
        ready = b.phase == "ready"
        key = "connected" if st == "connected" else "error" if st == "error" else "disconnected"
        self.icon.setIcon(self.icons[key])
        if st == "connected":
            text = tr("Connected · {country} {server}").format(country=b.countryName(b.countryCode),
                                                                server=b.serverName)
        elif st == "connecting":
            text = tr("Connecting…")
        elif st == "disconnecting":
            text = tr("Disconnecting…")
        else:
            text = tr("Disconnected") if st != "error" else tr("Connection error")
        self.status.setText(text)
        self.icon.setToolTip(f"{APP_NAME} — {text}")
        self.connect.setVisible(ready and st in ("disconnected", "error"))
        self.disconnect.setVisible(ready and st not in ("disconnected", "error"))


def apply_titlebar_colors(app, mode: str):
    """Give KDE's title bar the app's own background (seamless top bar, native shadows/snapping).

    plasma-integration forwards KDE_COLOR_SCHEME_PATH to KWin's server-decoration palette.
    """
    if mode == "system":
        light = app.styleHints().colorScheme() == Qt.ColorScheme.Light
    else:
        light = mode == "light"
    path = HERE / "assets" / "colorschemes" / ("ProtonVPN-Light.colors" if light else "ProtonVPN-Dark.colors")
    app.setProperty("KDE_COLOR_SCHEME_PATH", str(path))


_retired: list = []      # finished UIs, kept until the process exits (see the end of _run)


def stop_animations(root: QObject):
    """Stop every QML animation and timer under root, so the animation timer never writes to an
    item after the window is gone."""
    for obj in [root, *root.findChildren(QObject)]:
        try:
            mo = obj.metaObject()
            if mo.indexOfProperty("running") >= 0 and mo.indexOfMethod("stop()") >= 0:
                QMetaObject.invokeMethod(obj, "stop")
        except RuntimeError:        # already deleted (a Loader or delegate went with an earlier stop)
            pass


def main() -> int:
    from .guard import claim_single_instance, runtime_file
    lock = claim_single_instance()
    if lock is None:
        print("ProtonVPN Qt is already running: showing its window.", file=sys.stderr)
        return 0
    try:
        return _run(runtime_file("show"))
    finally:
        os.close(lock)


def _run(show_request) -> int:
    logging.config(filename="proton-vpn-qt")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(HERE / "assets" / "icons" / "app.svg")))
    app.setQuitOnLastWindowClosed(not QSystemTrayIcon.isSystemTrayAvailable())

    from .backend import VpnBackend
    from .models import CountryFilter

    backend = VpnBackend()
    translations = Translations(app)
    backend.set_ui_language(translations.apply(backend.language))
    countries = CountryFilter(backend.countries)
    apply_titlebar_colors(app, backend.themeMode)
    backend.appSettingsChanged.connect(lambda: apply_titlebar_colors(app, backend.themeMode))
    app.styleHints().colorSchemeChanged.connect(lambda *_: apply_titlebar_colors(app, backend.themeMode))

    from .splittunnel import ThemeIconProvider

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(HERE / "qml"))
    engine.addImageProvider("themeicon", ThemeIconProvider())
    ctx = engine.rootContext()
    ctx.setContextProperty("vpn", backend)
    ctx.setContextProperty("countryList", countries)
    ctx.setContextProperty("cityList", backend.cities)
    ctx.setContextProperty("assetsUrl", QUrl.fromLocalFile(str(HERE / "assets")).toString())
    ctx.setContextProperty("iconPaths", json.loads((HERE / "assets/icons/paths.json").read_text()))
    ctx.setContextProperty("mapMeta", json.loads((HERE / "assets/map/meta.json").read_text()))
    ctx.setContextProperty("mapTiles", json.loads((HERE / "assets/map/tiles/index.json").read_text()))
    ctx.setContextProperty("trayAvailable", QSystemTrayIcon.isSystemTrayAvailable())
    from .extras import motion_scale
    ctx.setContextProperty("motionScale", motion_scale())
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]

    def change_language(choice: str):
        backend.set_ui_language(translations.apply(choice))
        engine.retranslate()
    backend.languageRequested.connect(change_language)

    from .guard import QUIT, window_state_file
    state_file = window_state_file()

    def note_window(shown):     # read by the crash guard to restart the window as it was
        try:
            state_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            state_file.write_text(shown if isinstance(shown, str) else "1" if shown else "0")
        except OSError:
            pass
    window.visibleChanged.connect(note_window)
    note_window(False)

    tray = Tray(backend, window) if QSystemTrayIcon.isSystemTrayAvailable() else None

    def bring_up(_path=None):        # a second launch asked for the window (claim_single_instance)
        window.show()
        window.raise_()
        window.requestActivate()
        if str(show_request) not in watcher.files():
            watcher.addPath(str(show_request))
    show_request.write_text("")
    watcher = QFileSystemWatcher([str(show_request)])
    watcher.fileChanged.connect(bring_up)
    minimized = "--start-minimized" in sys.argv or backend.startMinimized
    if not minimized or tray is None:
        window.show()

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    app.aboutToQuit.connect(backend.shutdown)
    code = app.exec()
    window.visibleChanged.disconnect(note_window)
    note_window(QUIT)           # a crash while tearing down is no reason for the guard to restart
    # Never destroy the QML tree here: on Qt 6.8 (Debian 13) its animations kept writing to items
    # being destroyed, whichever way it was deleted. Hide it, stop its animations, and keep it
    # (and the backend its bindings read) alive; __main__ ends the process without a teardown.
    watcher.fileChanged.disconnect(bring_up)
    window.hide()
    for obj in engine.rootObjects():
        stop_animations(obj)
    _retired.append((engine, backend, tray, watcher, countries, translations))
    return code


if __name__ == "__main__":
    sys.exit(main())
