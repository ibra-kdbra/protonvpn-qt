"""Unit tests for VpnBackend (src/proton_vpn_qt/backend.py), fully offline.

Proton's API/connector, NetworkManager (nmcli via subprocess), the TCP probe, other-VPN
detection, QProcess and QDesktopServices are all faked (see tests/fakes.py). Config lives in
pytest's tmp_path through XDG_CONFIG_HOME.
"""
import subprocess
import sys
import time
import types

import pytest

from fakes import (FakeAPI, FakeDesktopServices, FakeQProcess, error_state, load_backend_module,
                   make_backend, state, vpn_conn, wait, write_app_config)
from PySide6.QtTest import QTest

NS = types.SimpleNamespace


# ── fixtures ────────────────────────────────────────────────────────────
@pytest.fixture
def build(tmp_path, monkeypatch):
    """build(api=None, wait_for="ready", **load_kw) -> a VpnBackend; all are shut down afterwards."""
    made = []
    nm = []
    # never run the real nmcli: default to "no connections" (tests may patch over this)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: nm.append(cmd) or NS(stdout="", returncode=0))

    def _build(api=None, wait_for="ready", **kw):
        bk = load_backend_module(tmp_path, monkeypatch, api=api, **kw)
        b = make_backend(bk, wait_for)
        b._bk = bk
        made.append(b)
        return b
    yield _build
    for b in made:
        b._retry_timer.stop()
        b._boot_timer.stop()
        if b._loop.loop.is_running():
            b.shutdown()


@pytest.fixture
def backend(build):
    return build()


@pytest.fixture
def toasts(backend):
    out = []
    backend.toast.connect(out.append)
    return out


def _connects(b):
    return b._api_fake.connector.connects


def _connect_and_wait(b, fn, *args, n=None):
    before = len(_connects(b))
    fn(*args)
    assert wait(lambda: len(_connects(b)) == (n if n is not None else before + 1)), "no connect happened"
    wait(lambda: b.serverName != "")
    return _connects(b)[-1]


# ── startup ─────────────────────────────────────────────────────────────
def test_signed_in_startup_reaches_ready_and_loads_everything(backend):
    api = backend._api_fake
    assert backend.phase == "ready"
    assert api.refresher.enabled == 1
    assert set(api.refresher.callbacks) == {"list", "loads", "error"}
    assert api.connector.sub is not None                 # state subscriber registered
    assert backend.countryCount == 2 and backend.serverCount == 8
    assert backend.protocol == "protun-udp"
    assert backend.connectionState == "disconnected"
    assert backend.homeCountry == "SE"                   # remembered while not connected


def test_signed_out_startup_goes_to_login(build):
    b = build(api=FakeAPI(logged_in=False), wait_for="login")
    assert b.phase == "login"
    assert b._api_fake.refresher.enabled == 0
    assert b.accountName == "" and b.isFree is True


def test_startup_timeout_while_signed_in_shows_problem_with_countdown(build):
    api = FakeAPI()
    api.connector_errors = [TimeoutError(), TimeoutError()]
    t0 = time.time()
    b = build(api=api, wait_for="problem")
    assert b.phase == "problem"
    assert "didn't answer in time" in b.problem and "TimeoutError" not in b.problem
    assert b.problemDetail.startswith("TimeoutError")
    assert abs(b.problemRetryAt - (t0 + 5) * 1000) < 3000      # first retry ~5 s out
    assert b._boot_timer.isActive() and b._boot_timer.interval() == 5000
    assert api.connector_calls == 1                            # nothing stale to clean: no 2nd try


def test_startup_problem_backoff_grows(build):
    api = FakeAPI()
    api.connector_errors = [TimeoutError()] * 10
    b = build(api=api, wait_for="problem")
    b.retryStartup()
    assert b.problemRetryAt == 0                              # a retry is running
    assert wait(lambda: b._boot_timer.isActive() and b._boot_timer.interval() == 10000)


def test_retry_startup_recovers_to_ready(build):
    api = FakeAPI()
    api.connector_errors = [TimeoutError()]
    b = build(api=api, wait_for="problem")
    assert not api.connector_errors                            # nothing stale, so no second try
    b.retryStartup()
    assert wait(lambda: b.phase == "ready" and b._settings is not None)
    assert not b._boot_timer.isActive()
    assert b._boot_retries == 0


