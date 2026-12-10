"""Fill our catalogues from the official Proton VPN Windows app's translations (GPL-3.0).

    python3 tools/import_proton_translations.py <win-app>/src/Client/Localization/ProtonVPN.Client.Localization/Strings

For every language Proton ships: messages whose English text is the same as one of Proton's
strings get Proton's translation (so shared terms match the official app exactly), and
src/proton_vpn_qt/i18n/countries_<lang>.json gets Proton's country names. Strings only this
app has are left for translators (type="unfinished"). Run tools/i18n.py release afterwards.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from proton_vpn_qt.i18n import PROTON_LANGUAGES  # noqa: E402

I18N = ROOT / "src/proton_vpn_qt/i18n"


# words Proton deliberately keeps in English (product / feature names, loanwords it uses)
KEEP_ENGLISH = {"NetShield", "Secure Core", "Stealth", "WireGuard", "OpenVPN", "Smart", "Tor", "P2P",
                "VPN Accelerator", "Kill switch", "Split tunneling", "Port forwarding", "Malware",
                "Standard", "Advanced", "via %1", "Proton VPN"}


def resw(path: Path) -> dict:
    return {d.get("name"): (d.findtext("value") or "") for d in ET.parse(path).getroot().iter("data")}


def qt_placeholders(text: str) -> str:
    """Proton's .NET {0} {1} -> Qt's %1 %2."""
    return re.sub(r"\{(\d)\}", lambda m: "%" + str(int(m.group(1)) + 1), text)


def key(text: str) -> str:
    return qt_placeholders(text).replace("...", "…").replace("’", "'").strip()


def english_index(en: dict) -> tuple[dict, dict]:
    exact, folded = {}, {}
    for name, value in en.items():
        if value.strip():
            exact.setdefault(key(value), name)
            folded.setdefault(key(value).lower(), name)
    return exact, folded


def fill(ts_path: Path, theirs: dict, exact: dict, folded: dict) -> tuple[int, int]:
    tree = ET.parse(ts_path)
    filled = total = 0
    for m in tree.iter("message"):
        if m.get("numerus") == "yes":
            continue
        total += 1
        src = m.findtext("source") or ""
        name = exact.get(key(src)) or folded.get(key(src).lower())
        value = theirs.get(name, "") if name else ""
        if not value.strip():
            continue
        if key(value) == key(src) and any(c.islower() for c in src) and src.strip() not in KEEP_ENGLISH:
            continue      # Proton left this one in English: keep ours (translated by hand)
        t = m.find("translation")
        t.text = qt_placeholders(value).strip().replace("\xa0", " ") if not src[:1].isspace() else qt_placeholders(value)
        t.attrib.pop("type", None)
        filled += 1
    tree.write(ts_path, encoding="utf-8", xml_declaration=True)
    text = ts_path.read_text(encoding="utf-8")
    if "<!DOCTYPE TS>" not in text:
        ts_path.write_text(text.replace("?>\n", "?>\n<!DOCTYPE TS>\n", 1), encoding="utf-8")
    return filled, total


def countries(theirs: dict) -> dict:
    out = {}
    for name, value in theirs.items():
        m = re.fullmatch(r"Country_val_([A-Z]{2})", name)
        if m and value.strip():
            out[m.group(1)] = value.strip()
    if "GB" in out and "UK" not in out:
        out["UK"] = out["GB"]          # Proton's server list uses UK for the United Kingdom
    return out


def main(strings_dir: str):
    base = Path(strings_dir)
    exact, folded = english_index(resw(base / "en-US" / "Resources.resw"))
    for code, _name, culture in PROTON_LANGUAGES:
        if code == "en":
            continue
        theirs = resw(base / culture / "Resources.resw")
        filled, total = fill(I18N / f"proton_vpn_qt_{code}.ts", theirs, exact, folded)
        names = countries(theirs)
        (I18N / f"countries_{code}.json").write_text(
            json.dumps(dict(sorted(names.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{code:9} {filled:3}/{total} from Proton, {len(names)} country names")


if __name__ == "__main__":
    main(sys.argv[1])
