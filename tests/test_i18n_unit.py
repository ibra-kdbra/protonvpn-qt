"""Unit tests for proton_vpn_qt.i18n: locale mapping, catalogue switching, layout direction,
localized country names (tables + iso-codes fallback), search folding and sort keys.

Catalogue content is still being translated, so tests that need a real translation build a
tiny .qm in tmp_path with lrelease instead of relying on the shipped files.
"""
import json
import os
import shutil
import subprocess
import sys
import types
import unicodedata
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QObject, Qt, QTranslator  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from proton_vpn_qt import i18n  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from i18n import find_tool  # noqa: E402  (tools/i18n.py)
LRELEASE = find_tool("lrelease") or "lrelease"


@pytest.fixture(autouse=True)
def _reset_country_state(monkeypatch):
    monkeypatch.setattr(i18n, "_tables", {})
    yield
    i18n.set_country_language("en")


# ── from_locale / resolve ────────────────────────────────────────────────
@pytest.mark.parametrize("name, code", [
    ("de_DE", "de"), ("de", "de"), ("fr_CA", "fr"), ("ar_EG", "ar"), ("fa_IR", "fa"),
    ("en_US", "en"), ("en_GB", "en"),
    ("es_MX", "es_419"), ("es_AR", "es_419"), ("es_US", "es_419"), ("es_ES", "es_ES"),
    ("es", "es_ES"), ("es_FR", "es_ES"), ("es_419", "es_419"),
    ("pt_BR", "pt_BR"), ("pt_PT", "pt_PT"), ("pt", "pt_PT"), ("pt_AO", "pt_PT"),
    ("zh_CN", "zh_CN"), ("zh_TW", "zh_TW"), ("zh_HK", "zh_TW"), ("zh_MO", "zh_TW"),
    ("zh_SG", "zh_CN"), ("zh", "zh_CN"),
    ("tl_PH", "fil"), ("fil_PH", "fil"), ("fil_Tglg", "fil_Tglg"),
    ("nn_NO", "nb"), ("no_NO", "nb"), ("nb_NO", "nb"),
    ("xx_YY", "en"), ("C", "en"), ("", "en"), ("eo", "en"),
])
def test_from_locale(name, code):
    assert i18n.from_locale(name) == code


def test_every_shipped_code_maps_to_itself():
    for code in i18n.CODES:
        assert i18n.from_locale(code) == code
    assert i18n.LANGUAGES[0] == ("system", "System")
    assert [c for c, _ in i18n.LANGUAGES[1:]] == i18n.CODES


@pytest.mark.parametrize("choice, code", [("de", "de"), ("ar", "ar"), ("zh_TW", "zh_TW"),
                                          ("klingon", "en"), ("es", "en")])
def test_resolve_explicit_choice(choice, code):
    assert i18n.resolve(choice) == code


@pytest.mark.parametrize("choice", ["system", "", None])
@pytest.mark.parametrize("sysname, code", [("pt_BR", "pt_BR"), ("es_MX", "es_419"), ("ja_JP", "ja"),
                                           ("xx_XX", "en")])
def test_resolve_system_uses_desktop_locale(monkeypatch, choice, sysname, code):
    fake = types.SimpleNamespace(system=lambda: types.SimpleNamespace(name=lambda: sysname))
    monkeypatch.setattr(i18n, "QLocale", fake)
    assert i18n.resolve(choice) == code


def test_tr_without_catalogue_returns_source():
    assert i18n.tr("A string nobody translates 1234") == "A string nobody translates 1234"


# ── Translations.apply ───────────────────────────────────────────────────
class FakeApp(QObject):
    """Records what Translations does to the application instead of touching the real one."""

    def __init__(self):
        super().__init__()
        self.installed, self.removed, self.direction = [], [], None

    def installTranslator(self, t):
        self.installed.append(t)

    def removeTranslator(self, t):
        self.removed.append(t)

    def setLayoutDirection(self, d):
        self.direction = d


def _make_qm(dirpath: Path, lang: str, pairs: dict) -> Path:
    msgs = "".join(f"<message><source>{s}</source><translation>{t}</translation></message>"
                   for s, t in pairs.items())
    ts = dirpath / f"proton_vpn_qt_{lang}.ts"
    ts.write_text('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n'
                  f'<TS version="2.1" language="{lang}"><context><name></name>{msgs}</context></TS>\n')
    qm = ts.with_suffix(".qm")
    subprocess.run([LRELEASE, "-silent", str(ts), "-qm", str(qm)], check=True, timeout=30)
    return qm


@pytest.fixture
def catalogues(tmp_path, monkeypatch):
    if not find_tool("lrelease"):
        pytest.skip("lrelease not installed")
    _make_qm(tmp_path, "de", {"Quick connect": "Schnellverbindung"})
    _make_qm(tmp_path, "ar", {"Quick connect": "اتصال سريع"})
    (tmp_path / "countries_de.json").write_text(json.dumps({"CH": "Schweiz"}))
    monkeypatch.setattr(i18n, "I18N", tmp_path)
    return tmp_path


