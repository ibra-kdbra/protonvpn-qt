"""Update and build the translation catalogues.

    python3 tools/i18n.py update    # collect strings (QML qsTr + Python tr) into src/.../i18n/*.ts
    python3 tools/i18n.py release   # compile .ts -> .qm (the app loads these)

proton_vpn_qt_en.ts only carries English plural forms ("%n server(s)"); every other
language is a full translation. Edit .ts files with Qt Linguist or any text editor.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src/proton_vpn_qt"
I18N = PKG / "i18n"
QT = Path("/usr/lib/qt6/bin")
sys.path.insert(0, str(ROOT / "src"))
from proton_vpn_qt.i18n import CODES, TARGET  # noqa: E402

LANGS = [c for c in CODES if c != "en"]


def tool(name):
    for cand in (QT / name, Path(f"/usr/bin/{name}6"), Path(f"/usr/bin/{name}-qt6"), Path(f"/usr/bin/{name}")):
        if cand.exists():
            return str(cand)
    sys.exit(f"{name} not found (install qt6-tools)")


def update():
    sources = [str(PKG / "qml")] + [str(p) for p in sorted(PKG.glob("*.py"))]
    for lang in LANGS:   # one run per language: -target-language sets its plural rules
        subprocess.run([tool("lupdate"), *sources, "-no-obsolete", "-locations", "relative", "-silent",
                        "-target-language", TARGET.get(lang, lang),
                        "-ts", str(I18N / f"proton_vpn_qt_{lang}.ts")], check=True)
    subprocess.run([tool("lupdate"), *sources, "-pluralonly", "-locations", "none",
                    "-ts", str(I18N / "proton_vpn_qt_en.ts")], check=True)


def release():
    for ts in sorted(I18N.glob("*.ts")):
        subprocess.run([tool("lrelease"), "-silent", str(ts), "-qm", str(ts.with_suffix(".qm"))], check=True)


if __name__ == "__main__":
    {"update": update, "release": release}[sys.argv[1] if len(sys.argv) > 1 else "update"]()
