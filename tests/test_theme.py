"""Theme contrast and motion: the WCAG numbers from the UX critique, kept from regressing.

Reads the colour tokens straight from Theme.qml (both themes), composites alpha colours over
the surface they sit on, and checks the pairs that failed before.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
THEME = (ROOT / "src/proton_vpn_qt/qml/theme/Theme.qml").read_text()


def tokens(light: bool) -> dict:
    out = {}
    for name, a, b in re.findall(r'property color (\w+): light \? "(#\w+)" : "(#\w+)"', THEME):
        out[name] = a if light else b
    for name, v in re.findall(r'property color (\w+): "(#\w+)"', THEME):
        out[name] = v
    return out


def _rgb(c):
    c = c.lstrip("#")
    a = 1.0
    if len(c) == 8:
        a, c = int(c[:2], 16) / 255, c[2:]
    return [int(c[i:i + 2], 16) for i in (0, 2, 4)], a


def over(fg, bg):
    (f, a), (b, _) = _rgb(fg), _rgb(bg)
    return "#" + "".join("%02X" % round(f[i] * a + b[i] * (1 - a)) for i in range(3))


def ratio(fg, bg):
    fg = over(fg, bg)

    def lum(c):
        ch = [v / 255 for v in _rgb(c)[0]]
        ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# (foreground, background, minimum) — background "card" = interactionDefault over bgNorm
PAIRS = [
    ("textNorm", "bgNorm", 4.5), ("textWeak", "bgNorm", 4.5), ("textWeak", "card", 4.5),
    ("textHint", "bgNorm", 4.5), ("textHint", "bgWeak", 4.5), ("textHint", "card", 4.5),
    ("textOnAccent", "interactionNorm", 4.5),
    ("vpnGreen", "bgNorm", 4.5), ("vpnGreen", "mapBackground", 4.5),
    ("success", "bgNorm", 4.5), ("warning", "bgNorm", 4.5), ("warning", "mapBackground", 4.5),
    ("danger", "bgNorm", 4.5), ("link", "bgNorm", 4.5),
    ("borderControl", "bgNorm", 3), ("borderControl", "card", 3), ("borderControl", "bgWeak", 3),
    ("borderFocus", "bgNorm", 3), ("pinNeutral", "mapBackground", 3),
]


@pytest.mark.parametrize("light", [False, True], ids=["dark", "light"])
@pytest.mark.parametrize("fg,bg,minimum", PAIRS)
def test_contrast(light, fg, bg, minimum):
    t = tokens(light)
    t["card"] = over(t["interactionDefault"], t["bgNorm"])
    assert ratio(t[fg], t[bg]) >= minimum, f"{fg} on {bg}: {ratio(t[fg], t[bg]):.2f} < {minimum}"


def test_no_colours_hard_coded_outside_the_theme():
    """Colours belong in Theme.qml so both themes get them; profile colours are user data."""
    qml = ROOT / "src/proton_vpn_qt/qml"
    bad = []
    for f in qml.rglob("*.qml"):
        if f.name == "Theme.qml":
            continue
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r'"#[0-9A-Fa-f]{6,8}"|"white"|"black"|Qt\.rgba', line) and "colors:" not in line:
                bad.append(f"{f.relative_to(qml)}:{n}: {line.strip()}")
    assert not bad, "\n".join(bad)


def test_motion_scale_reads_kde_and_env(tmp_path, monkeypatch):
    from proton_vpn_qt.extras import motion_scale
    monkeypatch.delenv("PROTON_VPN_QT_MOTION", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert motion_scale() == 1.0
    (tmp_path / "kdeglobals").write_text("[General]\nAnimationDurationFactor=9\n[KDE]\nAnimationDurationFactor=0.7\n")
    assert motion_scale() == 0.7
    (tmp_path / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=0\n")
    assert motion_scale() == 0.0
    monkeypatch.setenv("PROTON_VPN_QT_MOTION", "0.5")
    assert motion_scale() == 0.5


def test_every_label_is_plain_text():
    """Text and Label render HTML when a string starts with "<": an error or server name from
    the network could then load an image outside the tunnel. Only the reset-password link is
    rich, and its text is ours."""
    import re
    from pathlib import Path
    qml = Path(__file__).resolve().parents[1] / "src/proton_vpn_qt/qml"
    rich = []
    for p in qml.rglob("*.qml"):
        lines = p.read_text().split("\n")
        for i, line in enumerate(lines):
            if re.search(r"\b(Text|Label)\s*\{", line) and "Text.PlainText" not in "".join(lines[i:i + 4]):
                rich.append((p.name, "reset-password" in "".join(lines[i:i + 2])))
    assert rich == [("LoginPage.qml", True)]
