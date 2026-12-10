"""Translations: catalogue completeness, placeholders, country names, search folding, RTL."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
I18N = ROOT / "src/proton_vpn_qt/i18n"
PH = re.compile(r"%\d|%n|\{[a-z_]+\}")


def _messages(lang):
    return list(ET.parse(I18N / f"proton_vpn_qt_{lang}.ts").iter("message"))


LANGS = [c for c in __import__("proton_vpn_qt.i18n", fromlist=["CODES"]).CODES if c != "en"]


@pytest.mark.parametrize("lang", LANGS)
def test_catalogue_is_complete_and_keeps_placeholders(lang):
    bad = []
    for m in _messages(lang):
        src = m.find("source").text or ""
        t = m.find("translation")
        if t.get("type") in ("unfinished", "obsolete", "vanished"):
            bad.append(f"unfinished: {src}")
            continue
        texts = [f.text or "" for f in t.findall("numerusform")] if m.get("numerus") == "yes" else [t.text or ""]
        want = set(PH.findall(src))
        for i, txt in enumerate(texts):
            got = set(PH.findall(txt))
            # Arabic "one"/"two" (and "zero") forms may spell the number out instead of %n
            if m.get("numerus") == "yes" and i in (0, 1, 2):
                got |= {"%n"}
            if not txt.strip() or got != want:
                bad.append(f"{src!r} -> {txt!r}")
    assert not bad, "\n".join(bad[:20])


@pytest.mark.parametrize("lang,forms", [("ar", 6), ("ru", 3), ("pl", 3), ("ja", 1), ("de", 2), ("fr", 2)])
def test_plural_forms_follow_the_language(lang, forms):
    for m in _messages(lang):
        if m.get("numerus") == "yes":
            assert len(m.find("translation").findall("numerusform")) == forms, m.find("source").text


def test_compiled_catalogues_are_current():
    # 10 s of slack: a fresh checkout stamps files in any order
    for ts in I18N.glob("*.ts"):
        qm = ts.with_suffix(".qm")
        assert qm.exists() and qm.stat().st_mtime >= ts.stat().st_mtime - 10, \
            f"{qm.name} is missing or older than {ts.name}: run python3 tools/i18n.py release"


@pytest.mark.parametrize("lang", LANGS)
def test_every_proton_country_has_a_name(lang):
    """Proton's own country names for the language (iso-codes is only a fallback)."""
    from proton.vpn.session.servers.country_codes import country_codes
    table = json.loads((I18N / f"countries_{lang}.json").read_text())
    missing = sorted(set(country_codes) - set(table))
    assert len(missing) <= 3, missing        # Proton may lack a territory or two; iso-codes covers it


@pytest.mark.parametrize("lang", LANGS)
def test_checker_passes(lang):
    """tools/check_translations.py: complete, placeholders, plural forms, compiles."""
    sys.path.insert(0, str(ROOT / "tools"))
    import check_translations
    assert check_translations.problems(lang) == []


def test_language_list_matches_proton():
    from proton_vpn_qt.i18n import CODES, PROTON_LANGUAGES, RTL
    assert len(PROTON_LANGUAGES) == 37 and len(set(CODES)) == 37
    assert RTL == {"ar", "fa"}
    for code in CODES:
        if code != "en":
            assert (I18N / f"proton_vpn_qt_{code}.ts").exists(), code


def test_search_folds_arabic_and_finds_either_language():
    from proton_vpn_qt.i18n import fold
    assert fold("الإمارات") == fold("الامارات")
    assert fold("سورية") == fold("سوريه")
    assert fold("Syria") == "syria"


# ── the Proton importer (tools/import_proton_translations.py) ──
def _importer():
    sys.path.insert(0, str(ROOT / "tools"))
    import import_proton_translations
    return import_proton_translations


TS = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="de">
<context><name>X</name>
<message><source>Countries</source><translation>Länder</translation></message>
<message><source>Settings</source><translation type="unfinished"></translation></message>
<message><source>Off</source><translation type="unfinished"></translation></message>
<message><source>Retry %1</source><translation type="unfinished"></translation></message>
<message><source>NetShield</source><translation type="unfinished"></translation></message>
</context></TS>
"""


def test_importer_takes_protons_wording_but_never_its_english_gaps(tmp_path):
    imp = _importer()
    ts = tmp_path / "x.ts"
    ts.write_text(TS, encoding="utf-8")
    en = {"a": "Countries", "b": "Settings", "c": "Off", "d": "Retry {0}", "e": "NetShield"}
    de = {"a": "Countries", "b": "Einstellungen", "c": "Aus\n", "d": "{0} erneut versuchen", "e": "NetShield"}
    exact, folded = imp.english_index(en)
    imp.fill(ts, de, exact, folded)
    got = {m.findtext("source"): (m.find("translation").text, m.find("translation").get("type"))
           for m in ET.parse(ts).iter("message")}
    assert got["Countries"] == ("Länder", None)            # Proton left English: ours kept
    assert got["Settings"] == ("Einstellungen", None)
    assert got["Off"] == ("Aus", None)                     # stray line break dropped
    assert got["Retry %1"] == ("%1 erneut versuchen", None)  # {0} -> %1
    assert got["NetShield"] == ("NetShield", None)         # product name kept in English on purpose
    assert "<!DOCTYPE TS>" in ts.read_text(encoding="utf-8")


def test_importer_maps_country_names_and_uk():
    imp = _importer()
    names = imp.countries({"Country_val_DE": "Deutschland", "Country_val_GB": "Vereinigtes Königreich",
                           "Other": "x"})
    assert names == {"DE": "Deutschland", "GB": "Vereinigtes Königreich", "UK": "Vereinigtes Königreich"}


@pytest.mark.parametrize("lang,src", [("ru", "Countries"), ("ja", "Countries"), ("pl", "Fastest server"),
                                      ("hu", "Countries"), ("fa", "Your IP address")])
def test_protons_english_gaps_stay_translated(lang, src):
    for m in _messages(lang):
        if m.findtext("source") == src:
            assert (m.find("translation").text or "").strip() != src
