"""App-level state that Proton's libraries do not keep: preferences, recents, traffic."""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "proton-vpn-qt"
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "proton-vpn-qt.desktop"
MAX_RECENTS = 8


class AppConfig:
    """~/.config/proton-vpn-qt/app.json — UI preferences and recent connections."""

    DEFAULTS = {"autoConnect": "off", "startMinimized": False, "recents": [], "profiles": []}

    def __init__(self):
        self.path = CONFIG_DIR / "app.json"
        # The asyncio thread writes too (BlockList.block while picking a server): one writer at a time.
        self._lock = threading.RLock()
        defaults = copy.deepcopy(self.DEFAULTS)          # never share the default lists between configs
        try:
            self.data = {**defaults, **json.loads(self.path.read_text())}
        except (OSError, ValueError):
            self.data = defaults

    def save(self):
        with self._lock:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.path.parent.chmod(0o700)       # also an existing 0755 folder from older versions
            text = json.dumps(self.data, indent=1)
            # mkstemp: a fresh 0600 file (Wi-Fi names and recents are private), never a symlink
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".app-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as f:
                    f.write(text)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

    def get(self, key):
        return self.data.get(key, self.DEFAULTS.get(key))

    def set(self, key, value):
        with self._lock:
            self.data[key] = value
            self.save()

    def add_recent(self, entry: dict):
        """entry: {kind: fastest|country|city|server|securecore, cc, city?, name?}"""
        with self._lock:
            key = (entry.get("kind"), entry.get("cc"), entry.get("city"), entry.get("name"))
            rec = [r for r in self.data.get("recents", [])
                   if (r.get("kind"), r.get("cc"), r.get("city"), r.get("name")) != key]
            rec.insert(0, {**entry, "ts": int(time.time())})
            self.data["recents"] = rec[:MAX_RECENTS]
            self.save()

    def remove_recent(self, index: int):
        with self._lock:
            rec = self.data.get("recents", [])
            if 0 <= index < len(rec):
                rec.pop(index)
                self.save()

    # ── profiles: {id, name, color, target, cc, city, server, protocol, netshield} ──
    def save_profile(self, prof: dict) -> dict:
        with self._lock:
            import uuid
            profs = self.data.setdefault("profiles", [])
            prof = dict(prof)
            if not prof.get("id"):
                prof["id"] = uuid.uuid4().hex[:8]
                profs.append(prof)
            else:
                for i, p in enumerate(profs):
                    if p.get("id") == prof["id"]:
                        profs[i] = prof
                        break
                else:
                    profs.append(prof)
            self.save()
            return prof

    def delete_profile(self, pid: str):
        with self._lock:
            self.data["profiles"] = [p for p in self.data.get("profiles", []) if p.get("id") != pid]
            self.save()

    # ── launch at login: a plain XDG autostart entry ──
    @staticmethod
    def launch_at_login() -> bool:
        return AUTOSTART.exists()

    @staticmethod
    def set_launch_at_login(on: bool):
        if on:
            # Absolute command: the desktop session's PATH may not include ~/.local/bin.
            exe = shutil.which("proton-vpn-qt") or str(Path.home() / ".local/bin/proton-vpn-qt")
            cmd = [exe] if Path(exe).exists() else [sys.executable, "-P", "-m", "proton_vpn_qt"]
            AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART.write_text(
                "[Desktop Entry]\nType=Application\nName=ProtonVPN Qt\n"
                f"Exec={desktop_exec([*cmd, '--start-minimized'])}\nIcon=proton-vpn-qt\n"
                "X-GNOME-Autostart-enabled=true\nX-KDE-autostart-after=panel\n")
        else:
            AUTOSTART.unlink(missing_ok=True)


def desktop_exec(args: list[str]) -> str:
    """An Exec= value per the Desktop Entry spec: quote arguments with special characters,
    escape inside the quotes, double % (field codes), then the string-level backslash escape."""
    def arg(a: str) -> str:
        a = a.replace("%", "%%")
        if any(c in a for c in ' \t\n"\'\\><~|&;$*?#()`'):
            a = '"' + "".join("\\" + c if c in '"`$\\' else c for c in a) + '"'
        return a
    return " ".join(arg(a) for a in args).replace("\\", "\\\\")


