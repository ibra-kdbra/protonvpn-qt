"""Shared offline fakes for VpnBackend tests: Proton's API, connector, server list, settings,
VPN states, QProcess and QDesktopServices. Nothing here touches the network, NetworkManager,
the real ~/.config or the running VPN.
"""
from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from proton.vpn.session.servers.types import ServerFeatureEnum  # noqa: E402

APP = QApplication.instance() or QApplication([])   # GUI app: the UI tests share it

NS = types.SimpleNamespace


# ── server list ─────────────────────────────────────────────────────────
def phys(ip, enabled=True):
    return NS(entry_ip=ip, enabled=enabled, domain=f"node-{ip}", x25519_pk="k", label="0")


def logical(name, cc, score, ip, city="Vienna", features=None, tier=0, load=20, entry=None,
            lat=48.2, lon=16.4):
    return NS(name=name, exit_country=cc, entry_country=entry or cc, score=score, features=list(features or []),
              city=city, location=city, enabled=True, tier=tier, id=name, load=load,
              host_country=None, latitude=lat, longitude=lon, physical_servers=[phys(ip)])


class FakeServerList:
    def __init__(self):
        self.logicals = [
            logical("AT#41", "AT", 1.0, "10.0.0.41"), logical("AT#107", "AT", 1.2, "10.0.0.107"),
            logical("AT#214", "AT", 1.5, "10.0.0.214"), logical("AT#155", "AT", 1.6, "10.0.0.155"),
            logical("AT#300", "AT", 1.8, "10.0.0.30", city="Graz"),
            logical("AT#301", "AT", 1.9, "10.0.0.31", city="Graz"),
            logical("DE#191", "DE", 0.9, "10.0.1.191", "Frankfurt", load=55, lat=50.1, lon=8.7),
            logical("CH-AT#1", "AT", 2.0, "10.0.2.1", "Vienna", features=[ServerFeatureEnum.SECURE_CORE],
                    entry="CH", load=33),
        ]
        self.raise_on_lookup = None

    @staticmethod
    def get_available_servers(servers, tier):
        return [s for s in servers if s.enabled and s.tier <= tier]

    def get_by_name(self, name):
        if self.raise_on_lookup:
            raise self.raise_on_lookup
        return next((s for s in self.logicals if s.name == name), None)


# ── connector ───────────────────────────────────────────────────────────
class FakeConnector:
    def __init__(self):
        self.connects = []          # (server_name, ip, protocol)
        self.disconnects = 0
        self.active = False
        self.current_state = NS(context=None)
        self.is_split_tunneling_available = False
        self.disconnect_exc = None
        self.sub = None

    def register(self, sub):
        self.sub = sub

    @property
    def is_connection_active(self):
        return self.active

    async def connect(self, server, protocol=None):
        self.connects.append((server.server_name, server.server_ip, protocol))
        self.active = True

    async def disconnect(self):
        self.disconnects += 1
        if self.disconnect_exc:
            raise self.disconnect_exc
        self.active = False


def _ports():
    from proton.vpn.connection import ProtocolPorts
    return ProtocolPorts(udp=[443], tcp=[443], tls=[443])


def make_settings(protocol="protun-udp", killswitch=0, netshield=0, split=False):
    """Proton's real Settings, so a library change to the settings shape fails here too."""
    from proton.vpn.core.settings import Settings
    return Settings.from_dict({"protocol": protocol, "killswitch": killswitch, "features": {
        "netshield": netshield, "split_tunneling": {"enabled": split}}})


class FakeRefresher:
    def __init__(self):
        self.client_config = NS(openvpn_ports=_ports(), wireguard_ports=_ports())
        self.enabled = 0
        self.disabled = 0
        self.cert_refreshes = 0
        self.enable_exc = None
        self.callbacks = {}

    def set_server_list_updated_callback(self, f):
        self.callbacks["list"] = f

    def set_server_loads_updated_callback(self, f):
        self.callbacks["loads"] = f

    def set_error_callback(self, f):
        self.callbacks["error"] = f

    async def enable(self):
        self.enabled += 1
        if self.enable_exc:
            raise self.enable_exc

    async def disable(self):
        self.disabled += 1

    async def force_refresh_certificate(self):
        self.cert_refreshes += 1


