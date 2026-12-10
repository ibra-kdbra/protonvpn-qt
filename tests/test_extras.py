"""Unit tests for proton_vpn_qt.extras: config storage, autostart, traffic, units, VPN detection, motion.

Everything is redirected into tmp_path; nothing reads the real ~/.config, /proc or /sys.
"""
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from proton_vpn_qt import extras  # noqa: E402


@pytest.fixture
def cfgdir(tmp_path, monkeypatch):
    d = tmp_path / "config" / "proton-vpn-qt"
    monkeypatch.setattr(extras, "CONFIG_DIR", d)
    monkeypatch.setattr(extras, "AUTOSTART", tmp_path / "config" / "autostart" / "proton-vpn-qt.desktop")
    return d


# ── AppConfig ────────────────────────────────────────────────────────────
def test_defaults_when_file_missing(cfgdir):
    cfg = extras.AppConfig()
    assert cfg.path == cfgdir / "app.json"
    assert cfg.data == extras.AppConfig.DEFAULTS
    assert cfg.data is not extras.AppConfig.DEFAULTS          # a copy, not the class dict
    assert cfg.data["profiles"] is not extras.AppConfig.DEFAULTS["profiles"]   # nor its lists
    assert cfg.get("autoConnect") == "off"
    assert cfg.get("startMinimized") is False
    assert cfg.get("nonexistent") is None
    assert not cfg.path.exists()                               # reading never writes


def test_corrupt_json_falls_back_to_defaults(cfgdir):
    cfgdir.mkdir(parents=True)
    (cfgdir / "app.json").write_text("{not json")
    assert extras.AppConfig().data == extras.AppConfig.DEFAULTS


def test_stored_values_merge_over_defaults(cfgdir):
    cfgdir.mkdir(parents=True)
    (cfgdir / "app.json").write_text(json.dumps({"autoConnect": "fastest", "theme": "light"}))
    cfg = extras.AppConfig()
    assert cfg.get("autoConnect") == "fastest"
    assert cfg.get("theme") == "light"
    assert cfg.get("recents") == []                            # default still present


def test_get_falls_back_to_default_when_key_removed(cfgdir):
    cfg = extras.AppConfig()
    del cfg.data["autoConnect"]
    assert cfg.get("autoConnect") == "off"


def test_set_persists_atomically(cfgdir):
    cfg = extras.AppConfig()
    cfg.set("startMinimized", True)
    assert json.loads((cfgdir / "app.json").read_text())["startMinimized"] is True
    assert not (cfgdir / "app.tmp").exists()                   # temp file was renamed into place
    assert extras.AppConfig().get("startMinimized") is True


def test_add_recent_dedupes_on_kind_cc_city_name(cfgdir, monkeypatch):
    clock = iter(range(1000, 2000))
    monkeypatch.setattr(extras, "time", types.SimpleNamespace(time=lambda: next(clock),
                                                               monotonic=lambda: 0.0))
    cfg = extras.AppConfig()
    cfg.add_recent({"kind": "country", "cc": "CH"})
    cfg.add_recent({"kind": "city", "cc": "CH", "city": "Zurich"})
    cfg.add_recent({"kind": "server", "cc": "CH", "name": "CH#4"})
    cfg.add_recent({"kind": "country", "cc": "CH"})            # moves to the front
    rec = cfg.get("recents")
    assert [(r["kind"], r.get("city"), r.get("name")) for r in rec] == [
        ("country", None, None), ("server", None, "CH#4"), ("city", "Zurich", None)]
    assert rec[0]["ts"] == 1003                                # fresh timestamp
    assert extras.AppConfig().get("recents") == rec


def test_add_recent_caps_at_max(cfgdir):
    cfg = extras.AppConfig()
    for i in range(extras.MAX_RECENTS + 5):
        cfg.add_recent({"kind": "server", "cc": "US", "name": f"US#{i}"})
    rec = cfg.get("recents")
    assert len(rec) == extras.MAX_RECENTS
    assert rec[0]["name"] == f"US#{extras.MAX_RECENTS + 4}"


def test_remove_recent_bounds(cfgdir):
    cfg = extras.AppConfig()
    for cc in ("CH", "DE", "US"):
        cfg.add_recent({"kind": "country", "cc": cc})
    cfg.remove_recent(1)
    assert [r["cc"] for r in cfg.get("recents")] == ["US", "CH"]
    cfg.remove_recent(5)
    cfg.remove_recent(-1)
    assert [r["cc"] for r in extras.AppConfig().get("recents")] == ["US", "CH"]


