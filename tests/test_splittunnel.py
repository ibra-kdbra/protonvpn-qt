"""Unit tests for proton_vpn_qt.splittunnel: app discovery, theme icons, daemon start, attach.

Gio, dbus_next and Proton's SplitTunneling client are replaced with fakes: no D-Bus traffic,
no reading of the real desktop-file database.
"""
import asyncio
import os
import sys
import types
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtQuick import QQuickImageProvider  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from proton_vpn_qt import splittunnel as st  # noqa: E402

TRAY_SVG = ROOT / "src/proton_vpn_qt/assets/icons/tray-connected.svg"


# ── fake Gio ─────────────────────────────────────────────────────────────
class ThemedIcon:
    def __init__(self, *names):
        self._names = list(names)

    def get_names(self):
        return self._names


class FileIcon:
    def __init__(self, path):
        self._path = path

    def get_file(self):
        return types.SimpleNamespace(get_path=lambda: self._path)


class FakeApp:
    def __init__(self, name="App", cmd=None, exe=None, icon=None, show=True, id_="app.desktop",
                 raises=False):
        self.name, self.cmd, self.exe, self.icon = name, cmd, exe, icon
        self.show, self.id, self.raises = show, id_, raises

    def get_commandline(self):
        if self.raises:
            raise RuntimeError("broken desktop file")
        return self.cmd

    def get_executable(self):
        return self.exe

    def get_icon(self):
        return self.icon

    def should_show(self):
        return self.show

    def get_id(self):
        return self.id

    def get_display_name(self):
        return self.name


@pytest.fixture
def fake_gio(monkeypatch):
    apps = []
    gio = types.SimpleNamespace(ThemedIcon=ThemedIcon, FileIcon=FileIcon,
                                AppInfo=types.SimpleNamespace(get_all=lambda: list(apps)))
    repo = types.ModuleType("gi.repository")
    repo.Gio = gio
    gi = types.ModuleType("gi")
    gi.require_version = lambda name, ver: None
    gi.repository = repo
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repo)
    return apps


# ── _executable ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("cmd, want", [
    ("flatpak run --branch=stable org.mozilla.firefox @@u %u @@", "flatpak run --branch=stable org.mozilla.firefox"),
    ("/usr/bin/flatpak run org.telegram.desktop", "/usr/bin/flatpak run org.telegram.desktop"),
    ("/snap/bin/firefox %u", "/snap/firefox/"),
    ("/snap/bin/code-insiders --new-window", "/snap/code-insiders/"),
    ("/snap/bin/", None),
])
def test_executable_flatpak_and_snap(cmd, want):
    assert st._executable(FakeApp(cmd=cmd, exe="/should/not/be/used")) == want


def test_executable_absolute_path_kept():
    assert st._executable(FakeApp(cmd="/usr/bin/foo --x", exe="/usr/bin/foo --x")) == "/usr/bin/foo --x"


def test_executable_bare_name_resolved_on_path(monkeypatch):
    monkeypatch.setattr(st.shutil, "which", lambda name: {"firefox": "/usr/bin/firefox"}.get(name))
    assert st._executable(FakeApp(cmd="firefox %u", exe="firefox")) == "/usr/bin/firefox"
    assert st._executable(FakeApp(cmd="ghost", exe="ghost")) is None


@pytest.mark.parametrize("exe", [None, ""])
def test_executable_missing(exe):
    assert st._executable(FakeApp(cmd=None, exe=exe)) is None


# ── _icon ────────────────────────────────────────────────────────────────
def test_icon_kinds(fake_gio):
    assert st._icon(FakeApp(icon=ThemedIcon("firefox", "web-browser"))) == "firefox"
    assert st._icon(FakeApp(icon=ThemedIcon())) == ""
    assert st._icon(FakeApp(icon=FileIcon("/opt/app/icon.png"))) == "/opt/app/icon.png"
    assert st._icon(FakeApp(icon=FileIcon(None))) == ""
    assert st._icon(FakeApp(icon=None)) == ""
    assert st._icon(FakeApp(icon=object())) == ""


def test_icon_with_real_gio():
    gi = pytest.importorskip("gi")
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    assert st._icon(FakeApp(icon=Gio.ThemedIcon.new("firefox"))) == "firefox"
    assert st._icon(FakeApp(icon=Gio.FileIcon.new(Gio.File.new_for_path("/tmp/x.png")))) == "/tmp/x.png"