def test_apply_installs_catalogue_and_sets_direction(catalogues):
    app = FakeApp()
    tr = i18n.Translations(app)
    assert tr.lang == "en" and tr._translator is None
    assert tr.apply("de") == "de"
    assert tr.lang == "de"
    assert len(app.installed) == 1 and app.removed == []
    assert app.installed[0].translate("", "Quick connect") == "Schnellverbindung"
    assert app.direction == Qt.LeftToRight
    assert i18n.localized_country("ch", "Switzerland") == "Schweiz"


def test_apply_switches_catalogue_and_goes_rtl(catalogues):
    app = FakeApp()
    tr = i18n.Translations(app)
    tr.apply("de")
    first = app.installed[0]
    assert tr.apply("ar") == "ar"
    assert app.removed == [first]                               # old catalogue uninstalled
    assert app.installed[-1].translate("", "Quick connect") == "اتصال سريع"
    assert app.direction == Qt.RightToLeft
    assert tr._translator is app.installed[-1]


def test_apply_language_without_catalogue(catalogues):
    """fa has no .qm here: the previous catalogue is removed, none installed, still RTL."""
    app = FakeApp()
    tr = i18n.Translations(app)
    tr.apply("de")
    assert tr.apply("fa") == "fa"
    assert len(app.installed) == 1 and len(app.removed) == 1
    assert tr._translator is None
    assert app.direction == Qt.RightToLeft
    tr.apply("fr")
    assert len(app.removed) == 1                                # nothing left to remove
    assert app.direction == Qt.LeftToRight


def test_apply_unknown_and_system(catalogues, monkeypatch):
    app = FakeApp()
    tr = i18n.Translations(app)
    assert tr.apply("zz") == "en"
    monkeypatch.setattr(i18n, "QLocale", types.SimpleNamespace(
        system=lambda: types.SimpleNamespace(name=lambda: "de_AT")))
    assert tr.apply("system") == "de"
    assert app.installed[-1].translate("", "Quick connect") == "Schnellverbindung"


@pytest.mark.parametrize("lang, rtl", [("ar", True), ("en", False)])
def test_apply_shipped_catalogues(lang, rtl):
    """The shipped ar and en catalogues load (content is not checked)."""
    if not (i18n.I18N / f"proton_vpn_qt_{lang}.qm").exists():
        pytest.skip(f"{lang}.qm not built")
    app = FakeApp()
    tr = i18n.Translations(app)
    assert tr.apply(lang) == lang
    assert len(app.installed) == 1 and isinstance(app.installed[0], QTranslator)
    assert not app.installed[0].isEmpty()
    assert app.direction == (Qt.RightToLeft if rtl else Qt.LeftToRight)


def test_apply_on_real_application_translates_tr(catalogues):
    tr = i18n.Translations(APP)
    before = APP.layoutDirection()
    try:
        tr.apply("de")
        assert i18n.tr("Quick connect") == "Schnellverbindung"
        tr.apply("ar")
        assert APP.layoutDirection() == Qt.RightToLeft
        assert i18n.tr("Quick connect") == "اتصال سريع"
    finally:
        if tr._translator is not None:
            APP.removeTranslator(tr._translator)
        APP.setLayoutDirection(before)
    assert i18n.tr("Quick connect") != "Schnellverbindung"


def test_language_tables_are_consistent():
    assert i18n.RTL == {"ar", "fa"}
    assert set(i18n.SCRIPT_FONTS) <= set(i18n.CODES)
    assert set(i18n.TARGET) <= set(i18n.CODES)
    assert len(set(i18n.CODES)) == len(i18n.CODES) == 37


# ── localized_country ────────────────────────────────────────────────────
@pytest.fixture
def tables(tmp_path, monkeypatch):
    (tmp_path / "countries_xx.json").write_text(json.dumps({"CH": "Suisse-X", "DE": ""}))
    monkeypatch.setattr(i18n, "I18N", tmp_path)
    iso_calls = []

    def fake_iso(cc, lang):
        iso_calls.append((cc, lang))
        return {"DE": "Allemagne-ISO"}.get(cc, "")
    monkeypatch.setattr(i18n, "_iso_name", fake_iso)
    return iso_calls


def test_country_english_is_passthrough(tables):
    i18n.set_country_language("en")
    assert i18n.localized_country("CH", "Switzerland") == "Switzerland"
    assert tables == []


def test_country_empty_code(tables):
    i18n.set_country_language("xx")
    assert i18n.localized_country("", "Somewhere") == "Somewhere"


def test_country_table_then_iso_then_english(tables):
    i18n.set_country_language("xx")
    assert i18n.localized_country("ch", "Switzerland") == "Suisse-X"     # table, upper-cased
    assert i18n.localized_country("DE", "Germany") == "Allemagne-ISO"   # empty entry → iso-codes
    assert i18n.localized_country("JP", "Japan") == "Japan"             # neither → English
    assert ("JP", "xx") in tables and ("CH", "xx") not in tables