class TrafficMonitor(QObject):
    """Reads the VPN tunnel's /sys/class/net counters once a second while connected.

    WireGuard and Stealth (Proton's ProTun plugin) use `proton0`; OpenVPN through
    NetworkManager gets a `tunN` device. The device is taken from the route the internet
    traffic actually uses when monitoring starts, so the speed chart and the stall watchdog
    work for every protocol.
    """

    changed = Signal()
    NET = Path("/sys/class/net")
    DEVICE = NET / "proton0" / "statistics"
    device_name = "proton0"
    HISTORY = 60

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self, interval=1000, timeout=self._sample)
        self.reset()

    def reset(self):
        self._base = None
        self._last = None
        self.down = self.up = 0.0          # bytes/s
        self.totalDown = self.totalUp = 0  # bytes since connect
        self.history: list[list[float]] = []
        self.available = False
        self.last_rx_change = time.monotonic()   # for the stall watchdog

    def use_device(self, name: str):
        """Monitor this tunnel interface (same /sys/class/net base as DEVICE)."""
        if name and name != self.device_name:
            self.device_name = name
            self.DEVICE = Path(self.DEVICE).parent.parent / name / "statistics"

    def start(self):
        self.reset()
        self._sample()
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self.reset()
        self.changed.emit()

    def _read(self):
        try:
            return (int((self.DEVICE / "rx_bytes").read_text()),
                    int((self.DEVICE / "tx_bytes").read_text()), time.monotonic())
        except OSError:
            return None

    def _sample(self):
        now = self._read()
        if now is None:
            self.available = False
            self.changed.emit()
            return
        self.available = True
        if self._base is None:
            self._base = now
        if self._last is None or now[0] > self._last[0]:
            self.last_rx_change = time.monotonic()
        if self._last is not None:
            dt = max(now[2] - self._last[2], 1e-3)
            self.down = max(0.0, (now[0] - self._last[0]) / dt)
            self.up = max(0.0, (now[1] - self._last[1]) / dt)
            self.history.append([self.down, self.up])
            del self.history[:-self.HISTORY]
        self._last = now
        self.totalDown = now[0] - self._base[0]
        self.totalUp = now[1] - self._base[1]
        self.changed.emit()


def human_rate(bps: float) -> str:
    return human_bytes(bps) + "/s"


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# Processes that carry another VPN's TUNNEL (an app window alone is not a connection: the
# Windscribe GUI runs while disconnected, so plain "windscribe" must not count).
KNOWN_VPN_PROCESSES = {
    "windscribeopenv": "Windscribe", "windscribewstun": "Windscribe", "windscribewireg": "Windscribe",
    "nordvpnd": "NordVPN", "mullvad-daemon": "Mullvad", "expressvpnd": "ExpressVPN",
    "surfshark": "Surfshark", "wg-quick": "WireGuard", "openvpn": "OpenVPN",
}


def active_proton_connections() -> list[str]:
    """Names of active NetworkManager connections created by Proton ("ProtonVPN DE#511")."""
    import subprocess
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [l.rsplit(":", 1)[0] for l in out.splitlines()
            if l.startswith("ProtonVPN ") and l.rsplit(":", 1)[-1] == "vpn"]


def other_vpn(proton_active: bool, proton_tunnels=None) -> str:
    """Name of a non-Proton VPN currently carrying the default route, or "".

    A tunnel is Proton's when Proton is connected, or when NetworkManager has an active
    "ProtonVPN ..." connection (Proton's OpenVPN uses a plain tunN device, like other VPNs).
    """
    if proton_active:
        return ""
    try:
        rows = [l.split() for l in Path("/proc/net/route").read_text().splitlines()[1:]]
    except OSError:
        return ""
    defaults = sorted((int(r[6]), r[0]) for r in rows if len(r) > 7 and r[1] == "00000000")
    if not defaults:
        return ""
    dev = defaults[0][1]
    if not dev.startswith(("tun", "tap", "wg", "utun", "nordlynx", "wt")) or dev.startswith("proton"):
        return ""
    if (active_proton_connections() if proton_tunnels is None else proton_tunnels):
        return ""                        # Proton's own tunnel (e.g. one the app lost track of)
    names = set()
    for proc in Path("/proc").iterdir():
        if proc.name.isdigit():
            try:
                comm = (proc / "comm").read_text().strip().lower()
            except OSError:
                continue
            for key, label in KNOWN_VPN_PROCESSES.items():
                if comm.startswith(key):
                    names.add(label)
    if dev.startswith("utun"):
        names.add("Windscribe")          # Windscribe's WireGuard interface naming
    names.discard("OpenVPN") if len(names) > 1 else None
    return sorted(names)[0] if names else f"another VPN ({dev})"


def motion_scale() -> float:
    """How fast the desktop wants animations: KDE's AnimationDurationFactor (System Settings >
    Animation speed; 0 = instant), GNOME's enable-animations, or PROTON_VPN_QT_MOTION. 1 = normal."""
    env = os.environ.get("PROTON_VPN_QT_MOTION")
    if env:
        try:
            return max(0.0, float(env))
        except ValueError:
            pass
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kdeglobals"
    try:
        section = ""
        for line in cfg.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line
            elif section == "[KDE]" and line.startswith("AnimationDurationFactor="):
                return max(0.0, float(line.split("=", 1)[1]))
    except (OSError, ValueError):
        pass
    if shutil.which("gsettings") and os.environ.get("XDG_CURRENT_DESKTOP", "").upper().find("GNOME") >= 0:
        import subprocess
        try:
            out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            if out == "false":
                return 0.0
        except (OSError, subprocess.SubprocessError):
            pass
    return 1.0


def tunnel_device(default: str = "proton0") -> str:
    """The VPN interface that carries internet traffic right now (proton0, tun0, ...)."""
    import subprocess
    try:
        out = subprocess.run(["ip", "-o", "route", "get", "1.1.1.1"], capture_output=True,
                             text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return default
    parts = out.split()
    dev = parts[parts.index("dev") + 1] if "dev" in parts[:-1] else ""
    return dev if dev.startswith(("proton", "tun", "wg")) else default
