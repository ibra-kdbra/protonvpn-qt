"""Offline tests for the Windscribe-style failover (no account, no network)."""
import asyncio
import socket
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from proton.vpn.session.servers.types import ServerFeatureEnum as F  # noqa: E402

from proton_vpn_qt.failover import BlockList, candidates, probe  # noqa: E402


def _phys(ip, enabled=True):
    return types.SimpleNamespace(entry_ip=ip, enabled=enabled, domain=f"node-{ip}", x25519_pk="k", label="0")


def _logical(name, cc, score, ips, features=(), city="Vienna", enabled=True, tier=2):
    return types.SimpleNamespace(name=name, exit_country=cc, score=score, features=list(features),
                                 city=city, enabled=enabled, tier=tier, id=name,
                                 physical_servers=[_phys(ip) for ip in ips])


class FakeList:
    def __init__(self, logicals):
        self.logicals = logicals

    @staticmethod
    def get_available_servers(servers, tier):
        return [s for s in servers if s.enabled and s.tier <= tier]


SL = FakeList([
    _logical("AT#41", "AT", 1.0, ["91.132.139.2"]),
    _logical("AT#38", "AT", 1.1, ["91.132.139.2"]),           # same physical IP as AT#41
    _logical("AT#107", "AT", 1.2, ["154.47.19.213"]),
    _logical("AT#214", "AT", 1.5, ["87.249.133.247"]),
    _logical("AT#SC", "AT", 0.1, ["10.0.0.1"], features=[F.SECURE_CORE]),
    _logical("DE#191", "DE", 0.9, ["217.138.216.130"], city="Frankfurt"),
    _logical("DE#P2P", "DE", 2.0, ["217.138.216.99"], features=[F.P2P], city="Berlin"),
])


def test_candidates_one_per_ip_best_first():
    c = candidates(SL, 2, {"kind": "country", "cc": "AT"}, lambda ip: False)
    assert [l.name for l, _ in c] == ["AT#41", "AT#107", "AT#214"]   # AT#38 shares AT#41's IP, SC excluded


def test_candidates_skip_blocked_ips():
    blocked = {"91.132.139.2", "154.47.19.213"}
    c = candidates(SL, 2, {"kind": "country", "cc": "AT"}, lambda ip: ip in blocked)
    assert [p.entry_ip for _, p in c] == ["87.249.133.247"]


def test_candidates_specific_server_falls_back_to_country():
    c = candidates(SL, 2, {"kind": "server", "cc": "AT", "name": "AT#214"}, lambda ip: False)
    assert c[0][0].name == "AT#214" and {l.name for l, _ in c[1:]} == {"AT#41", "AT#107"}


def test_candidates_p2p_and_secure_core():
    assert [l.name for l, _ in candidates(SL, 2, {"kind": "p2p"}, lambda ip: False)] == ["DE#P2P"]
    assert [l.name for l, _ in candidates(SL, 2, {"kind": "securecore", "cc": "AT"}, lambda ip: False)] == ["AT#SC"]


def test_blocklist_expiry():
    store = {}
    cfg = types.SimpleNamespace(get=lambda k: store.get(k), set=lambda k, v: store.__setitem__(k, v))
    b = BlockList(cfg)
    b.block("1.2.3.4", hours=1)
    b.block("5.6.7.8", hours=-1)          # already expired
    assert b.is_blocked("1.2.3.4") and not b.is_blocked("5.6.7.8") and b.count() == 1
    b.clear()
    assert b.count() == 0


def test_probe_reachable_vs_closed():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    open_port = srv.getsockname()[1]
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    closed_port = closed.getsockname()[1]
    closed.close()

    async def run():
        a = await probe(["127.0.0.1"], port=open_port, timeout=1)
        b = await probe(["127.0.0.1"], port=closed_port, timeout=1)
        return a, b
    t = time.monotonic()
    a, b = asyncio.run(run())
    srv.close()
    assert "127.0.0.1" in a and not b and time.monotonic() - t < 3


# ── per-network protocol health (Windscribe-style preferred protocol, learned) ──
class _Cfg(dict):
    def set(self, k, v):
        self[k] = v


def test_health_ladder_and_preference(monkeypatch):
    import proton_vpn_qt.failover as fo
    h = fo.ProtocolHealth(_Cfg())
    assert h.choose("Net", "protun-udp") == "protun-udp"
    h.cut("Net", "protun-udp")
    assert h.choose("Net", "protun-udp") == "protun-udp"          # one cut-off: keep it
    h.cut("Net", "protun-udp")
    assert h.choose("Net", "protun-udp") == fo.STEALTH            # two within 3 h: step down
    assert h.choose("OtherNet", "protun-udp") == "protun-udp"     # other networks unaffected
    h.cut("Net", fo.STEALTH); h.cut("Net", fo.STEALTH)
    assert h.choose("Net", "protun-udp") == "openvpn-udp"
    h.held("Net", "openvpn-udp")
    assert h.preferred("Net") == "openvpn-udp"
    # three hours later the WireGuard cut-offs have aged out, but the preferred protocol stays
    later = fo.time.time() + 3.1 * 3600
    monkeypatch.setattr(fo.time, "time", lambda: later)
    assert h.choose("Net", "protun-udp") == "openvpn-udp"
    h.cut("Net", "openvpn-udp"); h.cut("Net", "openvpn-udp")      # preferred one fails twice
    assert h.preferred("Net") == ""
    assert h.choose("Net", "protun-udp") == "protun-udp"          # back to the top of the ladder


def test_health_starts_from_the_users_protocol():
    import proton_vpn_qt.failover as fo
    h = fo.ProtocolHealth(_Cfg())
    assert h.choose("Net", "openvpn-tcp") == "openvpn-tcp"
    assert h.choose("Net", "protun-smart") == "protun-smart"     # a WireGuard flavour, kept as chosen
    h.cut("Net", "protun-smart"); h.cut("Net", "protun-smart")
    assert h.choose("Net", "protun-smart") == fo.STEALTH


def test_outside_reachable_binds_the_device():
    """Real sockets on loopback only: an open port answers, a closed one doesn't, no device raises."""
    import pytest
    from proton_vpn_qt.failover import outside_reachable
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    try:
        got = asyncio.run(outside_reachable(["127.0.0.1"], "lo", port=port, timeout=1))
        assert got["127.0.0.1"] is not None
        srv.close()
        got = asyncio.run(outside_reachable(["127.0.0.1"], "lo", port=port, timeout=1))
        assert got == {"127.0.0.1": None}
        with pytest.raises(OSError):
            asyncio.run(outside_reachable(["127.0.0.1"], "", port=port))
    finally:
        srv.close()