def test_country_missing_table_cached_as_empty(tables):
    i18n.set_country_language("yy")
    assert i18n.localized_country("CH", "Switzerland") == "Switzerland"
    assert i18n._tables["yy"] == {}


def test_country_table_is_loaded_once(tables, monkeypatch):
    i18n.set_country_language("xx")
    i18n.localized_country("CH", "Switzerland")
    (i18n.I18N / "countries_xx.json").write_text(json.dumps({"CH": "changed"}))
    assert i18n.localized_country("CH", "Switzerland") == "Suisse-X"


@pytest.mark.parametrize("lang", ["ar", "de", "fr", "ja", "zh_CN"])
def test_shipped_tables_are_valid(lang):
    path = i18n.I18N / f"countries_{lang}.json"
    if not path.exists():
        pytest.skip("table not shipped")
    data = json.loads(path.read_text())
    assert isinstance(data, dict)
    assert all(k == k.upper() and len(k) == 2 for k in data)


# ── _iso_name (iso-codes fallback) ───────────────────────────────────────
@pytest.fixture
def fake_iso(tmp_path, monkeypatch):
    data = {"3166-1": [
        {"alpha_2": "SY", "name": "Syrian Arab Republic", "common_name": "Syria"},
        {"alpha_2": "DE", "name": "Germany"},
        {"alpha_2": "FR", "name": "France"},
    ]}
    (tmp_path / "iso.json").write_text(json.dumps(data))
    real = Path
    monkeypatch.setattr(i18n, "Path", lambda p: real(tmp_path / "iso.json")
                        if str(p).endswith("iso_3166-1.json") else real(p))
    catalog = {"Syria": "سُورِيَا", "Germany": "Deutschland"}
    seen = []

    def translation(domain, localedir, languages):
        seen.append((domain, localedir, languages))
        if languages[0] == "missing":
            raise FileNotFoundError(languages[0])
        return types.SimpleNamespace(gettext=lambda s: catalog.get(s, s))
    import gettext
    monkeypatch.setattr(gettext, "translation", translation)
    return seen


def test_iso_name_translates_common_name(fake_iso):
    assert i18n._iso_name("DE", "de_DE") == "Deutschland"
    assert fake_iso[-1] == ("iso_3166-1", "/usr/share/locale", ["de_DE", "de"])


def test_iso_name_strips_arabic_marks_for_rtl(fake_iso):
    name = i18n._iso_name("SY", "ar")
    assert name == "سوريا"
    assert not any(unicodedata.category(c) == "Mn" for c in name)


def test_iso_name_keeps_marks_for_ltr(fake_iso):
    assert i18n._iso_name("SY", "de") == "سُورِيَا"


def test_iso_name_untranslated_unknown_or_missing(fake_iso):
    assert i18n._iso_name("FR", "de") == ""        # translation == English
    assert i18n._iso_name("ZZ", "de") == ""        # not in iso-codes
    assert i18n._iso_name("DE", "missing") == ""   # no catalogue → exception swallowed


def test_iso_name_without_iso_codes(monkeypatch, tmp_path):
    real = Path
    monkeypatch.setattr(i18n, "Path", lambda p: real(tmp_path / "absent.json"))
    assert i18n._iso_name("DE", "de") == ""


@pytest.mark.skipif(not Path("/usr/share/iso-codes/json/iso_3166-1.json").exists()
                    or not Path("/usr/share/locale/de/LC_MESSAGES/iso_3166-1.mo").exists(),
                    reason="iso-codes translations not installed")
def test_iso_name_real_system_data():
    assert i18n._iso_name("DE", "de") == "Deutschland"
    i18n.set_country_language("de_NOTABLE")          # no table for this code → iso-codes for "de"
    assert i18n.localized_country("DE", "Germany") == "Deutschland"


# ── fold / sort_key ──────────────────────────────────────────────────────
@pytest.mark.parametrize("text, folded", [
    ("Syria", "syria"), ("ÉCOSSE", "ecosse"), ("Curaçao", "curacao"), ("Türkiye", "turkiye"),
    ("الإمارات", "الامارات"), ("أنغولا", "انغولا"), ("آيسلندا", "ايسلندا"),
    ("سورية", "سوريه"), ("مصرى", "مصري"), ("سُورِيَا", "سوريا"),
])
def test_fold(text, folded):
    assert i18n.fold(text) == folded


def test_fold_makes_variants_equal():
    assert i18n.fold("الإمارات") == i18n.fold("الامارات") == i18n.fold("الأمارات")


def test_sort_key_orders_names():
    names = ["Zambia", "Albania", "Mexico"]
    assert sorted(names, key=i18n.sort_key) == ["Albania", "Mexico", "Zambia"]
    assert isinstance(i18n.sort_key("x"), str)


def test_sort_key_falls_back_on_error(monkeypatch):
    def boom(s):
        raise OSError("bad locale")
    monkeypatch.setattr(i18n.locale, "strxfrm", boom)
    assert i18n.sort_key("Ägypten") == "Ägypten"
