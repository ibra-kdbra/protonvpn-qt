"""End-to-end failover through the real VpnBackend, with Proton's API and connector faked.

Covers: target-based connect -> parallel probe -> connect; Timeout -> skip that IP and try
the next server; repeated failures -> Stealth; Stealth remembered for the network.
"""
import time
import asyncio
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

APP = QApplication.instance() or QApplication([])   # GUI app: the UI tests share it


def _phys(ip):
    return types.SimpleNamespace(entry_ip=ip, enabled=True, domain=f"node-{ip}", x25519_pk="k", label="0")


def _logical(name, cc, score, ip, city="Vienna"):
    return types.SimpleNamespace(name=name, exit_country=cc, entry_country=cc, score=score, features=[],
                                 city=city, location=city, enabled=True, tier=0, id=name, load=20,
                                 host_country=None, latitude=48.2, longitude=16.4, physical_servers=[_phys(ip)])


class FakeServerList:
    def __init__(self):
        self.logicals = [_logical("AT#41", "AT", 1.0, "10.0.0.41"), _logical("AT#107", "AT", 1.2, "10.0.0.107"),
                         _logical("AT#214", "AT", 1.5, "10.0.0.214"), _logical("AT#155", "AT", 1.6, "10.0.0.155"),
                         _logical("AT#300", "AT", 1.8, "10.0.0.30"), _logical("AT#301", "AT", 1.9, "10.0.0.31"),
                         _logical("DE#191", "DE", 0.9, "10.0.1.191", "Frankfurt")]

    @staticmethod
    def get_available_servers(servers, tier):
        return [s for s in servers if s.enabled and s.tier <= tier]

    def get_by_name(self, name):
        return next((s for s in self.logicals if s.name == name), None)


class FakeConnector:
    def __init__(self):
        self.connects = []          # (server_name, ip, protocol)
        self.active = False
        self.current_state = types.SimpleNamespace(context=None)
        self.is_split_tunneling_available = False

    def register(self, sub):
        self.sub = sub

    @property
    def is_connection_active(self):
        return self.active

    async def connect(self, server, protocol=None):
        self.connects.append((server.server_name, server.server_ip, protocol))
        self.active = True

    async def disconnect(self):
        self.active = False


def _ports():
    from proton.vpn.connection import ProtocolPorts
    return ProtocolPorts(udp=[443], tcp=[443], tls=[443])


class FakeAPI:
    def __init__(self, *_a, **_k):
        self.server_list = FakeServerList()
        self.user_tier = 2
        self.vpn_session_loaded = True
        self.connector = FakeConnector()
        cc = types.SimpleNamespace(openvpn_ports=_ports(), wireguard_ports=_ports())
        self.refresher = types.SimpleNamespace(
            client_config=cc, set_server_list_updated_callback=lambda f: None,
            set_server_loads_updated_callback=lambda f: None, set_error_callback=lambda f: None,
            enable=self._noop, disable=self._noop)
        self.account_data = types.SimpleNamespace(plan_title="Plus", location=None)
        self.account_name = "test"

    async def _noop(self):
        return None

    def is_user_logged_in(self):
        return True

    async def get_vpn_connector(self):
        return self.connector

    async def load_settings(self):
        from fakes import make_settings
        return make_settings()


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import importlib
    import proton_vpn_qt.extras as extras
    importlib.reload(extras)
    import proton_vpn_qt.backend as bk
    importlib.reload(bk)
    monkeypatch.setattr(bk, "ProtonVPNAPI", FakeAPI)
    monkeypatch.setattr(bk, "network_key", lambda: "TestNet")
    monkeypatch.setattr(bk, "other_vpn", lambda active: "")
    monkeypatch.setattr(bk.VpnBackend, "_clean_stale_killswitch", staticmethod(lambda: 0))   # no real nmcli
    monkeypatch.setattr(bk, "active_proton_connections", lambda: [])
    reachable = {"set": None}

    async def fake_probe(ips, port=443, timeout=3.0):
        ok = reachable["set"]
        return {ip: 0.05 for ip in ips if ok is None or ip in ok}
    monkeypatch.setattr(bk, "probe", fake_probe)
    b = bk.VpnBackend()
    for _ in range(50):
        QTest.qWait(50)
        if b.phase == "ready" and b._settings is not None:
            break
    b._reachable = reachable
    yield b
    b.shutdown()