def test_profiles_create_update_delete(cfgdir):
    cfg = extras.AppConfig()
    src = {"name": "Streaming", "cc": "US"}
    p = cfg.save_profile(src)
    assert len(p["id"]) == 8 and "id" not in src               # input not mutated
    q = cfg.save_profile({"name": "Work", "cc": "CH", "id": ""})
    assert q["id"] and q["id"] != p["id"]
    cfg.save_profile({**p, "name": "Movies"})                   # update in place
    names = [x["name"] for x in extras.AppConfig().get("profiles")]
    assert names == ["Movies", "Work"]
    r = cfg.save_profile({"id": "fixed123", "name": "Imported"})  # unknown id is appended
    assert r["id"] == "fixed123" and cfg.get("profiles")[-1]["name"] == "Imported"
    cfg.delete_profile(p["id"])
    cfg.delete_profile("missing")
    assert [x["name"] for x in extras.AppConfig().get("profiles")] == ["Work", "Imported"]


def test_save_profile_without_profiles_key(cfgdir):
    cfg = extras.AppConfig()
    cfg.data.pop("profiles")
    cfg.save_profile({"name": "A"})
    assert len(cfg.data["profiles"]) == 1


# ── launch at login ──────────────────────────────────────────────────────
def _exec_line(path):
    return next(l for l in path.read_text().splitlines() if l.startswith("Exec="))


