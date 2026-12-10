"""Contract test: everything this app uses from Proton's Linux libraries still exists.

Run after any proton-vpn-* package update (no account or network needed):

    python3 -m pytest -q tests/        # or: python3 tests/test_contract.py
"""
import dataclasses
import inspect

import pytest

from proton.vpn.connection import events, states
from proton.vpn.core.api import ProtonVPNAPI
from proton.vpn.core.session_holder import ClientTypeMetadata
from proton.vpn.core.settings import Settings
from proton.vpn.core.vpnconnector import VPNConnector
from proton.vpn.session.dataclasses import LoginResult
from proton.vpn.session.dataclasses.location import VPNLocation
from proton.vpn.session.servers.country_codes import get_country_name_by_code
from proton.vpn.session.servers.logicals import ServerList
from proton.vpn.session.servers.types import LogicalServer, ServerFeatureEnum, TierEnum
from proton.vpn.core.refresher import VPNDataRefresher


def _has(cls, *names):
    missing = [n for n in names if not hasattr(cls, n)]
    assert not missing, f"{cls.__module__}.{cls.__name__} lost: {', '.join(missing)}"


def _async(cls, *names):
    not_async = [n for n in names if not inspect.iscoroutinefunction(getattr(cls, n))]
    assert not not_async, f"{cls.__name__}: no longer coroutines: {', '.join(not_async)}"


def test_api():
    _has(ProtonVPNAPI, "login", "submit_2fa_code", "logout", "load_settings", "save_settings",
         "get_vpn_connector", "is_user_logged_in", "vpn_session_loaded", "server_list",
         "user_tier", "account_data", "account_name")
    assert "self.refresher" in inspect.getsource(ProtonVPNAPI.__init__), "ProtonVPNAPI.refresher gone"
    _async(ProtonVPNAPI, "login", "submit_2fa_code", "logout", "load_settings", "save_settings",
           "get_vpn_connector")
    assert "client_type_metadata" in inspect.signature(ProtonVPNAPI.__init__).parameters
    assert {f.name for f in dataclasses.fields(ClientTypeMetadata)} >= {"type"}


def test_login_result():
    assert {f.name for f in dataclasses.fields(LoginResult)} >= {"success", "authenticated", "twofa_required"}


def test_refresher():
    _has(VPNDataRefresher, "enable", "disable", "client_config", "set_error_callback",
         "force_refresh_certificate", "set_server_list_updated_callback", "set_server_loads_updated_callback")
    _async(VPNDataRefresher, "enable", "disable")


def test_connector():
    _has(VPNConnector, "connect", "disconnect", "register", "current_state", "is_connection_active",
         "get_vpn_server", "current_connection", "is_split_tunneling_available")
    _async(VPNConnector, "connect", "disconnect")
    params = inspect.signature(VPNConnector.connect).parameters
    assert "server" in params and "protocol" in params


def test_states_and_events():
    for name in ("Disconnected", "Connecting", "Connected", "Disconnecting", "Error"):
        assert hasattr(states, name), f"states.{name} missing"
    for name in ("Timeout", "AuthDenied", "TunnelSetupFailed", "DeviceDisconnected",
                 "ExpiredCertificate", "MaximumSessionsReached"):
        assert hasattr(events, name), f"events.{name} missing (error texts map it)"


def test_servers():
    _has(ServerList, "logicals", "get_fastest", "get_fastest_in_country", "get_by_name",
         "get_available_servers")
    _has(LogicalServer, "name", "exit_country", "entry_country", "features", "tier", "enabled",
         "load", "score", "city", "location", "host_country", "latitude", "longitude")
    for f in ("SECURE_CORE", "TOR", "P2P", "STREAMING"):
        assert hasattr(ServerFeatureEnum, f)
    assert hasattr(TierEnum, "FREE") and hasattr(TierEnum, "PLUS")
    assert get_country_name_by_code("CH")
    assert {f.name for f in dataclasses.fields(VPNLocation)} >= {"IP", "Country"}


def test_settings_fields():
    s = Settings.from_dict({})   # 6.x: sparse settings, no zero-argument constructor
    s.set_defaults(user_tier=2)
    for attr in ("protocol", "killswitch", "ipv6", "anonymous_crash_reports", "features"):
        assert hasattr(s, attr), f"Settings.{attr} missing"
    for attr in ("netshield", "port_forwarding", "vpn_accelerator", "moderate_nat", "split_tunneling"):
        assert hasattr(s.features, attr), f"Settings.features.{attr} missing"


