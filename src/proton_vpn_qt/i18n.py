"""Translations: Qt .qm catalogues for the QML and Python strings, and localized country names.

Python strings go through tr() (lupdate collects them under the empty context); QML uses qsTr().
English plurals also come from a catalogue (proton_vpn_qt_en.qm), so "%n server(s)" reads right.
"""
from __future__ import annotations

import json
import locale
import os
import re
import unicodedata
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLocale, QTranslator, Qt

HERE = Path(__file__).resolve().parent
I18N = HERE / "i18n"
# Every language the official Proton VPN Windows app ships (ProtonVPN/win-app Languages.cs),
# as (code, name in that language, Proton's culture). Codes are Qt locale names.
PROTON_LANGUAGES = [
    ("en", "English", "en-US"),
    ("ar", "العربية", "ar-SA"),
    ("be", "Беларуская", "be-BY"),
    ("ca", "Català", "ca-ES"),
    ("cs", "Čeština", "cs-CZ"),
    ("da", "Dansk", "da-DK"),
    ("de", "Deutsch", "de-DE"),
    ("el", "Ελληνικά", "el-GR"),
    ("es_ES", "Español (España)", "es-ES"),
    ("es_419", "Español (Latinoamérica)", "es-419"),
    ("fa", "فارسی", "fa-IR"),
    ("fi", "Suomi", "fi-FI"),
    ("fil", "Filipino", "fil-PH"),
    ("fil_Tglg", "ᜉᜒᜎᜒᜉᜒᜈᜓ (Filipino, Baybayin)", "fil-Tglg"),
    ("fr", "Français", "fr-FR"),
    ("hu", "Magyar", "hu-HU"),
    ("id", "Bahasa Indonesia", "id-ID"),
    ("it", "Italiano", "it-IT"),
    ("ja", "日本語", "ja-JP"),
    ("ka", "ქართული", "ka-GE"),
    ("ko", "한국어", "ko-KR"),
    ("nb", "Norsk (bokmål)", "nb-NO"),
    ("nl", "Nederlands", "nl-NL"),
    ("pl", "Polski", "pl-PL"),
    ("pt_BR", "Português (Brasil)", "pt-BR"),
    ("pt_PT", "Português (Portugal)", "pt-PT"),
    ("ro", "Română", "ro-RO"),
    ("ru", "Русский", "ru-RU"),
    ("sk", "Slovenčina", "sk-SK"),
    ("sl", "Slovenščina", "sl-SI"),
    ("sv", "Svenska", "sv-SE"),
    ("th", "ไทย", "th-TH"),
    ("tr", "Türkçe", "tr-TR"),
    ("uk", "Українська", "uk-UA"),
    ("vi", "Tiếng Việt", "vi-VN"),
    ("zh_CN", "简体中文", "zh-CN"),
    ("zh_TW", "繁體中文", "zh-TW"),
]
LANGUAGES = [("system", "System")] + [(c, n) for c, n, _ in PROTON_LANGUAGES]
CODES = [c for c, _, _ in PROTON_LANGUAGES]
RTL = {"ar", "fa"}
# Qt plural rules / lupdate target language for codes Qt doesn't know as written
TARGET = {"fil_Tglg": "fil", "es_419": "es", "es_ES": "es_ES"}
# a font that covers each non-Latin script (all from Noto); others use the Latin UI font
SCRIPT_FONTS = {
    "ar": "Noto Sans Arabic UI", "fa": "Noto Sans Arabic UI",
    "ja": "Noto Sans CJK JP", "ko": "Noto Sans CJK KR",
    "zh_CN": "Noto Sans CJK SC", "zh_TW": "Noto Sans CJK TC",
    "th": "Noto Sans Thai", "ka": "Noto Sans Georgian", "fil_Tglg": "Noto Sans Tagalog",
}
LATIN_AMERICA = set("AR BO BR CL CO CR CU DO EC GT HN MX NI PA PE PR PY SV US UY VE".split())


def from_locale(name: str) -> str:
    """Qt locale name (de_DE, es_MX, zh_HK, ...) -> one of CODES, or "en"."""
    lang, _, region = name.partition("_")
    if name in CODES:
        return name
    if lang == "es":
        return "es_419" if region in LATIN_AMERICA else "es_ES"
    if lang == "pt":
        return "pt_BR" if region == "BR" else "pt_PT"
    if lang == "zh":
        return "zh_TW" if region in ("TW", "HK", "MO") else "zh_CN"
    if lang in ("tl", "fil"):
        return "fil"
    if lang in ("no", "nn"):
        return "nb"
    return lang if lang in CODES else "en"


def tr(text: str) -> str:
    return QCoreApplication.translate("", text)


def resolve(choice: str) -> str:
    """'system' -> the desktop language if we ship it, else English."""
    if choice and choice != "system":
        return choice if choice in CODES else "en"
    return from_locale(QLocale.system().name())


class Translations:
    def __init__(self, app):
        self.app = app
        self.lang = "en"
        self._translator: QTranslator | None = None

    def apply(self, choice: str) -> str:
        lang = resolve(choice)
        if self._translator is not None:
            self.app.removeTranslator(self._translator)
            self._translator = None
        t = QTranslator(self.app)
        if t.load(str(I18N / f"proton_vpn_qt_{lang}.qm")):
            self.app.installTranslator(t)
            self._translator = t
        self.lang = lang
        set_country_language(lang)
        self.app.setLayoutDirection(Qt.RightToLeft if lang in RTL else Qt.LeftToRight)
        return lang


# ── country names ────────────────────────────────────────────────────────
_country_lang = "en"
_tables: dict[str, dict[str, str]] = {}


def set_country_language(lang: str):
    global _country_lang
    _country_lang = lang


def _strip_marks(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")


def _table(lang: str) -> dict[str, str]:
    if lang not in _tables:
        path = I18N / f"countries_{lang}.json"
        _tables[lang] = json.loads(path.read_text()) if path.exists() else {}
    return _tables[lang]


def _iso_name(cc: str, lang: str) -> str:
    """Fallback: the iso-codes package's translation (Arabic-script diacritics removed)."""
    try:
        import gettext
        data = json.loads(Path("/usr/share/iso-codes/json/iso_3166-1.json").read_text())["3166-1"]
        en = next((c.get("common_name") or c["name"] for c in data if c["alpha_2"] == cc), "")
        if not en:
            return ""
        t = gettext.translation("iso_3166-1", "/usr/share/locale", languages=[lang, lang.split("_")[0]])
        name = t.gettext(en)
        if name == en:
            return ""
        return _strip_marks(name) if lang in RTL else name
    except Exception:
        return ""


def localized_country(cc: str, english: str) -> str:
    if _country_lang == "en" or not cc:
        return english
    cc = cc.upper()
    return _table(_country_lang).get(cc) or _iso_name(cc, _country_lang) or english


def sort_key(name: str):
    try:
        return locale.strxfrm(name)
    except Exception:
        return name


def fold(text: str) -> str:
    """Search folding: case, Arabic diacritics and alef/yeh/teh-marbuta variants."""
    text = _strip_marks(text.lower())
    return re.sub("[أإآ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
