"""Windscribe-style failover for Proton's Linux libraries.

Why: on censored mobile networks a Proton server IP can work for a few minutes and then
go silent (the censor fingerprints WireGuard and blackholes that IP). Proton's library
picks the same lowest-score server and a *random* physical server every time, and its
reconnect retries the same server forever. This module:

* remembers blocked server IPs for a while (BlockList),
* builds candidate (logical, physical) pairs for a connection target, best score first,
  one per entry IP, skipping blocked IPs and maintenance,
* probes candidates' TCP 443 in parallel (the same check Proton's NetworkManager backend
  does before connecting, but concurrently instead of 5 s per dead server),
* builds the VPNServer for an explicitly chosen physical server.
"""
from __future__ import annotations

import asyncio
import hashlib
import time

from proton.vpn.connection import ProtocolPorts, VPNServer
from proton.vpn.session.servers.types import ServerFeatureEnum as F

BLOCK_HOURS = 6
STEALTH = "protun-tls"
# protocols that look like WireGuard on the wire (fingerprintable by DPI)
FINGERPRINTABLE = ("wireguard", "protun-udp", "protun-tcp", "protun-smart")

# Protocol ladder for networks where connections keep getting cut off: WireGuard first (fastest),
# then Stealth (WireGuard inside TLS), then OpenVPN, which is what Windscribe falls back to.
LADDER = ["protun-udp", STEALTH, "openvpn-udp", "openvpn-tcp"]
CUTS_TO_STEP = 2            # cut-offs ...
CUT_WINDOW_H = 3            # ... within this many hours move a protocol off the table for a while
HELD_H = 2                  # a session this long makes the protocol this network's preferred one


def ladder_index(protocol: str) -> int:
    """Where a settings protocol sits on the ladder (all WireGuard flavours start at the top)."""
    if protocol in LADDER:
        return LADDER.index(protocol)
    return 0


class ProtocolHealth:
    """Per network (Wi-Fi name): when each protocol was cut off, and which one has held.

    Like Windscribe's per-network preferred protocol, but learned from what actually stays up:
    two cut-offs within 3 h move to the next protocol on the ladder; a protocol that holds for
    2 h becomes the network's preferred one until it is cut off twice in turn.
    Stored in app config as {"network": {"cuts": {protocol: [timestamps]}, "preferred": protocol}}.
    """

    def __init__(self, cfg):
        self.cfg = cfg

    def _all(self) -> dict:
        return dict(self.cfg.get("netHealth") or {})

    def _net(self, net: str) -> dict:
        n = dict(self._all().get(net) or {})
        n["cuts"] = {p: [t for t in ts if time.time() - t < 24 * 3600]
                     for p, ts in (n.get("cuts") or {}).items()}
        return n

    def _save(self, net: str, data: dict):
        allnets = self._all()
        allnets[net] = data
        self.cfg.set("netHealth", allnets)

    def recent_cuts(self, net: str, protocol: str, hours: float = CUT_WINDOW_H) -> int:
        return sum(1 for t in self._net(net)["cuts"].get(protocol, []) if time.time() - t < hours * 3600)

    def cut(self, net: str, protocol: str):
        if not net or not protocol:
            return
        n = self._net(net)
        n["cuts"].setdefault(protocol, []).append(time.time())
        if n.get("preferred") == protocol and self.recent_cuts(net, protocol) + 1 >= CUTS_TO_STEP:
            n.pop("preferred", None)
        self._save(net, n)

    def held(self, net: str, protocol: str):
        if net and protocol and self._net(net).get("preferred") != protocol:
            n = self._net(net)
            n["preferred"] = protocol
            self._save(net, n)

    def preferred(self, net: str) -> str:
        return self._net(net).get("preferred", "") if net else ""

    def choose(self, net: str, base: str) -> str:
        """The protocol to use on this network, starting from the user's setting."""
        if not net:
            return base
        pref = self.preferred(net)
        if pref and self.recent_cuts(net, pref) < CUTS_TO_STEP:
            return pref
        start = ladder_index(base)
        for i, protocol in enumerate(LADDER[start:]):
            candidate = base if i == 0 and base not in LADDER else protocol
            if self.recent_cuts(net, candidate) < CUTS_TO_STEP:
                return candidate
        return LADDER[-1]

    def forget(self, net: str):
        allnets = self._all()
        allnets.pop(net, None)
        self.cfg.set("netHealth", allnets)


class BlockList:
    """Server entry IPs that stopped answering, with an expiry (stored in app config)."""

    def __init__(self, cfg):
        self.cfg = cfg

    def _data(self) -> dict:
        now = time.time()
        data = {ip: until for ip, until in (self.cfg.get("blocked") or {}).items() if until > now}
        return data

    def block(self, ip: str, hours: float = BLOCK_HOURS):
        if not ip:
            return
        data = self._data()
        data[ip] = time.time() + hours * 3600
        self.cfg.set("blocked", data)

    def is_blocked(self, ip: str) -> bool:
        return ip in self._data()

    def count(self) -> int:
        return len(self._data())

    def clear(self):
        self.cfg.set("blocked", {})