def test_protocols_registered():
    """Every protocol offered in the UI must be known to Proton's backend registry."""
    from proton_vpn_qt.backend import PROTOCOLS
    try:
        registry = ProtonVPNAPI.create_registry() if hasattr(ProtonVPNAPI, "create_registry") else None
        if registry is None:
            pytest.skip("this Proton library has no create_registry; the protocols are checked elsewhere")
        known = {getattr(cls, "protocol", None) for cls in registry.iter(interface=__import__(
            "proton.vpn.connection", fromlist=["VPNConnection"]).VPNConnection)}
    except Exception as e:     # no system D-Bus or NetworkManager (a bare container)
        from gi.repository import GLib          # GLib.GError is named "Error" on some PyGObjects
        if not isinstance(e, GLib.Error) and type(e).__name__ != "VPNConnectionError":
            raise
        pytest.skip(f"NetworkManager's D-Bus is not reachable: {e}")
    if not known - {None}:
        pytest.skip("no usable backend: NetworkManager is not running (a bare container)")
    unknown = [v for v, _ in PROTOCOLS if v not in known]
    assert not unknown, f"UI offers protocols Proton no longer has: {unknown}"


def test_split_tunneling_and_dns():
    from proton.vpn.core.settings.custom_dns import CustomDNS, CustomDNSEntry
    from proton.vpn.core.settings.split_tunneling import (SplitTunneling, SplitTunnelingConfig,
                                                          SplitTunnelingMode)
    from proton.vpn.split_tunneling.interface import SplitTunneling as STClient
    assert {m.value for m in SplitTunnelingMode} >= {"exclude", "include"}
    st = SplitTunneling.from_dict(None)
    for attr in ("enabled", "mode", "exclude", "include"):
        assert hasattr(st, attr), f"SplitTunneling.{attr} missing"
    # 6.x: list settings are tuples, assigned whole (backend.setSplitApp / setSplitIps / setCustomDns)
    st.exclude.app_paths = ("/usr/bin/x",)
    st.exclude.ip_ranges = ("10.0.0.0/8",)
    assert st.exclude.app_paths == ("/usr/bin/x",) and isinstance(st.exclude, SplitTunnelingConfig)
    assert st.to_dict()["config_by_mode"]["exclude"]["ip_ranges"] == ["10.0.0.0/8"]
    dns = CustomDNS.from_dict(None)
    dns.ip_list, dns.enabled = (CustomDNSEntry.new_from_string("9.9.9.9"),), True
    assert dns.to_dict() == {"enabled": True, "ip_list": [{"ip": "9.9.9.9", "enabled": True}]}
    assert {f.name for f in dataclasses.fields(CustomDNSEntry)} >= {"ip"}
    assert inspect.iscoroutinefunction(STClient.get)
    src = inspect.getsource(VPNConnector)
    assert "self._split_tunneling" in src and "is_split_tunneling_available" in src, \
        "connector's split-tunneling attribute changed (splittunnel.attach_to_connector)"


def test_openvpn_parent_fix_dependencies():
    """nmfixes: NMClient can infer the physical parent connection, and Proton's OpenVPN class
    still lacks its own start_connection_async (if this fails, Proton fixed it: drop nmfixes)."""
    from proton.vpn.backend.networkmanager.core.nmclient import NMClient
    from proton.vpn.backend.networkmanager.protocol.openvpn.openvpn import OpenVPN
    from proton.vpn.backend.networkmanager.protocol.protun.protun import Protun
    assert "infer_parent_connection" in inspect.signature(NMClient.start_connection_async).parameters
    assert "start_connection_async" in Protun.__dict__
    import proton_vpn_qt.nmfixes  # noqa: F401  (module imports cleanly)
    if "start_connection_async" in OpenVPN.__dict__ and OpenVPN.start_connection_async.__doc__ and \
            "nmfixes" not in OpenVPN.start_connection_async.__doc__:
        raise AssertionError("Proton's OpenVPN now sets its own parent: remove src/proton_vpn_qt/nmfixes.py")


def test_failover_dependencies():
    """failover.vpn_server builds VPNServer itself and reads physical-server fields."""
    from proton.vpn.connection import ProtocolPorts, VPNServer
    from proton.vpn.session.servers.types import PhysicalServer
    params = set(inspect.signature(VPNServer).parameters)
    assert params >= {"server_ip", "openvpn_ports", "wireguard_ports", "domain", "x25519pk",
                      "server_id", "server_name", "has_ipv6_support", "label"}, params
    assert {"udp", "tcp", "tls"} <= set(inspect.signature(ProtocolPorts).parameters)
    _has(PhysicalServer, "entry_ip", "domain", "enabled", "label", "x25519_pk")
    _has(LogicalServer, "physical_servers", "id")


if __name__ == "__main__":
    import sys
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok    {name}")
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print(f"FAIL  {name}: {exc}")
    sys.exit(1 if failed else 0)


def test_openvpn_fix_still_has_what_it_patches():
    """nmfixes calls self.nm_client.start_connection_async on Proton's OpenVPN class."""
    from proton.vpn.backend.networkmanager.protocol.openvpn.openvpn import OpenVPN
    assert any("nm_client" in vars(c) for c in OpenVPN.__mro__), "OpenVPN lost nm_client"