# ── installed_apps ───────────────────────────────────────────────────────
def test_installed_apps_filters_dedupes_and_sorts(fake_gio, monkeypatch):
    monkeypatch.setattr(st.shutil, "which", lambda name: f"/usr/bin/{name}" if name != "ghost" else None)
    fake_gio.extend([
        FakeApp("zed", cmd="/usr/bin/zed", exe="/usr/bin/zed", icon=ThemedIcon("zed")),
        FakeApp("Hidden", cmd="/usr/bin/hidden", exe="/usr/bin/hidden", show=False),
        FakeApp("Proton VPN", cmd="proton-vpn-qt", exe="proton-vpn-qt", id_="proton-vpn-qt.desktop"),
        FakeApp("Proton GTK", cmd="protonvpn-app", exe="protonvpn-app", id_="proton.vpn.app.gtk.desktop"),
        FakeApp("Broken", raises=True),
        FakeApp("Ghost", cmd="ghost", exe="ghost"),
        FakeApp("Alacritty", cmd="alacritty", exe="alacritty", icon=FileIcon("/i/a.svg")),
        FakeApp("Zed (dup)", cmd="/usr/bin/zed --new", exe="/usr/bin/zed"),
        FakeApp("firefox", cmd="/snap/bin/firefox %u", exe="firefox"),
    ])
    apps = st.installed_apps()
    assert apps == [
        {"name": "Alacritty", "path": "/usr/bin/alacritty", "icon": "/i/a.svg"},
        {"name": "firefox", "path": "/snap/firefox/", "icon": ""},
        {"name": "zed", "path": "/usr/bin/zed", "icon": "zed"},
    ]


def test_installed_apps_empty(fake_gio):
    assert st.installed_apps() == []


# ── app_label ────────────────────────────────────────────────────────────
APPS = [{"name": "Firefox", "path": "/usr/bin/firefox", "icon": "firefox"}]


def test_app_label_known():
    assert st.app_label("/usr/bin/firefox", APPS) is APPS[0]


@pytest.mark.parametrize("path, name", [("/opt/tool/bin/tool", "tool"), ("/snap/vlc/", "vlc"),
                                        ("flatpak run org.x.Y", "flatpak run org.x.Y"), ("/", "/")])
def test_app_label_unknown(path, name):
    assert st.app_label(path, APPS) == {"name": name, "path": path, "icon": ""}


# ── ThemeIconProvider ────────────────────────────────────────────────────
def test_provider_sets_theme_fallbacks(monkeypatch):
    before = QIcon.themeName(), QIcon.fallbackThemeName()
    try:
        QIcon.setThemeName("")
        p = st.ThemeIconProvider()
        assert isinstance(p, QQuickImageProvider)
        assert p.imageType() == QQuickImageProvider.ImageType.Pixmap
        assert QIcon.themeName() == "breeze"
        assert QIcon.fallbackThemeName() == "hicolor"
        QIcon.setThemeName("Adwaita")
        st.ThemeIconProvider()
        assert QIcon.themeName() == "Adwaita"            # an existing theme is kept
    finally:
        QIcon.setThemeName(before[0])
        QIcon.setFallbackThemeName(before[1])


def test_provider_absolute_file():
    p = st.ThemeIconProvider()
    size = QSize()
    pm = p.requestPixmap(str(TRAY_SVG), size, QSize(48, 40))
    assert not pm.isNull()
    assert max(pm.width(), pm.height()) == 48
    assert (size.width(), size.height()) == (pm.width(), pm.height())
    img = pm.toImage()
    assert any(img.pixelColor(x, y).alpha() for x in range(0, img.width(), 2)
               for y in range(0, img.height(), 2))                 # the SVG was actually drawn


def test_provider_minimum_side_and_no_size():
    p = st.ThemeIconProvider()
    pm = p.requestPixmap(str(TRAY_SVG), None, QSize(-1, -1))
    assert max(pm.width(), pm.height()) == 32


class _NullTheme(QIcon):
    calls = []

    @staticmethod
    def fromTheme(name, fallback=None):
        _NullTheme.calls.append(name)
        return QIcon()


def test_provider_missing_icon_gives_transparent_pixmap(monkeypatch):
    _NullTheme.calls.clear()
    monkeypatch.setattr(st, "QIcon", _NullTheme)
    p = st.ThemeIconProvider()
    size = QSize()
    pm = p.requestPixmap("no-such-icon-xyz", size, QSize(16, 16))
    assert (pm.width(), pm.height()) == (32, 32) and (size.width(), size.height()) == (32, 32)
    assert pm.toImage().pixelColor(5, 5).alpha() == 0
    assert "no-such-icon-xyz" in _NullTheme.calls


