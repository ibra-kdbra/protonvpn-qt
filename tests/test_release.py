"""Every place that states the version agrees, so a release tag builds matching packages."""
import re
from pathlib import Path

from proton_vpn_qt import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_packaging_versions_match_the_app():
    found = {
        "PKGBUILD": re.search(r"^pkgver=(\S+)", (ROOT / "packaging/PKGBUILD").read_text(), re.M)[1],
        "PKGBUILD.local": re.search(r"^pkgver=(\S+)", (ROOT / "packaging/PKGBUILD.local").read_text(), re.M)[1],
        "spec": re.search(r"^Version:\s+(\S+)", (ROOT / "packaging/proton-vpn-qt.spec").read_text(), re.M)[1],
        "debian/changelog": re.match(r"proton-vpn-qt \(([^)-]+)", (ROOT / "debian/changelog").read_text())[1],
    }
    assert found == {k: __version__ for k in found}