class FakeAPI:
    """Stands in for ProtonVPNAPI. Knobs are plain attributes; set them before the backend
    is built (via make_backend(api=...)) or between calls."""

    def __init__(self, *_a, logged_in=True, tier=2):
        self.server_list = FakeServerList()
        self.user_tier = tier
        self.logged_in = logged_in
        self.vpn_session_loaded = logged_in
        self.connector = FakeConnector()
        self.connector_errors = []       # raised by successive get_vpn_connector() calls
        self.connector_calls = 0
        self.refresher = FakeRefresher()
        self.account_data = NS(plan_title="Plus", location=NS(IP="203.0.113.7", Country="se"))
        self.account_name = "test"
        self.settings = make_settings()
        self.settings_exc = None
        self.saved = []
        self.save_exc = None
        self.login_calls = []
        self.login_result = NS(success=True, twofa_required=False)
        self.login_exc = None
        self.twofa_calls = []
        self.hv_submits = []
        self.twofa_result = NS(success=True)
        self.twofa_exc = None
        self.logouts = 0

    def is_user_logged_in(self):
        return self.logged_in

    async def get_vpn_connector(self):
        self.connector_calls += 1
        if self.connector_errors:
            raise self.connector_errors.pop(0)
        return self.connector

    async def load_settings(self):
        if self.settings_exc:
            raise self.settings_exc
        return self.settings

    async def save_settings(self, settings):
        if self.save_exc:
            raise self.save_exc
        self.saved.append(settings)

    async def login(self, username, password, human_verification=None):
        self.login_calls.append((username, password) + ((human_verification,) if human_verification else ()))
        if self.login_exc:
            raise self.login_exc
        if self.login_result.success and not self.login_result.twofa_required:
            self.logged_in = self.vpn_session_loaded = True
        return self.login_result

    async def submit_human_verification(self, human_verification):
        self.hv_submits.append(human_verification)
        if self.login_result.success and not self.login_result.twofa_required:
            self.logged_in = self.vpn_session_loaded = True
        return self.login_result

    async def submit_2fa_code(self, code):
        self.twofa_calls.append(code)
        if self.twofa_exc:
            raise self.twofa_exc
        if self.twofa_result.success:
            self.logged_in = self.vpn_session_loaded = True
        return self.twofa_result

    async def logout(self):
        self.logouts += 1
        self.logged_in = self.vpn_session_loaded = False


# ── states ──────────────────────────────────────────────────────────────
def vpn_conn(server="AT#41", ip="10.0.0.41", protocol="protun-udp"):
    return NS(server_name=server, server_ip=ip, protocol=protocol)


def state(kind, conn=None, event=None, port=None, reconnection=None):
    """A real proton.vpn.connection.states object (the backend dispatches on its type)."""
    from proton.vpn.connection import states
    cls = {"connected": states.Connected, "connecting": states.Connecting,
           "disconnecting": states.Disconnecting, "disconnected": states.Disconnected,
           "error": states.Error}[kind]
    if event is None:
        event = NS(context=NS(forwarded_port=port))
    return cls(context=NS(event=event, connection=conn, reconnection=reconnection))


def error_state(event_name, conn=None):
    from proton.vpn.connection import events
    ev = getattr(events, event_name)(events.EventContext(connection=conn))
    return state("error", conn=conn, event=ev)


# ── Qt stand-ins ────────────────────────────────────────────────────────
class _Sig:
    def __init__(self):
        self.slots = []

    def connect(self, f):
        self.slots.append(f)