def _wait(pred, ms=3000):
    for _ in range(ms // 50):
        if pred():
            return True
        QTest.qWait(50)
    return pred()


def test_ladder_wireguard_then_stealth_then_openvpn_and_remember_what_holds(backend):
    """Like Windscribe: a protocol cut off twice within 3 h on this network is replaced by the
    next one on the ladder; the one that holds for 2 h becomes this network's preferred one."""
    conn = backend._connector
    backend._same_at = time.monotonic() + 1e6         # same-server reconnects are tested in test_backend
    backend.connectCountry("AT")
    assert _wait(lambda: len(conn.connects) == 1)
    assert conn.connects[0] == ("AT#41", "10.0.0.41", "protun-udp")

    backend._handle_error("Timeout")                       # 1st WireGuard cut-off: next server
    assert _wait(lambda: len(conn.connects) == 2)
    assert backend._blocks.is_blocked("10.0.0.41")
    assert conn.connects[1][:2] == ("AT#107", "10.0.0.107") and conn.connects[1][2] == "protun-udp"

    backend._handle_error("Stalled")                       # 2nd within 3 h: Stealth
    assert _wait(lambda: len(conn.connects) == 3)
    assert conn.connects[2] == ("AT#214", "10.0.0.214", "protun-tls")

    backend._handle_error("Stalled")                       # Stealth cut off too ...
    assert _wait(lambda: len(conn.connects) == 4)
    assert conn.connects[3][2] == "protun-tls"
    backend._handle_error("Stalled")                       # ... twice: OpenVPN (what Windscribe uses)
    assert _wait(lambda: len(conn.connects) == 5)
    assert conn.connects[4][2] == "openvpn-udp"

    backend._health.held("TestNet", "openvpn-udp")         # it held for 2 h on this network
    assert backend.networkProtocol == "OpenVPN (UDP)"
    backend.disconnect()
    backend.connectCountry("DE")                            # next time here: OpenVPN first
    assert _wait(lambda: len(conn.connects) == 6)
    assert conn.connects[5][2] == "openvpn-udp"


def test_a_single_cut_off_keeps_the_protocol(backend):
    conn = backend._connector
    backend.connectCountry("AT")
    assert _wait(lambda: len(conn.connects) == 1)
    backend._handle_error("Timeout")
    assert _wait(lambda: len(conn.connects) == 2)
    assert conn.connects[1][2] == "protun-udp"
    assert backend._health.recent_cuts("TestNet", "protun-udp") == 1


def test_reset_forgets_this_network(backend):
    backend._health.cut("TestNet", "protun-udp")
    backend._health.held("TestNet", "protun-tls")
    backend._blocks.block("1.2.3.4")
    backend.resetFailover()
    assert backend._blocks.count() == 0 and backend._health.preferred("TestNet") == ""


def test_unreachable_servers_are_skipped_before_connecting(backend):
    backend._reachable["set"] = {"10.0.0.214"}             # only one Austrian IP answers the probe
    backend.connectCountry("AT")
    assert _wait(lambda: len(backend._connector.connects) == 1)
    assert backend._connector.connects[0][1] == "10.0.0.214"
    assert backend._blocks.is_blocked("10.0.0.41") and backend._blocks.is_blocked("10.0.0.107")


def test_nothing_reachable_means_offline_not_blocked(backend):
    backend._reachable["set"] = set()
    backend.connectCountry("AT")
    assert _wait(lambda: backend.connectionState == "error")
    assert backend._blocks.count() == 0                     # don't blame servers when the network is down
    assert backend._connector.connects == []


def test_failover_can_be_turned_off(backend):
    backend.setAutoFailover(False)
    backend.connectCountry("AT")
    assert _wait(lambda: len(backend._connector.connects) == 1)
    backend._handle_error("Timeout")
    QTest.qWait(1200)
    assert len(backend._connector.connects) == 1             # plain backoff retry, not an instant failover
    assert backend._blocks.count() == 0


def test_connect_another_skips_the_failed_server(backend):
    """The error screen's main button must never send you back to the server that just failed,
    even when you picked that one server by name."""
    conn = backend._connector
    backend.connectServer("AT#41")
    assert _wait(lambda: len(conn.connects) == 1)
    assert conn.connects[0][0] == "AT#41"
    backend.connectAnother()
    assert _wait(lambda: len(conn.connects) == 2)
    assert backend._blocks.is_blocked("10.0.0.41")
    assert conn.connects[1][0] != "AT#41" and conn.connects[1][0].startswith("AT#")


def test_retry_same_does_not_skip(backend):
    conn = backend._connector
    backend.connectCountry("AT")
    assert _wait(lambda: len(conn.connects) == 1)
    backend.retrySame()
    assert _wait(lambda: len(conn.connects) == 2)
    assert backend._blocks.count() == 0 and conn.connects[1][0] == "AT#41"


def test_startup_problem_is_plain_language():
    from proton_vpn_qt.backend import VpnBackend
    text = VpnBackend._plain_startup_error(TimeoutError())
    assert "TimeoutError" not in text and "blocking" in text