def test_startup_timeout_cleans_stale_killswitch_then_succeeds(build, monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["nmcli", "-t"]:
            return NS(stdout="u1:pvpn-killswitch-ipv6:no\nu2:pvpn-killswitch-ipv6:yes\n"
                             "u3:Home WiFi:yes\nu4:pvpn-killswitch-ipv6:no\n")
        return NS(stdout="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    api = FakeAPI()
    api.connector_errors = [TimeoutError()]
    b = build(api=api)
    assert b.phase == "ready"
    deletes = [c for c in calls if c[:3] == ["nmcli", "connection", "delete"]]
    assert deletes == [["nmcli", "connection", "delete", "uuid", "u1"],
                       ["nmcli", "connection", "delete", "uuid", "u4"]]   # active one untouched
    assert api.connector_calls == 2


def test_clean_stale_killswitch_survives_missing_nmcli(build, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("nmcli")
    b = build()
    monkeypatch.setattr(subprocess, "run", boom)
    assert b._clean_stale_killswitch() == 0


def test_startup_failure_while_signed_out_shows_login_error(build):
    api = FakeAPI(logged_in=False)
    api.connector_errors = [RuntimeError("keyring locked")]
    b = build(api=api, wait_for="login")
    assert wait(lambda: b.error == "keyring locked")
    assert b.phase == "login" and not b._boot_timer.isActive()


@pytest.mark.parametrize("exc, words", [
    (TimeoutError(), "blocking Proton"),
    (ConnectionError("x"), "couldn't reach"),
    (RuntimeError("Network is unreachable"), "couldn't reach"),
    (RuntimeError("weird"), "didn't start properly"),
])
def test_plain_startup_error_texts(backend, exc, words):
    assert words in backend._plain_startup_error(exc)


def test_logout_from_problem_stops_boot_timer(build):
    api = FakeAPI()
    api.connector_errors = [TimeoutError()] * 3
    b = build(api=api, wait_for="problem")
    b.logout()
    assert not b._boot_timer.isActive()
    assert wait(lambda: b.phase == "login")


def test_refresher_failure_sets_error(build):
    api = FakeAPI()
    api.refresher.enable_exc = RuntimeError("api down")
    b = build(api=api, wait_for=None)
    assert wait(lambda: b.error == "api down")
    assert b.busy is False and b._settings is None


def test_settings_load_failure_sets_error(build):
    api = FakeAPI()
    api.settings_exc = RuntimeError("bad settings file")
    b = build(api=api, wait_for=None)
    assert wait(lambda: b.error == "bad settings file")
    assert b.protocol == "wireguard"                          # defaults shown


def test_server_updates_from_refresher_reload_countries(backend):
    api = backend._api_fake
    from fakes import logical
    api.server_list.logicals.append(logical("NL#1", "NL", 1.0, "10.0.3.1", "Amsterdam"))
    api.refresher.callbacks["loads"]()                        # emitted from the loop thread
    assert wait(lambda: backend.countryCount == 3)


def test_clear_error(backend):
    backend._set_error("x")
    backend.clearError()
    assert backend.error == ""


# ── auto-connect at start ───────────────────────────────────────────────
def test_autoconnect_fastest(build, tmp_path):
    write_app_config(tmp_path, {"autoConnect": "fastest"})
    b = build()
    assert wait(lambda: len(_connects(b)) == 1)
    assert _connects(b)[0][0] == "DE#191"                     # best score of all plain servers


def test_autoconnect_last_uses_first_recent(build, tmp_path):
    write_app_config(tmp_path, {"autoConnect": "last", "recents": [{"kind": "city", "cc": "AT", "city": "Graz"}]})
    b = build()
    assert wait(lambda: len(_connects(b)) == 1)
    assert _connects(b)[0][0] == "AT#300"


def test_autoconnect_uses_the_networks_preferred_protocol(build, tmp_path):
    """Auto-connect must wait for Proton's settings, or the per-network protocol is skipped
    and Proton silently connects with its default (seen live on 2026-10-19)."""
    write_app_config(tmp_path, {"autoConnect": "last", "recents": [{"kind": "country", "cc": "AT"}],
                                "netHealth": {"TestNet": {"cuts": {}, "preferred": "openvpn-udp"}}})
    b = build()
    assert wait(lambda: len(_connects(b)) == 1)
    assert _connects(b)[0][2] == "openvpn-udp"


def test_autoconnect_off_does_nothing(backend):
    QTest.qWait(100)
    assert _connects(backend) == []


# ── login / 2FA / logout / session expiry ───────────────────────────────
@pytest.fixture
def signed_out(build):
    b = build(api=FakeAPI(logged_in=False), wait_for="login")
    b._failed = []
    b.loginFailed.connect(b._failed.append)
    return b


def test_login_success_enters_ready(signed_out):
    b = signed_out
    b.login("  alice@proton.me ", "pw")
    assert wait(lambda: b.phase == "ready" and b._settings is not None)
    assert b._api_fake.login_calls == [("alice@proton.me", "pw")]
    assert b._failed == [] and b.accountName == "test" and b.planTitle == "Plus"


def test_login_wrong_password(signed_out):
    b = signed_out
    b._api_fake.login_result = NS(success=False, twofa_required=False)
    b.login("alice", "nope")
    assert wait(lambda: b._failed == ["Incorrect login credentials. Please try again."])
    assert b.phase == "login" and b.busy is False


def test_login_invalid_username(signed_out):
    b = signed_out
    b._api_fake.login_exc = ValueError("bad")
    b.login("", "pw")
    assert wait(lambda: b._failed == ["Enter a valid Proton username or email."])


def test_login_api_error_is_described(signed_out):
    b = signed_out
    err = RuntimeError("ignored")
    err.error = "Too many attempts"
    b._api_fake.login_exc = err
    b.login("alice", "pw")
    assert wait(lambda: b._failed == ["Too many attempts"])


def test_login_2fa_then_code(signed_out):
    b = signed_out
    b._api_fake.login_result = NS(success=False, twofa_required=True)
    b.login("alice", "pw")
    assert wait(lambda: b.phase == "twofa")
    b._api_fake.twofa_result = NS(success=False)
    b.submitTwoFactor(" 000000 ")
    assert wait(lambda: b._failed == ["Incorrect two-factor code."])
    assert b.phase == "twofa"
    b._api_fake.twofa_result = NS(success=True)
    b.submitTwoFactor("123456")
    assert wait(lambda: b.phase == "ready")
    assert b._api_fake.twofa_calls == ["000000", "123456"]


def test_login_human_verification_in_browser(signed_out, monkeypatch):
    """api-core 7: a CAPTCHA/email check comes back as a result, not an error. The app opens the
    page, then sends the verification: on a new login when not authenticated, else on its own."""
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    b = signed_out
    hv = NS(url="https://verify.proton.me/?methods=captcha", token="t", token_type="captcha")
    b._api_fake.login_result = NS(success=False, authenticated=False, twofa_required=False,
                                  human_verification_required=True, human_verification=hv)
    b.login("alice", "pw")
    assert wait(lambda: b.phase == "verify")
    assert opened == [hv.url] and b._failed == []
    b._api_fake.login_result = NS(success=True, twofa_required=False)
    b.continueVerification()
    assert wait(lambda: b.phase == "ready")
    assert b._api_fake.login_calls == [("alice", "pw"), ("alice", "pw", hv)] and b._pending is None


def test_human_verification_when_authenticated_then_2fa(signed_out, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: None)
    b = signed_out
    hv = NS(url="https://verify.proton.me/", token="t", token_type="ownership-email")
    b._api_fake.login_result = NS(success=False, authenticated=True, twofa_required=False,
                                  human_verification_required=True, human_verification=hv)
    b.login("alice", "pw")
    assert wait(lambda: b.phase == "verify")
    b._api_fake.login_result = NS(success=False, twofa_required=True)
    b.continueVerification()
    assert wait(lambda: b.phase == "twofa")
    assert b._api_fake.hv_submits == [hv] and len(b._api_fake.login_calls) == 1


def test_refused_verification_goes_back_to_sign_in(signed_out, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: None)
    b = signed_out
    b._api_fake.login_result = NS(success=False, authenticated=False, twofa_required=False,
                                  human_verification_required=True, human_verification=None)
    b.login("alice", "pw")
    assert wait(lambda: b._failed == ["The verification was not accepted. Sign in again."])
    assert b.phase == "login" and b._pending is None


def test_2fa_api_error(signed_out):
    b = signed_out
    b._api_fake.twofa_exc = RuntimeError("expired")
    b.submitTwoFactor("1")
    assert wait(lambda: b._failed == ["expired"])


def test_cancel_two_factor_logs_out(signed_out):
    b = signed_out
    b._set_phase("twofa")
    b.cancelTwoFactor()
    assert wait(lambda: b.phase == "login")
    assert b._api_fake.logouts == 1


def test_logout_resets_ui(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend.logout()
    assert wait(lambda: backend.phase == "login")
    assert backend.connectionState == "disconnected"
    assert backend.countryCount == 0 and backend.busy is False


def test_session_expired_signs_out(backend, toasts):
    from proton.session.exceptions import ProtonAPIAuthenticationNeeded
    backend._api_fake.refresher.callbacks["error"](ProtonAPIAuthenticationNeeded(401, {}, {"Code": 401, "Error": "x"}))
    assert wait(lambda: backend.phase == "login")
    assert any("session expired" in t for t in toasts)


def test_other_refresher_errors_are_only_logged(backend, toasts):
    backend._on_refresh_error(RuntimeError("blip"))
    QTest.qWait(50)
    assert backend.phase == "ready" and toasts == []


def test_logout_cancels_pending_reconnect(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._schedule_retry("Timeout")
    assert backend._retry_timer.isActive()
    backend.logout()
    assert wait(lambda: backend.phase == "login")
    assert not backend._retry_timer.isActive()


def test_login_errors_are_translated(signed_out, monkeypatch):
    b = signed_out
    monkeypatch.setattr(b._bk, "tr", lambda s: "T:" + s)
    b._api_fake.login_result = NS(success=False, twofa_required=False)
    b.login("alice", "nope")
    assert wait(lambda: b._failed)
    assert b._failed[0].startswith("T:")


# ── account properties ──────────────────────────────────────────────────
def test_account_properties(backend):
    assert backend.accountName == "test"
    assert backend.planTitle == "Plus"
    assert backend.isFree is False
    assert backend.publicIp == "203.0.113.7" and backend.publicCountry == "se"
    pins = backend.pins
    assert {p["code"] for p in pins} == {"AT", "DE"}


def test_account_properties_without_location(backend):
    backend._api_fake.account_data = NS(plan_title=None, location=None)
    assert backend.publicIp == "" and backend.publicCountry == ""
    assert backend.planTitle == "Free"


def test_free_tier_is_free(build):
    b = build(api=FakeAPI(tier=0))
    assert b.isFree is True


# ── settings ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("key, value, getter, expected", [
    ("protocol", "openvpn-tcp", lambda s: s.protocol, "openvpn-tcp"),
    ("killswitch", 2, lambda s: s.killswitch, 2),
    ("netshield", 2, lambda s: s.features.netshield, 2),
    ("portForwarding", True, lambda s: s.features.port_forwarding, True),
    ("vpnAccelerator", False, lambda s: s.features.vpn_accelerator, False),
    ("moderateNat", True, lambda s: s.features.moderate_nat, True),
    ("ipv6", False, lambda s: s.ipv6, False),
    ("crashReports", False, lambda s: s.anonymous_crash_reports, False),
])
def test_set_setting_each_key_saves(backend, key, value, getter, expected):
    seen = []
    backend.settingsChanged.connect(lambda: seen.append(1))
    backend.setSetting(key, value)
    assert getter(backend._settings) == expected
    assert seen
    assert wait(lambda: len(backend._api_fake.saved) == 1)


def test_setting_properties_reflect_settings(backend):
    s = backend._settings
    s.killswitch, s.features.netshield, s.features.port_forwarding = 1, 2, True
    s.features.moderate_nat, s.ipv6, s.anonymous_crash_reports = True, False, False
    assert (backend.killswitch, backend.netshield, backend.portForwarding) == (1, 2, True)
    assert (backend.moderateNat, backend.ipv6, backend.crashReports, backend.vpnAccelerator) == (True, False, False, True)


def test_unknown_setting_is_ignored(backend):
    backend.setSetting("bogus", 1)
    QTest.qWait(50)
    assert backend._api_fake.saved == []


def test_set_setting_before_settings_loaded_is_ignored(backend):
    backend._settings = None
    backend.setSetting("ipv6", False)
    QTest.qWait(50)
    assert backend._api_fake.saved == []


@pytest.mark.parametrize("key", ["protocol", "killswitch"])
def test_protocol_and_killswitch_need_disconnect_first(backend, toasts, key):
    backend._api_fake.connector.active = True
    before = (backend._settings.protocol, backend._settings.killswitch)
    backend.setSetting(key, "openvpn-udp" if key == "protocol" else 1)
    assert (backend._settings.protocol, backend._settings.killswitch) == before
    assert toasts == ["Disconnect first to change this setting."]
    QTest.qWait(50)
    assert backend._api_fake.saved == []


def test_other_settings_while_connected_say_reconnect(backend, toasts):
    backend._api_fake.connector.active = True
    backend.setSetting("netshield", 1)
    assert wait(lambda: "Saved. Some changes apply after you reconnect." in toasts)


def test_save_failure_sets_error(backend):
    backend._api_fake.save_exc = RuntimeError("disk full")
    backend.setSetting("ipv6", False)
    assert wait(lambda: backend.error == "disk full")


def test_killswitch_turns_split_tunneling_off(backend, toasts):
    backend._settings.features.split_tunneling.enabled = True
    backend.setSetting("killswitch", 1)
    assert backend._settings.features.split_tunneling.enabled is False
    assert any("kill switch" in t for t in toasts)
    assert backend._settings.killswitch == 1


def test_killswitch_off_keeps_split_tunneling(backend, toasts):
    backend._settings.features.split_tunneling.enabled = True
    backend.setSetting("killswitch", 0)
    assert backend._settings.features.split_tunneling.enabled is True and toasts == []


def test_openvpn_turns_split_tunneling_off_but_wireguard_keeps_it(backend, toasts):
    st = backend._settings.features.split_tunneling
    st.enabled = True
    backend.setSetting("protocol", "protun-tls")       # a "protun-" protocol: still compatible
    assert st.enabled is True
    backend.setSetting("protocol", "openvpn-udp")
    assert st.enabled is False
    assert any("needs WireGuard or Smart" in t for t in toasts)


def test_custom_dns_valid_list(backend):
    backend.setCustomDns(True, "9.9.9.9; 2620:fe::fe  1.1.1.1")
    assert backend.customDns is True
    assert backend.customDnsList == "9.9.9.9, 2620:fe::fe, 1.1.1.1"
    assert wait(lambda: len(backend._api_fake.saved) == 1)


def test_custom_dns_rejects_bad_entries(backend, toasts):
    backend.setCustomDns(True, "9.9.9.9, dns.google, 300.1.1.1")
    assert toasts == ["Not an IP address: dns.google, 300.1.1.1"]
    assert backend.customDns is False
    QTest.qWait(50)
    assert backend._api_fake.saved == []


def test_custom_dns_needs_at_least_one(backend, toasts):
    backend.setCustomDns(True, "  ")
    assert toasts and "at least one DNS" in toasts[0]
    assert backend.customDns is False


def test_custom_dns_turns_netshield_off(backend, toasts):
    backend._settings.features.netshield = 2
    backend.setCustomDns(True, "9.9.9.9")
    assert backend.netshield == 0
    assert any("NetShield turned off" in t for t in toasts)


def test_custom_dns_disable_keeps_netshield(backend, toasts):
    backend._settings.features.netshield = 1
    backend.setCustomDns(False, "")
    assert backend.netshield == 1 and backend.customDns is False and toasts == []


def test_custom_dns_without_settings_is_ignored(backend):
    backend._settings = None
    backend.setCustomDns(True, "9.9.9.9")
    assert backend.customDns is False


def test_netshield_turns_custom_dns_off(backend):
    backend.setCustomDns(True, "9.9.9.9")
    backend.setSetting("netshield", 1)
    assert not (backend.customDns and backend.netshield)


# ── split tunneling ─────────────────────────────────────────────────────
@pytest.fixture
def split_daemon(monkeypatch):
    import proton_vpn_qt.splittunnel as stmod
    calls = {"start": 0, "attach": 0, "ok": True}

    async def start_daemon():
        calls["start"] += 1
        return True

    async def attach_to_connector(conn, attempts=20):
        calls["attach"] += 1
        if calls["ok"]:
            conn.is_split_tunneling_available = True
        return calls["ok"]
    monkeypatch.setattr(stmod, "start_daemon", start_daemon)
    monkeypatch.setattr(stmod, "attach_to_connector", attach_to_connector)
    monkeypatch.setattr(stmod, "installed_apps", lambda: [
        {"name": "Firefox", "path": "/usr/bin/firefox", "icon": "firefox"},
        {"name": "Steam", "path": "/usr/bin/steam", "icon": "steam"}])
    return calls


def test_enable_split_tunneling_fixes_protocol_and_killswitch(backend, toasts, split_daemon):
    s = backend._settings
    s.protocol, s.killswitch = "openvpn-udp", 1
    backend.setSplitTunneling(True)
    assert wait(lambda: backend.splitTunneling)
    assert s.protocol == "protun-smart" and s.killswitch == 0
    assert toasts[0] == "Split tunneling on: protocol set to Smart, kill switch turned off."
    assert split_daemon == {"start": 1, "attach": 1, "ok": True}
    assert backend.splitReady is True and backend.splitStarting is False
    assert wait(lambda: len(backend._api_fake.saved) == 1)


def test_enable_split_tunneling_when_daemon_already_attached(backend, toasts, split_daemon):
    backend._api_fake.connector.is_split_tunneling_available = True
    backend.setSplitTunneling(True)
    assert backend.splitTunneling is True and toasts == []
    assert split_daemon["start"] == 0


def test_split_daemon_failure_keeps_it_off(backend, toasts, split_daemon):
    split_daemon["ok"] = False
    backend.setSplitTunneling(True)
    assert wait(lambda: any("could not start" in t for t in toasts))
    assert backend.splitTunneling is False and backend.splitStarting is False


def test_enable_split_while_connected_with_openvpn_is_refused(backend, toasts, split_daemon):
    backend._settings.protocol = "openvpn-udp"
    backend._api_fake.connector.active = True
    backend.setSplitTunneling(True)
    assert toasts and toasts[0].startswith("Disconnect first")
    assert backend.splitTunneling is False and split_daemon["start"] == 0


def test_disable_split_tunneling(backend):
    backend._settings.features.split_tunneling.enabled = True
    backend.setSplitTunneling(False)
    assert backend.splitTunneling is False
    assert wait(lambda: len(backend._api_fake.saved) == 1)


def test_split_settings_loaded_on_start_start_daemon(build, split_daemon):
    api = FakeAPI()
    api.settings.features.split_tunneling.enabled = True
    b = build(api=api)
    assert wait(lambda: split_daemon["attach"] == 1)
    assert wait(lambda: b.splitReady)


def test_split_mode_apps_and_ips(backend, split_daemon):
    backend.setSplitMode("include")
    assert backend.splitMode == "include"
    backend.setSplitApp("/usr/bin/firefox", True)
    backend.setSplitApp("/usr/bin/firefox", True)               # no duplicate
    backend.setSplitApp("/opt/tool/run", True)
    assert backend._split_cfg().app_paths == ("/usr/bin/firefox", "/opt/tool/run")
    apps = backend.installedApps()
    assert [a["chosen"] for a in apps] == [True, False]
    labels = backend.splitApps
    assert labels[0]["name"] == "Firefox" and labels[1]["name"] == "run"
    backend.setSplitApp("/usr/bin/firefox", False)
    assert backend._split_cfg().app_paths == ("/opt/tool/run",)
    backend.setSplitIps("10.0.0.0/8; 192.168.1.5 , 2001:db8::/32")
    assert backend.splitIps == "10.0.0.0/8, 192.168.1.5/32, 2001:db8::/32"
    assert backend._settings.features.split_tunneling.exclude.ip_ranges == ()   # the other mode untouched


def test_split_ips_rejects_garbage(backend, toasts):
    backend.setSplitIps("10.0.0.0/8, nonsense")
    assert toasts == ["Not an IP address or range: nonsense"]
    assert backend.splitIps == ""


def test_installed_apps_discovery_failure(backend, monkeypatch):
    import proton_vpn_qt.splittunnel as stmod

    def boom():
        raise OSError("no apps dir")
    monkeypatch.setattr(stmod, "installed_apps", boom)
    assert backend.installedApps() == []


def test_split_slots_without_settings_are_noops(backend):
    backend._settings = None
    backend.setSplitTunneling(True)
    backend.setSplitMode("include")
    backend.setSplitApp("/x", True)
    backend.setSplitIps("1.2.3.4")
    assert backend.splitApps == [] and backend.splitIps == "" and backend.splitMode == "exclude"


# ── app settings ────────────────────────────────────────────────────────
def test_app_settings(backend):
    changed = []
    backend.appSettingsChanged.connect(lambda: changed.append(1))
    assert backend.themeMode == "dark" and backend.notificationsEnabled is True
    backend.setAppSetting("theme", "light")
    backend.setAppSetting("notifications", False)
    backend.setAppSetting("autoConnect", "fastest")
    backend.setAppSetting("startMinimized", True)
    assert backend.themeMode == "light" and backend.notificationsEnabled is False
    assert backend.autoConnect == "fastest" and backend.startMinimized is True
    assert len(changed) == 4
    import json
    saved = json.loads(backend._cfg.path.read_text())
    assert saved["theme"] == "light" and saved["autoConnect"] == "fastest"


def test_language_setting_requests_switch(backend):
    asked = []
    backend.languageRequested.connect(asked.append)
    assert backend.language == "system"
    backend.setAppSetting("language", "de")
    assert asked == ["de"] and backend.language == "de"


def test_launch_at_login_writes_autostart_in_tmp(backend, tmp_path):
    assert backend.launchAtLogin is False
    backend.setAppSetting("launchAtLogin", True)
    entry = tmp_path / "autostart" / "proton-vpn-qt.desktop"
    assert entry.exists() and "--start-minimized" in entry.read_text()
    assert backend.launchAtLogin is True
    backend.setAppSetting("launchAtLogin", False)
    assert not entry.exists() and backend.launchAtLogin is False


def test_unknown_app_setting_is_not_stored(backend):
    backend.setAppSetting("evil", "x")
    assert backend._cfg.get("evil") is None


# ── recents ─────────────────────────────────────────────────────────────
def test_recents_are_added_newest_first_with_titles(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    _connect_and_wait(backend, backend.connectCity, "AT", "Graz")
    _connect_and_wait(backend, backend.quickConnect)
    _connect_and_wait(backend, backend.connectServer, "DE#191")
    _connect_and_wait(backend, backend.connectSecureCore, "AT")
    rec = backend.recents
    assert [r["kind"] for r in rec] == ["securecore", "server", "fastest", "city", "country"]
    assert rec[0] == {"kind": "securecore", "cc": "AT", "title": "Austria", "subtitle": "Secure Core"}
    assert rec[1]["title"] == "Germany" and rec[1]["subtitle"] == "DE#191"
    assert rec[2]["title"] == "Fastest country" and rec[2]["subtitle"] == "Quick connect"
    assert rec[3]["subtitle"] == "Graz"
    assert rec[4]["subtitle"] == "Fastest server"


def test_recents_dedupe_and_limit(backend):
    for _ in range(2):
        _connect_and_wait(backend, backend.connectCountry, "AT")
    assert len(backend.recents) == 1
    cfg = backend._cfg
    for i in range(12):
        cfg.add_recent({"kind": "server", "cc": "AT", "name": f"AT#{i}"})
    assert len(backend.recents) == 8 and backend.recents[0]["subtitle"] == "AT#11"


def test_remove_recent(backend):
    cfg = backend._cfg
    cfg.add_recent({"kind": "country", "cc": "AT"})
    cfg.add_recent({"kind": "country", "cc": "DE"})
    backend.removeRecent(0)
    assert [r["cc"] for r in backend.recents] == ["AT"]
    backend.removeRecent(7)                                    # out of range: nothing
    assert len(backend.recents) == 1


@pytest.mark.parametrize("entry, server", [
    ({"kind": "fastest"}, "DE#191"),
    ({"kind": "country", "cc": "AT"}, "AT#41"),
    ({"kind": "city", "cc": "AT", "city": "Graz"}, "AT#300"),
    ({"kind": "securecore", "cc": "AT"}, "CH-AT#1"),
    ({"kind": "server", "cc": "AT", "name": "AT#214"}, "AT#214"),
])
def test_connect_recent_each_kind(backend, entry, server):
    backend._cfg.set("recents", [entry])
    assert _connect_and_wait(backend, backend.connectRecent, 0)[0] == server


def test_connect_recent_profile(backend):
    pid = backend.saveProfile({"name": "Work", "target": "country", "cc": "DE"})
    backend._cfg.set("recents", [{"kind": "profile", "cc": "DE", "name": "Work", "profile": pid}])
    assert _connect_and_wait(backend, backend.connectRecent, 0)[0] == "DE#191"
    assert backend.recents[0]["title"] == "Work"
    assert backend.recents[0]["subtitle"] == "Profile · Germany"


def test_connect_recent_out_of_range(backend):
    backend.connectRecent(3)
    backend.connectRecent(-1)
    QTest.qWait(50)
    assert _connects(backend) == []


def test_recent_titles_follow_translation(backend, monkeypatch):
    backend._cfg.add_recent({"kind": "fastest"})
    monkeypatch.setattr(backend._bk, "tr", lambda s: "X:" + s)
    assert backend.recents[0]["title"] == "X:Fastest country"


# ── profiles ────────────────────────────────────────────────────────────
def test_save_profile_requires_name(backend, toasts):
    assert backend.saveProfile({"name": "  "}) == ""
    assert toasts == ["Give the profile a name."]
    assert backend.profiles == []


def test_save_update_delete_profile(backend):
    pid = backend.saveProfile({"name": "Games", "target": "city", "cc": "AT", "city": "Graz",
                               "protocol": "protun-tls", "netshield": 2, "subtitle": "drop me"})
    assert pid
    p = backend.profiles[0]
    assert p["subtitle"] == "Austria · Graz"
    assert p["extra"] == "Stealth · NetShield: ads & trackers"
    stored = backend._cfg.get("profiles")[0]
    assert "subtitle" not in stored and "extra" not in stored
    assert backend.saveProfile(dict(p, name="Games 2")) == pid      # same id = update
    assert len(backend.profiles) == 1 and backend.profiles[0]["name"] == "Games 2"
    backend.deleteProfile(pid)
    assert backend.profiles == []


@pytest.mark.parametrize("prof, subtitle", [
    ({"target": "fastest"}, "Fastest country"),
    ({"target": "country", "cc": "DE"}, "Germany"),
    ({"target": "server", "server": "AT#41"}, "AT#41"),
    ({"target": "securecore", "cc": "AT"}, "Secure Core · Austria"),
    ({"target": "p2p"}, "Fastest P2P server"),
    ({"target": "p2p", "cc": "DE"}, "Fastest P2P server · Germany"),
    ({"target": "nonsense"}, ""),
])
def test_profile_subtitles(backend, prof, subtitle):
    backend.saveProfile(dict(prof, name="P"))
    assert backend.profiles[0]["subtitle"] == subtitle
    assert backend.profiles[0]["extra"] == ""


def test_connect_profile_forces_protocol_and_netshield(backend):
    pid = backend.saveProfile({"name": "S", "target": "server", "server": "AT#214",
                               "protocol": "openvpn-tcp", "netshield": 1})
    name, ip, proto = _connect_and_wait(backend, backend.connectProfile, pid)
    assert (name, proto) == ("AT#214", "openvpn-tcp")
    assert backend._settings.features.netshield == 1
    assert wait(lambda: len(backend._api_fake.saved) == 1)
    assert backend._spec_protocol == "openvpn-tcp"
    assert backend._cfg.get("recents")[0]["kind"] == "profile"


def test_connect_profile_unknown_or_missing_server(backend):
    backend.connectProfile("nope")
    pid = backend.saveProfile({"name": "Gone", "target": "server", "server": "XX#1"})
    backend.connectProfile(pid)
    QTest.qWait(100)
    assert _connects(backend) == []


def test_connect_profile_fastest_uses_settings_protocol(backend):
    pid = backend.saveProfile({"name": "F", "target": "fastest", "netshield": -1})
    assert _connect_and_wait(backend, backend.connectProfile, pid)[2] == "protun-udp"
    QTest.qWait(50)
    assert backend._api_fake.saved == []                       # netshield untouched


def test_profile_subtitles_are_translated(backend, monkeypatch):
    backend.saveProfile({"name": "P", "target": "fastest"})
    monkeypatch.setattr(backend._bk, "tr", lambda s: "X:" + s)
    assert backend.profiles[0]["subtitle"].startswith("X:")


def test_country_and_city_options(backend):
    assert backend.countryOptions() == [{"code": "AT", "name": "Austria"}, {"code": "DE", "name": "Germany"}]
    assert backend.cityOptions("at") == ["Graz", "Vienna"]
    backend.showCities("AT")
    assert backend.cities.country == "AT" and backend.cities.rowCount() > 0
    backend._api_fake.vpn_session_loaded = False
    assert backend.cityOptions("AT") == []


# ── connecting ──────────────────────────────────────────────────────────
def test_quick_connect(backend):
    name, ip, proto = _connect_and_wait(backend, backend.quickConnect)
    assert (name, ip, proto) == ("DE#191", "10.0.1.191", "protun-udp")
    assert backend.serverName == "DE#191" and backend.countryCode == "DE"
    assert backend.cityName == "Frankfurt" and backend.serverLoad == 55


def test_connect_country_and_city(backend):
    assert _connect_and_wait(backend, backend.connectCountry, "at")[0] == "AT#41"
    assert _connect_and_wait(backend, backend.connectCity, "AT", "Graz")[0] == "AT#300"


def test_connect_secure_core(backend):
    name, *_ = _connect_and_wait(backend, backend.connectSecureCore, "AT")
    assert name == "CH-AT#1"
    assert backend.secureCore is True and backend.entryCountry == "CH"


def test_secure_core_refused_on_free_plan(build):
    b = build(api=FakeAPI(tier=0))
    got = []
    b.toast.connect(got.append)
    b.connectSecureCore("AT")
    QTest.qWait(100)
    assert got == ["Secure Core needs a Proton VPN Plus plan."] and _connects(b) == []


def test_connect_server_by_name(backend):
    assert _connect_and_wait(backend, backend.connectServer, "AT#155")[:2] == ("AT#155", "10.0.0.155")


def test_connect_unknown_server_does_nothing(backend):
    backend.connectServer("ZZ#9")
    QTest.qWait(100)
    assert _connects(backend) == [] and backend.connectionState == "disconnected"


def test_connect_server_lookup_error_is_shown(backend):
    backend._api_fake.server_list.raise_on_lookup = RuntimeError("list broken")
    backend.connectServer("AT#41")
    assert backend.error == "list broken"


def test_connecting_state_is_shown_immediately(backend):
    backend.connectCountry("AT")
    assert backend.connectionState == "connecting" and backend.countryCode == "AT"
    assert backend.userDisconnected is False


def test_no_candidates_is_an_error(backend):
    backend.connectCountry("ZZ")
    assert wait(lambda: backend.connectionState == "error")
    assert backend.connectionError == "No available server for that choice."
    assert backend.error == backend.connectionError
    assert not backend._retry_timer.isActive()


def test_no_candidates_mentions_skipped_servers(backend):
    for ip in ("10.0.1.191",):
        backend._blocks.block(ip)
    backend.connectCountry("DE")
    assert wait(lambda: backend.connectionState == "error")
    assert "reset them in Settings" in backend.connectionError


def test_offline_schedules_retry(backend):
    backend._reach_fake["set"] = set()
    backend.connectCountry("AT")
    assert wait(lambda: backend._retry_timer.isActive())
    assert "Retrying in 2 s (1/5)" in backend.connectionError


def test_disconnect(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend.disconnect()
    assert backend.connectionState == "disconnecting" and backend.userDisconnected is True
    assert wait(lambda: backend._api_fake.connector.disconnects == 1)
    assert backend._api_fake.connector.active is False


def test_disconnect_failure_is_reported(backend):
    backend._api_fake.connector.disconnect_exc = RuntimeError("nm busy")
    backend.disconnect()
    assert wait(lambda: backend.error == "nm busy")


def test_connect_another_widens_named_server_to_country(backend):
    _connect_and_wait(backend, backend.connectServer, "AT#41")
    name, *_ = _connect_and_wait(backend, backend.connectAnother)
    assert name != "AT#41" and name.startswith("AT#")
    assert backend._spec == {"kind": "country", "cc": "AT"}
    assert backend.blockedCount == 1


def test_connect_another_without_previous_choice_is_fastest(backend):
    _connect_and_wait(backend, backend.connectAnother)
    assert backend._spec == {"kind": "fastest"}


def test_retry_same_without_choice_quick_connects(backend):
    assert _connect_and_wait(backend, backend.retrySame)[0] == "DE#191"


def test_failover_disconnects_live_tunnel_first(backend):
    conn = backend._api_fake.connector
    _connect_and_wait(backend, backend.connectCountry, "AT")
    assert conn.active
    _connect_and_wait(backend, backend.connectAnother)
    assert conn.disconnects == 1


def test_connect_logical_helper(backend):
    backend._connect_logical(None)
    lg = backend._api_fake.server_list.get_by_name("DE#191")
    assert _connect_and_wait(backend, backend._connect_logical, lg)[0] == "DE#191"


# ── other VPN ───────────────────────────────────────────────────────────
def test_other_vpn_blocks_connecting(build):
    b = build(other_vpn="Windscribe")
    got = []
    b.toast.connect(got.append)
    b.quickConnect()
    QTest.qWait(100)
    assert b.otherVpn == "Windscribe"
    assert _connects(b) == [] and "Windscribe is connected" in got[0]
    b._vpn_fake["name"] = ""
    _connect_and_wait(b, b.quickConnect)


def test_other_vpn_not_reported_while_proton_is_up(backend):
    backend._vpn_fake["name"] = "NordVPN"
    backend._conn["state"] = "connected"
    backend._check_other_vpn()
    assert backend.otherVpn == ""
    backend._conn["state"] = "disconnected"
    backend._check_other_vpn()
    assert backend.otherVpn == "NordVPN"


def test_home_country_not_learned_through_other_vpn(build):
    b = build(other_vpn="Mullvad")
    QTest.qWait(50)
    assert b.homeCountry == ""


# ── state handling ──────────────────────────────────────────────────────
def test_connected_state_fills_the_ui(backend):
    st = state("connected", conn=vpn_conn("AT#214", "10.0.0.214", "protun-tls"), port=51234)
    backend._on_state(st)
    assert backend.connectionState == "connected"
    assert backend.serverName == "AT#214" and backend.countryCode == "AT" and backend.cityName == "Vienna"
    assert backend.protocolName == "Stealth" and backend.forwardedPort == 51234
    assert backend._target_ip == "10.0.0.214" and backend._protocol == "protun-tls"
    assert backend._netkey == "TestNet"
    assert backend._clock.isActive() and backend._watchdog.isActive()
    assert backend.sessionTime == "00:00:00"
    backend._connected_at -= 3725
    assert backend.sessionTime == "01:02:05"


def test_state_from_signal_thread_is_queued(backend):
    backend._api_fake.connector.sub.status_update(state("connected", conn=vpn_conn()))
    assert wait(lambda: backend.connectionState == "connected")


def test_unknown_protocol_name_passes_through(backend):
    backend._on_state(state("connected", conn=vpn_conn(protocol="future-proto")))
    assert backend.protocolName == "future-proto"


def test_disconnected_state_stops_timers(backend):
    backend._on_state(state("connected", conn=vpn_conn()))
    backend._on_state(state("disconnected"))
    assert backend.connectionState == "disconnected" and backend.sessionTime == ""
    assert not backend._clock.isActive() and not backend._watchdog.isActive()
    assert backend.forwardedPort == 0


def test_disconnecting_with_reconnection_shows_connecting(backend):
    backend._on_state(state("disconnecting", reconnection=vpn_conn()))
    assert backend.connectionState == "connecting"
    backend._on_state(state("disconnecting"))
    assert backend.connectionState == "disconnecting"


def test_connecting_state(backend):
    backend._on_state(state("connecting", conn=vpn_conn("DE#191", "10.0.1.191")))
    assert backend.connectionState == "connecting" and backend.serverName == "DE#191"


@pytest.mark.parametrize("event, text", [
    ("Timeout", "The connection timed out."),
    ("AuthDenied", "The server refused the connection."),
    ("TunnelSetupFailed", "The VPN tunnel could not be set up."),
    ("DeviceDisconnected", "The network device disconnected."),
    ("ExpiredCertificate", "The connection certificate expired; reconnecting."),
    ("MaximumSessionsReached", "You reached the maximum number of VPN connections for your plan."),
    ("UnexpectedError", "The connection failed."),
])
def test_error_texts(backend, event, text):
    backend._on_state(error_state(event))                       # no target chosen: no retry
    assert backend.connectionState == "error"
    assert backend.connectionError == text
    assert not backend._retry_timer.isActive()


def test_error_text_without_event(backend):
    assert backend._error_text(None) == "The connection failed."


def test_error_while_connected_fails_over(backend, toasts):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._on_state(state("connected", conn=vpn_conn()))
    backend._on_state(error_state("Timeout"))
    assert backend.connectionError == "Switching to another server…"
    assert "AT#41 stopped answering. Trying another server…" in toasts
    assert backend._blocks.is_blocked("10.0.0.41")
    assert wait(lambda: len(_connects(backend)) == 2)
    assert _connects(backend)[1][0] == "AT#107"


def test_device_disconnected_uses_backoff_retry(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._connected_at = time.time() - 600          # it had been up for 10 minutes
    backend._on_state(error_state("DeviceDisconnected"))
    assert backend._retry_timer.isActive() and backend._retry_timer.interval() == 2000
    assert backend.connectionError.endswith("Retrying in 2 s (1/5).")
    assert backend._blocks.count() == 0


def test_retry_backoff_and_limit(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    delays = []
    for _ in range(7):
        backend._conn["errorText"] = ""
        backend._retry_timer.stop()
        backend._schedule_retry("Timeout")
        delays.append(backend._retry_timer.interval() if backend._retry_timer.isActive() else None)
    assert delays == [2000, 4000, 8000, 16000, 32000, None, None]
    assert backend._retries == backend.MAX_RETRIES


def test_offline_network_is_retried_forever(backend):
    """A 4G blackout longer than the backoff must not leave the VPN down for good."""
    _connect_and_wait(backend, backend.connectCountry, "AT")
    delays = []
    for _ in range(8):
        backend._retry_timer.stop()
        backend._schedule_retry("NoServerReachable")
        delays.append(backend._retry_timer.interval() if backend._retry_timer.isActive() else None)
    off = backend.OFFLINE_RETRY_S * 1000
    assert delays == [2000, 4000, 8000, 16000, 32000, off, off, off]


def test_retry_fires_and_reconnects_same_choice(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._schedule_retry("Timeout")
    backend._retry_timer.setInterval(10)
    backend._retry_timer.start()
    assert wait(lambda: len(_connects(backend)) == 2)
    assert _connects(backend)[1][0] == "AT#41"


@pytest.mark.parametrize("event", ["MaximumSessionsReached", "AuthDenied"])
def test_non_retryable_errors_are_not_retried(backend, event):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._on_state(error_state(event))
    assert not backend._retry_timer.isActive() and backend._retries == 0
    QTest.qWait(900)
    assert len(_connects(backend)) == 1


def test_expired_certificate_refreshes_and_reconnects(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._on_state(error_state("ExpiredCertificate"))
    assert wait(lambda: backend._api_fake.refresher.cert_refreshes == 1)
    assert wait(lambda: len(_connects(backend)) == 2)


def test_sync_certificate_refresh_also_works(backend):
    backend._api_fake.refresher.force_refresh_certificate = lambda: None
    fut = backend._run(backend._force_cert_refresh)
    assert fut.result(timeout=2) is None


def test_failover_off_retries_instead(backend):
    backend.setAutoFailover(False)
    assert backend.autoFailover is False
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._on_state(error_state("Timeout"))
    assert backend._retry_timer.isActive() and backend._blocks.count() == 0


def test_user_disconnect_suppresses_error_handling(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend.disconnect()
    backend._on_state(error_state("Timeout"))
    assert not backend._retry_timer.isActive() and backend._blocks.count() == 0


def test_too_many_failovers_stops(backend, toasts):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._failures = [time.time()] * backend.MAX_FAILOVERS
    backend._failover("Timeout")
    assert backend.connectionError.startswith("Tried 6 servers in 10 minutes")
    QTest.qWait(1000)
    assert len(_connects(backend)) == 1 and toasts == []


def test_old_failures_do_not_count(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._failures = [time.time() - 700] * 10
    backend._failover("Timeout")
    assert len(backend._failures) == 1
    assert wait(lambda: len(_connects(backend)) == 2)


def test_protocol_switch_toast(backend, toasts):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._health.cut("TestNet", "protun-udp")              # one earlier cut + this one = 2
    backend._failover("Stalled")
    assert "WireGuard (UDP) keeps getting cut off on this network. Switching to Stealth." in toasts
    assert wait(lambda: len(_connects(backend)) == 2)
    assert _connects(backend)[1][2] == "protun-tls"


def test_reset_failover(backend, toasts):
    backend._blocks.block("1.2.3.4")
    backend._health.held("TestNet", "protun-tls")
    backend._netkey = "TestNet"
    assert backend.networkProtocol == "Stealth" and backend.networkName == "TestNet"
    backend.resetFailover()
    assert backend.blockedCount == 0 and backend.networkProtocol == ""
    assert toasts and "reset" in toasts[-1]


# ── protocol choice (ProtocolHealth integration) ────────────────────────
def test_protocol_for(backend):
    backend._netkey = "TestNet"
    assert backend._protocol_for("openvpn-tcp") == "openvpn-tcp"
    assert backend._protocol_for(None) == "protun-udp"
    backend._health.cut("TestNet", "protun-udp")
    backend._health.cut("TestNet", "protun-udp")
    assert backend._protocol_for(None) == "protun-tls"
    backend.setAutoFailover(False)
    assert backend._protocol_for(None) == "protun-udp"          # the user's setting, no ladder
    backend._settings = None
    backend.setAutoFailover(True)
    assert backend._protocol_for(None) is None


def test_legacy_net_protocol_memory_is_cleared(build, tmp_path):
    write_app_config(tmp_path, {"netProtocol": {"TestNet": "protun-tls"}})
    b = build()
    assert b._cfg.get("netProtocol") == {}


# ── stall watchdog ──────────────────────────────────────────────────────
@pytest.fixture
def watchdog(backend, monkeypatch):
    import PySide6.QtCore as QtCore
    FakeQProcess.instances = []
    monkeypatch.setattr(QtCore, "QProcess", FakeQProcess)
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._on_state(state("connected", conn=vpn_conn()))
    backend._watchdog.stop()                                   # driven by hand below
    backend.traffic._timer.stop()
    backend.traffic.available = True
    backend._connected_at = time.time() - 60
    backend.traffic.last_rx_change = time.monotonic() - 30     # nothing received lately
    return backend


def test_watchdog_waits_for_a_settled_tunnel(watchdog):
    watchdog._connected_at = time.time() - 5
    watchdog._watchdog_tick()
    assert FakeQProcess.instances == []


def test_watchdog_skips_when_no_counters_or_not_connected(watchdog):
    watchdog.traffic.available = False
    watchdog._watchdog_tick()
    watchdog.traffic.available = True
    watchdog._conn["state"] = "connecting"
    watchdog._watchdog_tick()
    assert FakeQProcess.instances == []


def test_watchdog_does_not_probe_while_traffic_flows(watchdog):
    watchdog.traffic.last_rx_change = time.monotonic()
    watchdog._last_probe_ok = time.monotonic()
    watchdog._stall_strikes = 1
    watchdog._watchdog_tick()
    assert FakeQProcess.instances == [] and watchdog._stall_strikes == 0


def test_watchdog_probe_ok_resets(watchdog):
    watchdog._stall_strikes = 1
    watchdog._watchdog_tick()
    (p,) = FakeQProcess.instances
    assert p.started == ("sh", ["-c", watchdog.PROBE, "sh", "proton0"])   # device as "$1", not in the script
    watchdog._watchdog_tick()                                  # one probe at a time
    assert len(FakeQProcess.instances) == 1
    p.finish(0)
    assert p.deleted and watchdog._probing is False and watchdog._stall_strikes == 0


def _stall(watchdog):
    for i in range(2):
        watchdog._watchdog_tick()
        FakeQProcess.instances[-1].finish(1)


def test_first_stall_reconnects_to_the_same_server(watchdog, toasts):
    """Like Windscribe: the network kills the flow, not the server, so a fresh tunnel to the
    same server comes first. Nothing is skipped or counted against the protocol."""
    _stall(watchdog)
    assert len(FakeQProcess.instances) == 2
    assert wait(lambda: len(_connects(watchdog)) == 2)
    assert _connects(watchdog)[1][:3] == ("AT#41", "10.0.0.41", "protun-udp")
    assert toasts == [] and watchdog._blocks.count() == 0
    assert watchdog._health.recent_cuts("TestNet", "protun-udp") == 0


def test_two_failed_probes_fail_over(watchdog, toasts):
    watchdog._same_at = time.monotonic()        # the same-server reconnect was just tried
    _stall(watchdog)
    assert len(FakeQProcess.instances) == 2
    assert wait(lambda: "AT#41 stopped passing traffic. Trying another server…" in toasts)
    assert watchdog._blocks.is_blocked("10.0.0.41")
    assert watchdog._health.recent_cuts("TestNet", "protun-udp") == 1
    assert wait(lambda: len(_connects(watchdog)) == 2)


def test_uplink_down_waits_instead_of_reconnecting(watchdog, toasts, caplog):
    """A 4G blackout: nothing answers outside the tunnel either. Reconnecting would fail and
    tear down a tunnel that may come back, so wait (a bounded number of times); never skip the
    server or count the protocol for it."""
    watchdog._bk._test_uplink["set"] = set()                 # nothing answers outside the tunnel
    for n in range(1, watchdog.UPLINK_WAITS + 1):
        _stall(watchdog)
        assert wait(lambda: watchdog._uplink_waits == n)
    assert len(_connects(watchdog)) == 1 and watchdog._blocks.count() == 0
    assert "uplink down" in watchdog._outage["cause"]
    watchdog._same_at = time.monotonic()                      # force the failover path next
    _stall(watchdog)                                          # still down: act anyway
    assert wait(lambda: len(_connects(watchdog)) == 2)
    assert watchdog._blocks.count() == 0 and watchdog._health.recent_cuts("TestNet", "protun-udp") == 0
    assert "the uplink itself was down" in caplog.text


def test_tunnel_that_recovers_by_itself_ends_the_outage(watchdog, caplog):
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(1)
    assert watchdog._outage is not None
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(0)
    assert watchdog._outage is None and "recovered by itself" in caplog.text


def test_outage_log_names_cause_and_recovery(watchdog, caplog):
    _stall(watchdog)                                          # server still answers outside: flow cut
    assert wait(lambda: len(_connects(watchdog)) == 2)
    watchdog._on_state(state("connected", conn=vpn_conn()))
    assert watchdog._outage is None
    assert "recovered by same-server reconnect" in caplog.text
    assert "cause: the network cut this tunnel's flow" in caplog.text


def test_network_change_is_not_a_cut(watchdog, monkeypatch, caplog):
    watchdog._same_at = time.monotonic()
    monkeypatch.setattr(watchdog._bk, "network_key", lambda: "OtherNet")
    watchdog._failover("Stalled")
    assert watchdog._blocks.count() == 0 and watchdog._health.recent_cuts("TestNet", "protun-udp") == 0
    old, new = watchdog._bk.net_label("TestNet"), watchdog._bk.net_label("OtherNet")
    assert f"the network changed ({old} -> {new})" in caplog.text
    assert "TestNet" not in caplog.text and "OtherNet" not in caplog.text   # logs name no Wi-Fi


def test_sleep_gap_is_logged_and_starts_the_stall_count_over(watchdog, caplog):
    watchdog._stall_strikes, watchdog._uplink_waits = 1, 2      # from before the lid closed
    watchdog._tick_wall = time.time() - 600
    watchdog._watchdog_tick()
    assert "paused for 10 min" in caplog.text
    assert watchdog._stall_strikes == 0 and watchdog._uplink_waits == 0
    assert len(FakeQProcess.instances) == 1                      # and it probes right away


def test_one_failed_probe_is_only_a_strike(watchdog, toasts):
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(1)
    assert watchdog._stall_strikes == 1 and toasts == [] and watchdog._blocks.count() == 0


def test_probe_result_after_disconnect_is_ignored(watchdog):
    watchdog._watchdog_tick()
    watchdog._conn["state"] = "disconnected"
    FakeQProcess.instances[-1].finish(1)
    assert watchdog._stall_strikes == 0 and watchdog._probing is False


def test_long_session_marks_protocol_as_held(watchdog):
    from proton_vpn_qt.failover import HELD_H
    watchdog._connected_at = time.time() - HELD_H * 3600 - 5
    watchdog.traffic.last_rx_change = time.monotonic()
    watchdog._last_probe_ok = time.monotonic()
    watchdog._watchdog_tick()
    assert watchdog._held_marked is True
    assert watchdog._health.preferred("TestNet") == "protun-udp"
    assert watchdog.networkProtocol == "WireGuard (UDP)"


def test_library_drop_while_stalling_counts_a_cut(watchdog):
    watchdog._stall_strikes = 1
    watchdog._on_state(state("connecting", conn=vpn_conn()))
    assert watchdog._stall_strikes == 0
    assert watchdog._blocks.is_blocked("10.0.0.41")
    assert watchdog._health.recent_cuts("TestNet", "protun-udp") == 1


def test_drop_without_stall_is_not_a_cut(watchdog):
    watchdog._on_state(state("connecting", conn=vpn_conn()))
    assert watchdog._blocks.count() == 0


# ── traffic & misc properties ───────────────────────────────────────────
def test_traffic_properties(backend):
    t = backend.traffic
    t.available, t.down, t.up = True, 2048.0, 512.0
    t.totalDown, t.totalUp = 1024 * 1024, 1024 * 1024
    t.history = [[1.0, 2.0], [3.0, 4.0]]
    assert backend.trafficAvailable is True
    assert backend.downRate == "2.0 KB/s" and backend.upRate == "512 B/s"
    assert backend.totalTraffic == "2.0 MB"
    assert backend.trafficHistory == [[1.0, 2.0], [3.0, 4.0]]


def test_traffic_reads_fake_counters_while_connected(backend, tmp_path):
    stats = tmp_path / "net" / "proton0" / "statistics"
    stats.mkdir(parents=True)
    (stats / "rx_bytes").write_text("1000")
    (stats / "tx_bytes").write_text("500")
    backend._on_state(state("connected", conn=vpn_conn()))
    assert backend.trafficAvailable is True
    backend._on_state(state("disconnected"))
    assert backend.trafficAvailable is False


def test_static_lists(backend):
    protos = backend.protocols
    assert len(protos) == 7 and protos[0] == {"value": "protun-smart", "label": "Smart"}
    langs = backend.languages
    assert langs[0]["value"] == "system" and any(l["value"] == "de" for l in langs)
    from proton_vpn_qt import __version__
    assert backend.versionInfo.startswith(f"ProtonVPN Qt {__version__} · Proton VPN core ")
    assert "· Qt " in backend.versionInfo


def test_set_ui_language_relabels(backend):
    seen = []
    backend.languageChanged.connect(lambda: seen.append("lang"))
    backend.recentsChanged.connect(lambda: seen.append("recents"))
    assert backend.uiLanguage == "en" and backend.uiFont == ""
    backend.set_ui_language("ja")
    assert backend.uiLanguage == "ja" and backend.uiFont == "Noto Sans CJK JP"
    assert seen == ["lang", "recents"]
    assert backend.countryCount == 2                            # rows rebuilt, not lost


def test_country_name_and_outline(backend):
    assert backend.countryName("de") == "Germany"
    path = backend.countryOutline("at")
    assert path.startswith("M") and path.endswith("Z")
    assert backend.countryOutline("ZZ") == "" and backend.countryOutline("") == ""


def test_copy_text(backend, toasts):
    from PySide6.QtGui import QGuiApplication
    backend.copyText("203.0.113.7")
    assert QGuiApplication.clipboard().text() == "203.0.113.7"
    backend.copyText("x" * 41)
    backend.copyText("a\nb")
    assert toasts == ["Copied 203.0.113.7", "Copied", "Copied"]


def test_open_logs(backend, monkeypatch, tmp_path):
    import PySide6.QtGui as QtGui
    FakeDesktopServices.opened = []
    monkeypatch.setattr(QtGui, "QDesktopServices", FakeDesktopServices)
    backend.openLogs()
    (url,) = FakeDesktopServices.opened
    assert url.toLocalFile() == str(tmp_path / "cache" / "Proton" / "VPN" / "logs")


def test_describe_prefers_error_attribute(backend):
    e = RuntimeError("raw")
    e.error = "nice"
    assert backend._describe(e) == "nice"
    assert backend._describe(RuntimeError("raw")) == "raw"
    assert backend._describe(KeyError()) == "KeyError"


def test_account_errors_are_swallowed(backend):
    class Boom:
        vpn_session_loaded = True

        @property
        def account_data(self):
            raise RuntimeError("not loaded")
    backend._api = Boom()
    assert backend._account() is None and backend.publicIp == ""
    backend._api = backend._api_fake


# ── shutdown ────────────────────────────────────────────────────────────
def test_shutdown_disables_refresher_and_stops_loop(build):
    b = build()
    b.shutdown()
    assert b._api_fake.refresher.disabled == 1
    assert wait(lambda: not b._loop.loop.is_running(), 1000)


def test_shutdown_survives_refresher_error(build):
    b = build()

    async def bad():
        raise RuntimeError("x")
    b._api_fake.refresher.disable = bad
    b.shutdown()                                               # must not raise
    assert wait(lambda: not b._loop.loop.is_running(), 1000)



# ── connections that die right after connecting (the OpenVPN retry storm, 2026-10-19) ──
def test_drop_right_after_connecting_counts_as_failure_and_moves_on(backend, toasts):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    first = _connects(backend)[0]
    backend._on_state(state("connected", conn=vpn_conn()))
    backend._on_state(error_state("DeviceDisconnected"))        # seconds after "Connected"
    assert backend._blocks.is_blocked(first[1])                 # that server is skipped
    assert backend._health.recent_cuts("TestNet", first[2]) == 1
    assert not backend._retry_timer.isActive()                  # no blind retry of the same thing
    assert wait(lambda: len(_connects(backend)) == 2)
    assert _connects(backend)[1][1] != first[1]


def test_repeated_brief_sessions_change_protocol_instead_of_looping(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    for n in (2, 3):
        backend._on_state(state("connected", conn=vpn_conn()))
        backend._on_state(error_state("DeviceDisconnected"))
        assert wait(lambda: len(_connects(backend)) == n)
    assert _connects(backend)[2][2] == "protun-tls"           # 2 failures within 3 h: next protocol


def test_a_brief_connected_state_does_not_reset_the_retry_budget(backend):
    _connect_and_wait(backend, backend.connectCountry, "AT")
    backend._retries = 3
    backend._on_state(state("connected", conn=vpn_conn()))
    assert backend._retries == 3
    backend._connected_at = time.time() - backend.BRIEF_S - 1   # held for over a minute
    backend.traffic.available = True
    backend._watchdog_tick()
    assert backend._retries == 0


# ── nmfixes: Proton's OpenVPN starts parented to the physical connection ──
def test_openvpn_is_started_with_the_physical_parent_connection():
    from proton_vpn_qt import nmfixes
    from proton.vpn.backend.networkmanager.protocol.openvpn.openvpn import OpenVPN
    assert nmfixes.apply() or "start_connection_async" in OpenVPN.__dict__
    calls = []

    class NM:
        def start_connection_async(self, connection, infer_parent_connection=False):
            calls.append((connection, infer_parent_connection))
            return "future"

    fake = type("X", (), {"nm_client": NM()})()
    assert OpenVPN.start_connection_async(fake, "conn") == "future"
    assert calls == [("conn", True)]


def test_nmfixes_is_idempotent():
    from proton_vpn_qt import nmfixes
    assert nmfixes.apply() is True and nmfixes.apply() is True


def test_startup_timeout_removes_dead_proton_profile_and_record(build, monkeypatch, tmp_path):
    """A tunnel that went down without the app (crash, kill, taken down outside it) leaves an
    inactive 'ProtonVPN <server>' profile and Proton's record of it; the library then times out
    at start-up. The repair removes both; active connections are never touched (2026-10-19)."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    rec = tmp_path / "cache" / "Proton" / "VPN" / "connection" / "connection_persistence.json"
    rec.parent.mkdir(parents=True)
    rec.write_text('{"connection_id": "dead-1", "protocol": "protun-udp"}')
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["nmcli", "-t"]:
            return NS(stdout="dead-1:ProtonVPN DE#512:no\nlive-2:ProtonVPN CH#4:yes\n"
                             "w:HomeWiFi_5G:yes\nk:pvpn-killswitch-ipv6:no\n")
        return NS(stdout="")
    monkeypatch.setattr(subprocess, "run", fake_run)
    api = FakeAPI()
    api.connector_errors = [TimeoutError()]
    b = build(api=api)
    assert b.phase == "ready"
    deleted = {c[-1] for c in calls if c[:3] == ["nmcli", "connection", "delete"]}
    assert deleted == {"dead-1", "k"}                         # live tunnel and Wi-Fi untouched
    assert not rec.exists()


def test_record_of_an_active_connection_is_kept(tmp_path, build):
    b = build()                                               # sets XDG_CACHE_HOME=tmp_path/cache
    rec = tmp_path / "cache" / "Proton" / "VPN" / "connection" / "connection_persistence.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text('{"connection_id": "live-2"}')
    assert b._clean_stale_persistence({"live-2"}) == 0 and rec.exists()
    assert b._clean_stale_persistence(set()) == 1 and not rec.exists()



def test_connect_clears_stale_leftovers_first(build, monkeypatch):
    """Leftover inactive kill-switch profiles make Proton time out adding IPv6 leak protection
    and skip saving its connection record; they're cleared before every connection."""
    order = []
    b = build()
    monkeypatch.setattr(type(b), "_clean_stale_killswitch", staticmethod(lambda: order.append("clean") or 0))
    real = b._connector.connect

    async def connect(server, protocol=None):
        order.append("connect")
        return await real(server, protocol=protocol)
    b._connector.connect = connect
    b.connectCountry("AT")
    assert wait(lambda: "connect" in order)
    assert order[:2] == ["clean", "connect"]


# ── a Proton tunnel the app lost track of (no connection record) ──
def test_startup_adopts_a_lost_proton_tunnel(build, monkeypatch, tmp_path):
    import fakes
    write_app_config(tmp_path, {"autoConnect": "off"})
    orig = fakes.load_backend_module

    def loader(*a, **k):
        bk = orig(*a, **k)
        monkeypatch.setattr(bk, "active_proton_connections", lambda: ["ProtonVPN AT#41"])
        return bk
    monkeypatch.setattr(sys.modules[__name__], "load_backend_module", loader)
    b = build()
    assert wait(lambda: len(_connects(b)) == 1)                 # reconnected through the app
    assert _connects(b)[0][0] == "AT#41"


def test_connect_takes_down_lost_tunnels_first(build, monkeypatch):
    b = build()
    downs = []
    monkeypatch.setattr(type(b), "_take_down_orphans", staticmethod(lambda: downs.append(1) or 1))
    b.connectCountry("AT")
    assert wait(lambda: len(_connects(b)) == 1)
    assert downs == [1]



def test_leftover_kill_switch_devices_are_removed_but_active_ones_kept(build, monkeypatch):
    """A leftover ipv6leakintrf0 device makes Proton wait for a 'device added' event that never
    comes: 10 s TimeoutError on every connect, no connection record (2026-10-19)."""
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:4] == ["nmcli", "-t", "-f", "DEVICE,STATE"]:
            return NS(stdout="wlan0:connected\nipv6leakintrf0:disconnected\n"
                             "pvpnksintrf0:connected\ntun0:connected (externally)\n")
        return NS(stdout="")
    b = build()
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert b._clean_stale_ks_devices() == 1
    deletes = [c for c in calls if c[:3] == ["nmcli", "device", "delete"]]
    assert deletes == [["nmcli", "device", "delete", "ipv6leakintrf0"]]



# ── OpenVPN rides out short 4G blackouts: the stall detector waits a minute for it ──
def test_openvpn_stall_needs_a_minute_of_failures(build, monkeypatch):
    b = build()
    _connect_and_wait(b, b.connectCountry, "AT")
    b._on_state(state("connected", conn=vpn_conn(protocol="openvpn-udp")))
    b._protocol = "openvpn-udp"
    handled = []
    monkeypatch.setattr(b, "_handle_error", lambda name: handled.append(name))
    proc = types.SimpleNamespace(deleteLater=lambda: None)
    b._probe_done(1, proc)
    b._probe_done(1, proc)
    assert handled == []                                      # two quick failures: not yet
    b._stall_since -= b.OPENVPN_STALL_S                      # failing for a minute now
    b._probe_done(1, proc)
    assert wait(lambda: handled == ["Stalled"])


def test_wireguard_stall_still_acts_after_two_failures(build, monkeypatch):
    b = build()
    _connect_and_wait(b, b.connectCountry, "AT")
    b._on_state(state("connected", conn=vpn_conn(protocol="protun-udp")))
    b._protocol = "protun-udp"
    handled = []
    monkeypatch.setattr(b, "_handle_error", lambda name: handled.append(name))
    proc = types.SimpleNamespace(deleteLater=lambda: None)
    b._probe_done(1, proc)
    b._probe_done(1, proc)
    assert wait(lambda: handled == ["Stalled"])


def test_a_good_probe_resets_the_stall_clock(build, monkeypatch):
    b = build()
    _connect_and_wait(b, b.connectCountry, "AT")
    b._on_state(state("connected", conn=vpn_conn(protocol="openvpn-udp")))
    b._protocol = "openvpn-udp"
    handled = []
    monkeypatch.setattr(b, "_handle_error", lambda name: handled.append(name))
    proc = types.SimpleNamespace(deleteLater=lambda: None)
    b._probe_done(1, proc)
    b._probe_done(0, proc)                                    # the blackout ended
    assert b._stall_strikes == 0
    b._probe_done(1, proc)
    b._probe_done(1, proc)
    assert handled == []


def test_cycle_collection_runs_on_the_gui_thread_only(backend):
    """Automatic GC on the asyncio thread destroyed Qt objects off their thread (crash, Dec 2026)."""
    import gc
    import threading
    assert not gc.isenabled() and backend._gc_timer.isActive()
    assert backend._gc_timer.thread() is not None and threading.current_thread() is threading.main_thread()


def test_gc_schedule_young_often_full_rarely(monkeypatch):
    """Full passes freeze survivors so the frequent young/middle passes stay cheap."""
    import gc
    from proton_vpn_qt import backend as bmod
    calls = []
    monkeypatch.setattr(gc, "collect", lambda gen=2: calls.append(gen))
    monkeypatch.setattr(gc, "freeze", lambda: calls.append("freeze"))
    monkeypatch.setattr(gc, "unfreeze", lambda: calls.append("unfreeze"))
    monkeypatch.setattr(gc, "disable", lambda: None)
    timer = bmod.collect_garbage_on_gui_thread(None)
    for _ in range(1800):
        timer.timeout.emit()
    assert calls.count("freeze") == 2                       # at 30 s and at 30 min
    assert calls.count(2) == 2 and calls.count(1) == 178 and calls.count(0) == 1620
    assert calls[calls.index(2) - 1] == "unfreeze" and calls[calls.index(2) + 1] == "freeze"


# ── connection timeline and link health (home screen) ───────────────────
def _kinds(b):
    return [e["kind"] for e in b.timeline]


def test_timeline_tells_the_stall_and_recovery_story(watchdog):
    assert _kinds(watchdog) == ["connected"] and watchdog.linkHealth == "good"
    assert "AT#41" in watchdog.timeline[0]["text"] and "WireGuard" in watchdog.timeline[0]["text"]
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(1)                     # first failed probe
    assert _kinds(watchdog)[0] == "stall" and watchdog.linkHealth == "degraded"
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(1)                     # second: same-server reconnect
    assert wait(lambda: "retry" in _kinds(watchdog), ms=10000)   # via the asyncio thread: slow under load
    # the reconnect is queued: Proton reports "connected" only after it has started
    assert wait(lambda: watchdog.connectionState == "connecting", ms=10000)
    watchdog._on_state(state("connected", conn=vpn_conn()))
    assert watchdog.timeline[0]["kind"] == "ok" and "AT#41" in watchdog.timeline[0]["text"]
    assert watchdog.linkHealth == "good"


def test_timeline_probe_recovery_clears_degraded(watchdog):
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(1)
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].finish(0)
    assert _kinds(watchdog)[:2] == ["ok", "stall"] and watchdog.linkHealth == "good"


def test_timeline_failover_and_protocol_switch(watchdog):
    watchdog._same_at = time.monotonic()                    # same-server retry already used
    watchdog._failover("Stalled")
    assert "switch" in _kinds(watchdog)


def test_timeline_lost_and_user_disconnect(watchdog):
    watchdog._on_state(state("error", conn=vpn_conn()))
    assert _kinds(watchdog)[0] == "lost"
    watchdog._user_disconnect = True
    watchdog._conn["state"] = "connected"
    watchdog._on_state(state("disconnected"))
    assert _kinds(watchdog)[0] == "off" and watchdog.linkHealth == "disconnected"


def test_timeline_keeps_the_last_twelve(backend):
    for i in range(20):
        backend._event("stall", str(i))
    assert len(backend.timeline) == backend.TIMELINE_LEN and backend.timeline[0]["text"] == "19"


# ── Disconnect always wins (stability review, 10 Dec) ─────────────────
def test_disconnect_cancels_a_queued_failover(watchdog):
    watchdog._same_at = time.monotonic()                    # skip the same-server retry
    before = len(_connects(watchdog))
    watchdog._failover("Stalled")                           # queues a reconnect in 800 ms
    watchdog.disconnect()
    QTest.qWait(1500)
    assert len(_connects(watchdog)) == before
    assert watchdog.userDisconnected is True


def test_disconnect_while_picking_a_server_stops_the_connect(backend, monkeypatch):
    import asyncio as real_asyncio

    async def slow_probe(ips, port=443, timeout=3.0):
        await real_asyncio.sleep(0.5)                      # the user clicks Disconnect meanwhile
        return {ip: 0.05 for ip in ips}
    monkeypatch.setattr(backend._bk, "probe", slow_probe)
    backend.connectCountry("AT")
    backend.disconnect()
    assert wait(lambda: backend.connectionState == "disconnected")
    QTest.qWait(700)
    assert _connects(backend) == [] and backend._api_fake.connector.active is False


def test_probe_that_cannot_start_frees_the_watchdog(watchdog):
    watchdog._watchdog_tick()
    FakeQProcess.instances[-1].fail_to_start()
    assert watchdog._probing is False and watchdog._stall_strikes == 0
    watchdog._watchdog_tick()                                  # the next tick probes again
    assert len(FakeQProcess.instances) == 2


def test_other_vpn_poll_never_blocks_the_gui_thread(backend, monkeypatch):
    import threading
    threads = []

    def slow_other_vpn(active):
        threads.append(threading.current_thread())
        time.sleep(0.3)                                    # nmcli with NetworkManager wedged
        return "WireGuard VPN"
    monkeypatch.setattr(backend._bk, "other_vpn", slow_other_vpn)
    t0 = time.monotonic()
    backend._poll_other_vpn()
    backend._poll_other_vpn()                              # still running: not started twice
    assert time.monotonic() - t0 < 0.1
    assert wait(lambda: backend.otherVpn == "WireGuard VPN")
    assert len(threads) == 1 and threads[0] is not threading.main_thread()


def test_async_loop_runs_plain_functions_in_its_executor(backend):
    import threading
    fut = backend._loop.submit(lambda x: (x * 2, threading.current_thread().name), 21)
    value, thread = fut.result(timeout=5)
    assert value == 42 and thread != "proton-asyncio" and thread != threading.main_thread().name


def test_lazy_executor_name_is_resolved(backend, monkeypatch):
    """What Python 3.15 + PySide6 6.11 leave behind: a lazy object where the class should be."""
    import concurrent.futures as cf
    monkeypatch.setitem(vars(cf), "ThreadPoolExecutor", object())
    backend._bk.resolve_lazy_executor()
    assert vars(cf)["ThreadPoolExecutor"] is backend._bk.ThreadPoolExecutor
    loop = backend._bk.asyncio.new_event_loop()
    loop.set_default_executor(backend._bk.ThreadPoolExecutor())     # asyncio's isinstance check passes
    loop.close()


def test_job_results_always_arrive_later_on_the_gui_thread(backend):
    """A job already finished when _run attaches its callback must not run it inside the caller."""
    import concurrent.futures as cf
    done = cf.Future()
    done.set_result(1)
    backend._loop.submit = lambda fn, *a, **k: done
    seen = []
    backend._run(lambda: None, seen.append)
    assert seen == []                                       # not inside _run
    assert wait(lambda: seen == [done])