class FakeQProcess:
    """Replaces QProcess for the stall watchdog: records start(), finish(code) fires `finished`."""
    instances: list = []
    from PySide6.QtCore import QProcess as _Real
    ProcessError = _Real.ProcessError

    def __init__(self, parent=None):
        self.finished = _Sig()
        self.errorOccurred = _Sig()
        self.started = None
        self.deleted = False
        FakeQProcess.instances.append(self)

    def start(self, prog, args):
        self.started = (prog, list(args))

    def deleteLater(self):
        self.deleted = True

    def finish(self, code):
        for f in self.finished.slots:
            f(code, 0)

    def fail_to_start(self):
        for f in self.errorOccurred.slots:
            f(self.ProcessError.FailedToStart)


class FakeDesktopServices:
    opened: list = []

    @staticmethod
    def openUrl(url):
        FakeDesktopServices.opened.append(url)
        return True


# ── helpers ─────────────────────────────────────────────────────────────
def wait(pred, ms=3000):
    import time as _t
    end = _t.monotonic() + ms / 1000
    while _t.monotonic() < end:
        if pred():
            return True
        QTest.qWait(5)
    return pred()


def write_app_config(tmp_path, data: dict):
    d = Path(tmp_path) / "proton-vpn-qt"
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.json").write_text(json.dumps(data))


def load_backend_module(tmp_path, monkeypatch, api=None, other_vpn="", netkey="TestNet", reachable=None):
    """Reload extras/backend against tmp_path and patch every outside dependency."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path(tmp_path) / "cache"))
    import proton_vpn_qt.extras as extras
    importlib.reload(extras)
    import proton_vpn_qt.backend as bk
    importlib.reload(bk)
    api = api or FakeAPI()
    monkeypatch.setattr(bk, "ProtonVPNAPI", lambda *a, **k: api)
    monkeypatch.setattr(bk, "network_key", lambda: netkey)
    vpn = {"name": other_vpn}
    monkeypatch.setattr(bk, "other_vpn", lambda active: "" if active else vpn["name"])
    reach = {"set": reachable}

    async def fake_probe(ips, port=443, timeout=3.0):
        ok = reach["set"]
        return {ip: 0.05 for ip in ips if ok is None or ip in ok}
    monkeypatch.setattr(bk, "probe", fake_probe)
    monkeypatch.setattr(bk, "uplink", lambda: (netkey, "wlan0"))
    uplink_reach = {"set": None}            # None: everything answers outside the tunnel

    async def fake_outside(ips, dev, port=443, timeout=3.0):
        ok = uplink_reach["set"]
        return {ip: (0.05 if ok is None or ip in ok else None) for ip in ips}
    monkeypatch.setattr(bk, "outside_reachable", fake_outside)
    # failover waits 1 s after tearing a tunnel down; keep the semantics, drop the wait
    import asyncio
    real_sleep = asyncio.sleep
    fast = types.ModuleType("asyncio_fast")
    fast.__dict__.update(vars(asyncio))
    fast.sleep = lambda delay, *a, **k: real_sleep(0)
    monkeypatch.setattr(bk, "asyncio", fast)
    # traffic counters: never read the real proton0 (the user's VPN may be up)
    monkeypatch.setattr(bk.TrafficMonitor, "DEVICE", Path(tmp_path) / "net" / "proton0" / "statistics")
    monkeypatch.setattr(bk, "tunnel_device", lambda default="proton0": "proton0")   # never the host's routes
    monkeypatch.setattr(bk, "active_proton_connections", lambda: [])                 # nor its tunnels
    bk._test_api, bk._test_vpn, bk._test_reach = api, vpn, reach
    bk._test_uplink = uplink_reach
    return bk


def make_backend(bk, wait_for="ready"):
    b = bk.VpnBackend()
    b._api_fake = bk._test_api
    b._vpn_fake = bk._test_vpn
    b._reach_fake = bk._test_reach
    if wait_for == "ready":
        wait(lambda: b.phase == "ready" and b._settings is not None and not b.busy)
    elif wait_for:
        wait(lambda: b.phase == wait_for)
    return b