def test_provider_empty_id_and_missing_absolute_path(monkeypatch):
    _NullTheme.calls.clear()
    monkeypatch.setattr(st, "QIcon", _NullTheme)
    p = st.ThemeIconProvider()
    p.requestPixmap("", None, QSize(64, 64))
    p.requestPixmap("/does/not/exist.png", None, QSize(64, 64))
    assert _NullTheme.calls.count("application-x-executable") >= 2
    assert "/does/not/exist.png" in _NullTheme.calls             # treated as a theme name


# ── start_daemon (fake dbus_next) ────────────────────────────────────────
class _Bus:
    def __init__(self, log, reply_type="METHOD_RETURN", fail=False):
        self.log, self.reply_type, self.fail = log, reply_type, fail

    async def connect(self):
        self.log.append("connect")
        return self

    async def call(self, msg):
        self.log.append(("call", msg))
        if self.fail:
            raise RuntimeError("bus gone")
        return types.SimpleNamespace(message_type=self.reply_type)

    def disconnect(self):
        self.log.append("disconnect")


@pytest.fixture
def fake_dbus(monkeypatch):
    log, cfg = [], {"reply_type": "METHOD_RETURN", "fail": False}
    mod = types.ModuleType("dbus_next")
    mod.BusType = types.SimpleNamespace(SYSTEM="SYSTEM", SESSION="SESSION")
    mod.MessageType = types.SimpleNamespace(ERROR="ERROR", METHOD_RETURN="METHOD_RETURN")
    mod.Message = lambda **kw: kw
    aio = types.ModuleType("dbus_next.aio")

    def MessageBus(bus_type):
        log.append(("bus", bus_type))
        return _Bus(log, **cfg)
    aio.MessageBus = MessageBus
    mod.aio = aio
    monkeypatch.setitem(sys.modules, "dbus_next", mod)
    monkeypatch.setitem(sys.modules, "dbus_next.aio", aio)
    return log, cfg


def test_start_daemon_success(fake_dbus):
    log, _ = fake_dbus
    assert asyncio.run(st.start_daemon()) is True
    assert log[0] == ("bus", "SYSTEM") and log[1] == "connect" and log[-1] == "disconnect"
    msg = log[2][1]
    assert msg == {"destination": "org.freedesktop.DBus", "path": "/org/freedesktop/DBus",
                   "interface": "org.freedesktop.DBus", "member": "StartServiceByName",
                   "signature": "su", "body": [st.SPLIT_TUNNELING_BUS_NAME, 0]}


def test_start_daemon_error_reply(fake_dbus):
    log, cfg = fake_dbus
    cfg["reply_type"] = "ERROR"
    assert asyncio.run(st.start_daemon()) is False
    assert log[-1] == "disconnect"


def test_start_daemon_disconnects_on_exception(fake_dbus):
    log, cfg = fake_dbus
    cfg["fail"] = True
    with pytest.raises(RuntimeError):
        asyncio.run(st.start_daemon())
    assert log[-1] == "disconnect"


# ── attach_to_connector ──────────────────────────────────────────────────
@pytest.fixture
def fake_st(monkeypatch):
    from proton.vpn.split_tunneling.interface import SplitTunneling
    results, sleeps, uids = [], [], []

    async def get(uid):
        uids.append(uid)
        r = results.pop(0) if results else None
        if isinstance(r, Exception):
            raise r
        return r

    async def sleep(s):
        sleeps.append(s)
    monkeypatch.setattr(SplitTunneling, "get", staticmethod(get))
    monkeypatch.setattr(st, "asyncio", types.SimpleNamespace(sleep=sleep))
    return results, sleeps, uids


def test_attach_after_retries(fake_st):
    results, sleeps, uids = fake_st
    client = object()
    results.extend([RuntimeError("daemon not up"), None, client])
    connector = types.SimpleNamespace(_split_tunneling=None)
    assert asyncio.run(st.attach_to_connector(connector)) is True
    assert connector._split_tunneling is client
    assert sleeps == [0.25, 0.25]
    assert uids == [os.getuid()] * 3


def test_attach_gives_up(fake_st):
    _, sleeps, uids = fake_st
    connector = types.SimpleNamespace(_split_tunneling="old")
    assert asyncio.run(st.attach_to_connector(connector, attempts=4)) is False
    assert connector._split_tunneling == "old"
    assert len(uids) == 4 and len(sleeps) == 4


def test_attach_zero_attempts(fake_st):
    assert asyncio.run(st.attach_to_connector(types.SimpleNamespace(), attempts=0)) is False
