"""Split tunneling helpers: installed-app discovery, theme icons, starting Proton's daemon.

App discovery follows the official GTK app (widgets/.../split_tunneling/app/installed_apps.py)
so both apps store the same executable paths in Proton's settings.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtQuick import QQuickImageProvider

FLATPAK_PATTERN = re.compile(r"^(.+?)(?:\s*@@|$)")
SPLIT_TUNNELING_BUS_NAME = "me.proton.vpn.split_tunneling"


def _executable(app) -> str | None:
    cmd = app.get_commandline() or ""
    if cmd.startswith("flatpak") or cmd.startswith("/usr/bin/flatpak"):
        m = FLATPAK_PATTERN.search(cmd)
        return m.group(1).rstrip() if m else None
    if cmd.startswith("/snap/bin/"):
        m = re.search(r"/snap/bin/([\w\-.]*).", cmd)
        return f"/snap/{m.group(1)}/" if m else None
    exe = app.get_executable()
    if not exe:
        return None
    if "/" not in exe.split()[0]:
        exe = shutil.which(exe)
    return exe


def _icon(app) -> str:
    from gi.repository import Gio
    icon = app.get_icon()
    if isinstance(icon, Gio.ThemedIcon):
        names = icon.get_names()
        return names[0] if names else ""
    if isinstance(icon, Gio.FileIcon):
        return icon.get_file().get_path() or ""
    return ""


def installed_apps() -> list[dict]:
    """[{name, path, icon}] for every visible desktop application."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    out, seen = [], set()
    for app in Gio.AppInfo.get_all():
        if not app.should_show() or app.get_id() in ("proton-vpn-qt.desktop", "proton.vpn.app.gtk.desktop"):
            continue
        try:
            exe = _executable(app)
        except Exception:
            exe = None
        if not exe or exe in seen:
            continue
        seen.add(exe)
        out.append({"name": app.get_display_name(), "path": exe, "icon": _icon(app)})
    return sorted(out, key=lambda a: a["name"].lower())


def app_label(path: str, apps: list[dict]) -> dict:
    for a in apps:
        if a["path"] == path:
            return a
    return {"name": os.path.basename(path.rstrip("/")) or path, "path": path, "icon": ""}


class ThemeIconProvider(QQuickImageProvider):
    """image://themeicon/<name or absolute path> → icon pixmap from the system theme."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Pixmap)
        if not QIcon.themeName():          # e.g. no platform theme plugin
            QIcon.setThemeName("breeze")
        QIcon.setFallbackThemeName("hicolor")

    def requestPixmap(self, id_, size, requested):
        side = max(requested.width(), requested.height(), 32)
        if id_.startswith("/") and os.path.exists(id_):
            icon = QIcon(id_)
        else:
            icon = QIcon.fromTheme(id_ or "application-x-executable",
                                   QIcon.fromTheme("application-x-executable"))
        pm = icon.pixmap(QSize(side, side))
        if pm.isNull():
            from PySide6.QtCore import Qt
            pm = QPixmap(side, side)
            pm.fill(Qt.GlobalColor.transparent)
        if size is not None:
            size.setWidth(pm.width())
            size.setHeight(pm.height())
        return pm


async def start_daemon() -> bool:
    """Ask D-Bus to activate Proton's split-tunneling daemon (proton.VPN.service).

    Allowed for unprivileged users by /usr/share/dbus-1/system.d/me.proton.vpn.split_tunneling.conf;
    systemd starts the service on demand, so it never runs unless split tunneling is used.
    """
    from dbus_next import BusType, Message, MessageType
    from dbus_next.aio import MessageBus
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        reply = await bus.call(Message(
            destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus", member="StartServiceByName",
            signature="su", body=[SPLIT_TUNNELING_BUS_NAME, 0]))
        return reply.message_type != MessageType.ERROR
    finally:
        bus.disconnect()


async def attach_to_connector(connector, attempts: int = 20) -> bool:
    """(Re)create the connector's split-tunneling client once the daemon is up."""
    from proton.vpn.split_tunneling.interface import SplitTunneling
    for _ in range(attempts):
        try:
            st = await SplitTunneling.get(os.getuid())
        except Exception:
            st = None
        if st:
            connector._split_tunneling = st
            return True
        await asyncio.sleep(0.25)
    return False
