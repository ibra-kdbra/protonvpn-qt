"""Offline tests for the app's own logic (no Proton account, no display)."""
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def _extras(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import proton_vpn_qt.extras as extras
    return importlib.reload(extras)


def test_recents_dedupe_and_limit(tmp_path, monkeypatch):
    extras = _extras(tmp_path, monkeypatch)
    cfg = extras.AppConfig()
    for cc in ["CH", "DE", "CH", "US", "NL", "SE", "IS", "JP", "FR", "IT"]:
        cfg.add_recent({"kind": "country", "cc": cc})
    rec = [r["cc"] for r in cfg.get("recents")]
    assert rec[0] == "IT" and rec.count("CH") == 1 and len(rec) == extras.MAX_RECENTS
    again = extras.AppConfig()          # persisted
    assert [r["cc"] for r in again.get("recents")] == rec


def test_launch_at_login(tmp_path, monkeypatch):
    extras = _extras(tmp_path, monkeypatch)
    extras.AppConfig.set_launch_at_login(True)
    assert extras.AppConfig.launch_at_login()
    assert "--start-minimized" in extras.AUTOSTART.read_text()
    extras.AppConfig.set_launch_at_login(False)
    assert not extras.AppConfig.launch_at_login()


def test_human_units():
    from proton_vpn_qt.extras import human_bytes, human_rate
    assert human_bytes(512) == "512 B"
    assert human_bytes(1536) == "1.5 KB"
    assert human_rate(5 * 1024 * 1024) == "5.0 MB/s"


def test_country_model_grouping():
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    from preview import fake_server_list
    from proton.vpn.session.servers.types import TierEnum
    from proton_vpn_qt.models import CityModel, CountryFilter, CountryModel
    m = CountryModel()
    m.load(fake_server_list(), TierEnum.FREE)
    codes = [m._rows[i]["code"] for i in range(m.rowCount())]
    # free users see free countries first
    assert set(codes[:5]) == {"NL", "JP", "US", "PL", "RO"}
    us = next(r for r in m._rows if r["code"] == "US")
    assert us["secureCore"] and us["cityCount"] == 4 and not us["upgradeRequired"]
    ch = next(r for r in m._rows if r["code"] == "CH")
    assert ch["upgradeRequired"] and ch["p2p"] and ch["tor"]
    f = CountryFilter(m)
    f.tab = "securecore"
    assert f.rowCount() == 4
    f.tab, f.text = "all", "swi"
    assert f.rowCount() == 1
    c = CityModel()
    c.load(fake_server_list(), TierEnum.PLUS, "US")
    kinds = [r["kind"] for r in c._rows]
    assert kinds.count("city") == 4 and kinds.count("securecore") == 3


def test_coordinates_from_exit_location():
    """Proton's API moved coordinates to ExitLocation; the library still reads Location."""
    import types
    from proton_vpn_qt.models import _coord
    new = types.SimpleNamespace(_data={"ExitLocation": {"Latitude": 48.2, "Longitude": 16.4}},
                                latitude=None, longitude=None)
    old = types.SimpleNamespace(_data={}, latitude=46.9, longitude=7.4)
    assert (_coord(new, "latitude"), _coord(new, "longitude")) == (48.2, 16.4)
    assert (_coord(old, "latitude"), _coord(old, "longitude")) == (46.9, 7.4)