def test_launch_at_login_uses_path_executable(cfgdir, tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "proton-vpn-qt"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    monkeypatch.setattr(extras.shutil, "which", lambda name: str(exe) if name == "proton-vpn-qt" else None)
    assert not extras.AppConfig.launch_at_login()
    extras.AppConfig.set_launch_at_login(True)
    assert extras.AppConfig.launch_at_login()
    text = extras.AUTOSTART.read_text()
    assert text.startswith("[Desktop Entry]\n")
    assert _exec_line(extras.AUTOSTART) == f"Exec={exe} --start-minimized"
    assert "Icon=proton-vpn-qt" in text and "X-GNOME-Autostart-enabled=true" in text
    extras.AppConfig.set_launch_at_login(False)
    assert not extras.AppConfig.launch_at_login()
    extras.AppConfig.set_launch_at_login(False)                 # already off: no error


def test_launch_at_login_falls_back_to_local_bin(cfgdir, tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/proton-vpn-qt").write_text("")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(extras.shutil, "which", lambda name: None)
    extras.AppConfig.set_launch_at_login(True)
    assert _exec_line(extras.AUTOSTART) == f"Exec={home}/.local/bin/proton-vpn-qt --start-minimized"


def test_launch_at_login_falls_back_to_python_module(cfgdir, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setattr(extras.shutil, "which", lambda name: None)
    extras.AppConfig.set_launch_at_login(True)
    assert _exec_line(extras.AUTOSTART) == f"Exec={sys.executable} -P -m proton_vpn_qt --start-minimized"


# ── TrafficMonitor ───────────────────────────────────────────────────────
class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def netdev(tmp_path, monkeypatch):
    d = tmp_path / "statistics"
    d.mkdir()
    clock = Clock()
    monkeypatch.setattr(extras.TrafficMonitor, "DEVICE", d)
    monkeypatch.setattr(extras, "time", types.SimpleNamespace(monotonic=clock, time=lambda: 0))

    def write(rx, tx, t=None):
        (d / "rx_bytes").write_text(f"{rx}\n")
        (d / "tx_bytes").write_text(f"{tx}\n")
        if t is not None:
            clock.t = t
    write.dir, write.clock = d, clock
    return write


def test_traffic_unavailable_without_device(tmp_path, monkeypatch):
    monkeypatch.setattr(extras.TrafficMonitor, "DEVICE", tmp_path / "missing")
    m = extras.TrafficMonitor()
    hits = []
    m.changed.connect(lambda: hits.append(1))
    m.start()
    assert m.available is False and hits == [1]
    assert (m.down, m.up, m.totalDown, m.totalUp, m.history) == (0.0, 0.0, 0, 0, [])
    assert m._timer.isActive() and m._timer.interval() == 1000
    m.stop()
    assert not m._timer.isActive() and hits == [1, 1]


def test_traffic_rates_totals_and_history(netdev):
    m = extras.TrafficMonitor()
    netdev(1000, 500, t=100.0)
    m.start()
    assert m.available and m.totalDown == 0 and m.totalUp == 0 and m.history == []
    netdev(3048, 1524, t=102.0)                               # +2048 rx, +1024 tx over 2 s
    m._sample()
    assert m.down == pytest.approx(1024.0) and m.up == pytest.approx(512.0)
    assert (m.totalDown, m.totalUp) == (2048, 1024)
    assert m.history == [[pytest.approx(1024.0), pytest.approx(512.0)]]
    assert m.last_rx_change == 102.0
    netdev(3048, 1600, t=103.0)                               # rx stalled
    m._sample()
    assert m.down == 0.0 and m.last_rx_change == 102.0
    netdev(10, 10, t=104.0)                                   # counters reset → never negative
    m._sample()
    assert m.down == 0.0 and m.up == 0.0
    m.stop()
    assert m.available is False and m.history == [] and m.totalDown == 0


def test_traffic_zero_interval_is_clamped(netdev):
    m = extras.TrafficMonitor()
    netdev(0, 0, t=5.0)
    m.start()
    netdev(10, 0, t=5.0)                                      # same timestamp
    m._sample()
    assert m.down == pytest.approx(10 / 1e-3)
    m.stop()


def test_traffic_history_is_bounded(netdev):
    m = extras.TrafficMonitor()
    netdev(0, 0, t=0.0)
    m.start()
    for i in range(1, extras.TrafficMonitor.HISTORY + 15):
        netdev(i * 100, i * 10, t=float(i))
        m._sample()
    assert len(m.history) == extras.TrafficMonitor.HISTORY
    assert m.history[-1] == [pytest.approx(100.0), pytest.approx(10.0)]
    m.stop()


def test_traffic_device_disappears(netdev):
    m = extras.TrafficMonitor()
    netdev(0, 0, t=0.0)
    m.start()
    assert m.available
    (netdev.dir / "rx_bytes").unlink()
    m._sample()
    assert m.available is False
    m.stop()


# ── units ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("n, text", [
    (0, "0 B"), (1023, "1023 B"), (1024, "1.0 KB"), (1536, "1.5 KB"),
    (1024 ** 2, "1.0 MB"), (5.25 * 1024 ** 3, "5.2 GB"), (1024 ** 4, "1.0 TB"),
    (3 * 1024 ** 5, "3072.0 TB"),
])
def test_human_bytes(n, text):
    assert extras.human_bytes(n) == text


def test_human_rate():
    assert extras.human_rate(0) == "0 B/s"
    assert extras.human_rate(2.5 * 1024) == "2.5 KB/s"


# ── other_vpn ────────────────────────────────────────────────────────────
ROUTE_HEADER = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT"


def _route(dev, dest="00000000", metric=0):
    return f"{dev}\t{dest}\t0101A8C0\t0003\t0\t0\t{metric}\t00000000\t0\t0\t0"


@pytest.fixture
def fakeproc(tmp_path, monkeypatch):
    root = tmp_path / "proc"
    (root / "net").mkdir(parents=True)
    real = Path

    def fake_path(p, *rest):
        s = str(p)
        if s.startswith("/proc"):
            s = str(root) + s[len("/proc"):]
        return real(s, *rest)
    monkeypatch.setattr(extras, "Path", fake_path)
    # never ask the host's NetworkManager (a real Proton tunnel may be up)
    monkeypatch.setattr(extras, "active_proton_connections", lambda: [])

    def setup(routes=None, procs=()):
        if routes is not None:
            (root / "net" / "route").write_text("\n".join([ROUTE_HEADER, *routes]) + "\n")
        for pid, comm in procs:
            (root / str(pid)).mkdir()
            if comm is not None:
                (root / str(pid) / "comm").write_text(comm + "\n")
    return setup


def test_other_vpn_skipped_when_proton_active(fakeproc):
    fakeproc([_route("tun0")], [(1, "nordvpnd")])
    assert extras.other_vpn(True) == ""


def test_other_vpn_no_route_file(fakeproc):
    assert extras.other_vpn(False) == ""


def test_other_vpn_no_default_route(fakeproc):
    fakeproc([_route("tun0", dest="0000A8C0"), "short line"])
    assert extras.other_vpn(False) == ""


@pytest.mark.parametrize("dev", ["wlan0", "eth0", "proton0"])
def test_other_vpn_physical_or_proton_default(fakeproc, dev):
    fakeproc([_route(dev)], [(1, "nordvpnd")])
    assert extras.other_vpn(False) == ""


def test_other_vpn_named_by_process(fakeproc):
    fakeproc([_route("wlan0", metric=600), _route("tun0", metric=50)],
             [(1, "systemd"), (42, "WindscribeOpenV"), (43, None), ("self", "x")])
    assert extras.other_vpn(False) == "Windscribe"


def test_other_vpn_prefers_branded_over_openvpn(fakeproc):
    fakeproc([_route("tun0")], [(10, "openvpn"), (11, "nordvpnd")])
    assert extras.other_vpn(False) == "NordVPN"


def test_other_vpn_plain_openvpn(fakeproc):
    fakeproc([_route("tap1")], [(10, "openvpn")])
    assert extras.other_vpn(False) == "OpenVPN"


def test_other_vpn_unknown_process(fakeproc):
    fakeproc([_route("wg0")], [(10, "bash")])
    assert extras.other_vpn(False) == "another VPN (wg0)"


def test_other_vpn_lowest_metric_wins(fakeproc):
    fakeproc([_route("tun0", metric=900), _route("eth0", metric=100)], [(10, "mullvad-daemon")])
    assert extras.other_vpn(False) == ""


# ── motion_scale ─────────────────────────────────────────────────────────
@pytest.fixture
def motion_env(tmp_path, monkeypatch):
    monkeypatch.delenv("PROTON_VPN_QT_MOTION", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    monkeypatch.setattr(extras.shutil, "which", lambda name: None)
    calls = []

    def no_run(*a, **k):
        calls.append(a)
        raise AssertionError("subprocess must not run")
    monkeypatch.setattr(subprocess, "run", no_run)
    return tmp_path


@pytest.mark.parametrize("value, want", [("0.5", 0.5), ("0", 0.0), ("-3", 0.0), ("2", 2.0)])
def test_motion_env_override(motion_env, monkeypatch, value, want):
    monkeypatch.setenv("PROTON_VPN_QT_MOTION", value)
    assert extras.motion_scale() == want


def test_motion_invalid_env_falls_through(motion_env, monkeypatch):
    monkeypatch.setenv("PROTON_VPN_QT_MOTION", "fast")
    assert extras.motion_scale() == 1.0


def test_motion_default_without_config(motion_env):
    assert extras.motion_scale() == 1.0


def test_motion_reads_kde_section_only(motion_env):
    (motion_env / "kdeglobals").write_text(
        "[General]\nAnimationDurationFactor=9\n\n[KDE]\nLookAndFeelPackage=x\n  AnimationDurationFactor=0.25\n")
    assert extras.motion_scale() == 0.25


def test_motion_kde_zero_and_negative(motion_env):
    (motion_env / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=-1\n")
    assert extras.motion_scale() == 0.0


def test_motion_kde_bad_value(motion_env):
    (motion_env / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=abc\n")
    assert extras.motion_scale() == 1.0


def _gnome(monkeypatch, out=None, exc=None):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setattr(extras.shutil, "which", lambda name: "/usr/bin/gsettings")
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        if exc:
            raise exc
        return types.SimpleNamespace(stdout=out)
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_motion_gnome_animations_disabled(motion_env, monkeypatch):
    calls = _gnome(monkeypatch, out="false\n")
    assert extras.motion_scale() == 0.0
    cmd, kw = calls[0]
    assert cmd == ["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"]
    assert kw["timeout"] == 2


def test_motion_gnome_animations_enabled(motion_env, monkeypatch):
    _gnome(monkeypatch, out="true\n")
    assert extras.motion_scale() == 1.0


def test_motion_gnome_gsettings_fails(motion_env, monkeypatch):
    _gnome(monkeypatch, exc=subprocess.TimeoutExpired("gsettings", 2))
    assert extras.motion_scale() == 1.0


def test_motion_gsettings_ignored_outside_gnome(motion_env, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(extras.shutil, "which", lambda name: "/usr/bin/gsettings")
    assert extras.motion_scale() == 1.0                        # no_run would have raised


# ── tunnel device detection (OpenVPN gets tunN, ProTun uses proton0) ──
@pytest.mark.parametrize("route,expected", [
    ("1.1.1.1 via 10.96.0.1 dev tun0 src 10.96.0.65 uid 1000", "tun0"),
    ("1.1.1.1 dev proton0 table 51820 src 10.2.0.2 uid 1000", "proton0"),
    ("1.1.1.1 via 192.168.1.1 dev wlan0 src 192.168.1.4 uid 1000", "proton0"),   # not a tunnel
    ("", "proton0"),
])
def test_tunnel_device_from_route(monkeypatch, route, expected):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=route))
    assert extras.tunnel_device() == expected


def test_tunnel_device_without_ip_tool(monkeypatch):
    import subprocess

    def boom(*a, **k):
        raise FileNotFoundError("ip")
    monkeypatch.setattr(subprocess, "run", boom)
    assert extras.tunnel_device() == "proton0"


def test_traffic_monitor_follows_the_tunnel_device(monkeypatch, tmp_path):
    net = tmp_path / "net"
    (net / "tun0" / "statistics").mkdir(parents=True)
    for f, v in (("rx_bytes", "100"), ("tx_bytes", "50")):
        (net / "tun0" / "statistics" / f).write_text(v)
    monkeypatch.setattr(extras.TrafficMonitor, "DEVICE", net / "proton0" / "statistics")
    m = extras.TrafficMonitor()
    m.use_device("tun0")
    m.start()
    try:
        assert m.device_name == "tun0" and m.available and m.DEVICE == net / "tun0" / "statistics"
    finally:
        m.stop()



# ── 2026-10-19: Windscribe open but not connected was reported as "connected" ──
def test_windscribe_window_alone_is_not_a_vpn_connection(fakeproc):
    """The Windscribe GUI runs while disconnected; only its tunnel processes count."""
    fakeproc([_route("tun0")], [(1, "Windscribe"), (2, "windscribe-helpe")])
    assert extras.other_vpn(False) == "another VPN (tun0)"


def test_protons_own_openvpn_tunnel_is_not_another_vpn(fakeproc, monkeypatch):
    """Proton's OpenVPN uses a plain tunN device; an active 'ProtonVPN ...' NM connection
    means the tunnel is Proton's, even when the app lost track of it."""
    fakeproc([_route("tun0")], [(1, "openvpn"), (2, "Windscribe")])
    assert extras.other_vpn(False, proton_tunnels=["ProtonVPN DE#733"]) == ""
    monkeypatch.setattr(extras, "active_proton_connections", lambda: ["ProtonVPN DE#733"])
    assert extras.other_vpn(False) == ""


def test_windscribe_wireguard_interface_is_named(fakeproc):
    fakeproc([_route("utun420")], [(1, "Windscribe")])
    assert extras.other_vpn(False) == "Windscribe"


def test_active_proton_connections_parses_nmcli(monkeypatch):
    import subprocess
    out = "ProtonVPN DE#733:vpn\ntun0:tun\nHomeWiFi_5G:802-11-wireless\npvpn-killswitch:dummy\n"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=out))
    assert extras.active_proton_connections() == ["ProtonVPN DE#733"]

    def boom(*a, **k):
        raise FileNotFoundError("nmcli")
    monkeypatch.setattr(subprocess, "run", boom)
    assert extras.active_proton_connections() == []


def test_config_is_private_and_survives_two_writer_threads(cfgdir):
    import json
    import stat
    import threading
    cfg = extras.AppConfig()
    cfg.save_profile({"name": "Work"})

    def blocker():                      # what BlockList.block does on the asyncio thread
        for i in range(200):
            cfg.set("blocked", {f"10.0.0.{i}": 9e9})

    t = threading.Thread(target=blocker)
    t.start()
    for i in range(200):                # the GUI thread saving recents at the same time
        cfg.add_recent({"kind": "country", "cc": f"C{i}"})
    t.join()
    saved = json.loads(cfg.path.read_text())
    assert saved["profiles"][0]["name"] == "Work" and saved["blocked"] == {"10.0.0.199": 9e9}
    assert stat.S_IMODE(cfg.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(cfg.path.parent.stat().st_mode) == 0o700
    assert list(cfg.path.parent.glob("*.tmp")) == []


def test_autostart_exec_is_quoted_per_the_desktop_spec():
    assert extras.desktop_exec(["/usr/bin/proton-vpn-qt", "--start-minimized"]) == \
        "/usr/bin/proton-vpn-qt --start-minimized"
    # spaces quote; % doubles; " ` $ \ are escaped inside the quotes, then \ doubles once more
    assert extras.desktop_exec(['/home/a b/100%/x$y"z', "-m"]) == '"/home/a b/100%%/x\\\\$y\\\\"z" -m'