def _plain(s) -> bool:
    return F.SECURE_CORE not in s.features and F.TOR not in s.features


def candidates(server_list, tier: int, spec: dict, blocked, limit: int = 8) -> list:
    """[(logical, physical)] for a target, best score first, one per entry IP.

    spec: {"kind": fastest|country|city|securecore|server|p2p, "cc", "city", "name"}
    """
    avail = [s for s in server_list.get_available_servers(server_list.logicals, tier) if s.enabled]
    kind, cc = spec.get("kind", "fastest"), (spec.get("cc") or "").upper()
    if kind == "country":
        pool = [s for s in avail if s.exit_country.upper() == cc and _plain(s)]
    elif kind == "city":
        pool = [s for s in avail if s.exit_country.upper() == cc and s.city == spec.get("city") and _plain(s)]
    elif kind == "securecore":
        pool = [s for s in avail if s.exit_country.upper() == cc and F.SECURE_CORE in s.features]
    elif kind == "p2p":
        pool = [s for s in avail if F.P2P in s.features and _plain(s) and (not cc or s.exit_country.upper() == cc)]
    elif kind == "server":
        named = [s for s in avail if s.name == spec.get("name")]
        same_country = [s for s in avail if s.exit_country.upper() == cc and _plain(s) and s not in named]
        pool = named + sorted(same_country, key=lambda s: s.score)
    else:  # fastest
        pool = [s for s in avail if _plain(s)]
    if kind != "server":
        pool.sort(key=lambda s: s.score)
    out, seen = [], set()
    for logical in pool:
        for phys in sorted((p for p in logical.physical_servers if p.enabled), key=lambda p: p.entry_ip):
            ip = phys.entry_ip
            if ip in seen or blocked(ip):
                continue
            seen.add(ip)
            out.append((logical, phys))
            break                       # one physical per logical keeps the list diverse
        if len(out) >= limit:
            break
    return out


async def probe(ips: list[str], port: int = 443, timeout: float = 3.0) -> dict[str, float]:
    """TCP-connect to each ip:port concurrently. Returns {ip: seconds} for the reachable ones."""
    async def one(ip):
        t0 = time.monotonic()
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
            w.close()
            try:
                await w.wait_closed()
            except Exception:
                pass
            return ip, time.monotonic() - t0
        except Exception:
            return ip, None
    results = await asyncio.gather(*(one(ip) for ip in ips))
    return {ip: t for ip, t in results if t is not None}


def vpn_server(logical, physical, client_config) -> VPNServer:
    """Same as VPNConnector.get_vpn_server, but for an explicitly chosen physical server."""
    return VPNServer(
        server_ip=physical.entry_ip,
        domain=physical.domain,
        x25519pk=physical.x25519_pk,
        openvpn_ports=ProtocolPorts(udp=client_config.openvpn_ports.udp,
                                    tcp=client_config.openvpn_ports.tcp,
                                    tls=client_config.openvpn_ports.tls),
        wireguard_ports=ProtocolPorts(udp=client_config.wireguard_ports.udp,
                                      tcp=client_config.wireguard_ports.tcp,
                                      tls=client_config.wireguard_ports.tls),
        server_id=logical.id,
        server_name=logical.name,
        has_ipv6_support=F.IPV6 in logical.features,
        label=physical.label,
    )


def uplink() -> tuple[str, str]:
    """The current physical uplink: (connection name, device), e.g. ('HomeWiFi', 'wlan0')."""
    import subprocess
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return "", ""
    for line in out.splitlines():
        parts = line.rsplit(":", 2)
        if len(parts) == 3 and parts[1] in ("802-11-wireless", "802-3-ethernet", "gsm"):
            return parts[0], parts[2]
    return "", ""


def net_label(key: str) -> str:
    """A network as the log names it: a short stable hash, so a shared log names no Wi-Fi."""
    return "net-" + hashlib.sha256(key.encode()).hexdigest()[:6] if key else "no-network"


def network_key() -> str:
    """Identify the current uplink (Wi-Fi SSID or wired connection name) for per-network memory."""
    return uplink()[0]


UPLINK_PROBE_IPS = ("1.1.1.1", "8.8.8.8")


async def outside_reachable(ips, dev: str, port: int = 443, timeout: float = 3.0) -> dict:
    """TCP-connect to each ip:port on the physical device, bypassing the tunnel.
    {ip: seconds | None (no answer)}; raises OSError when the device can't be bound."""
    import socket
    loop = asyncio.get_running_loop()

    async def one(ip):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
            s.setblocking(False)
            t0 = time.monotonic()
            try:
                await asyncio.wait_for(loop.sock_connect(s, (ip, port)), timeout)
                return ip, time.monotonic() - t0
            except (OSError, asyncio.TimeoutError):
                return ip, None
        finally:
            s.close()
    if not dev:
        raise OSError("no physical uplink")
    return dict(await asyncio.gather(*(one(ip) for ip in ips)))
