"""Check translation catalogues: complete, placeholders intact, compile cleanly.

    python3 tools/check_translations.py            # all languages
    python3 tools/check_translations.py de fr      # some

Exit status 1 and a list of problems if anything is wrong. Used by tests/test_i18n.py.
"""
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "src/proton_vpn_qt/i18n"
PH = re.compile(r"%\d|%n|\{[a-z_]+\}")
from i18n import find_tool  # noqa: E402  (tools/i18n.py)
LRELEASE = find_tool("lrelease")


def problems(lang: str) -> list[str]:
    out = []
    ts = I18N / f"proton_vpn_qt_{lang}.ts"
    if not ts.exists():
        return [f"{lang}: {ts.name} missing"]
    for m in ET.parse(ts).iter("message"):
        src = m.findtext("source") or ""
        t = m.find("translation")
        if t.get("type") in ("unfinished", "obsolete", "vanished"):
            out.append(f"{lang}: unfinished: {src[:70]!r}")
            continue
        want = set(PH.findall(src))
        if m.get("numerus") == "yes":
            forms = [f.text or "" for f in t.findall("numerusform")]
            for i, f in enumerate(forms):
                got = set(PH.findall(f))
                # a form for exactly one/two may spell the number out; the last form must show it
                if i < len(forms) - 1:
                    got |= {"%n"}
                if not f.strip() or got != want:
                    out.append(f"{lang}: plural form {i} of {src[:50]!r}: {f[:60]!r}")
        else:
            txt = t.text or ""
            if not txt.strip():
                out.append(f"{lang}: empty: {src[:70]!r}")
            elif set(PH.findall(txt)) != want:
                out.append(f"{lang}: placeholders {sorted(want)} vs {sorted(set(PH.findall(txt)))}: {src[:50]!r}")
            elif src.startswith(" ") != txt.startswith(" "):
                out.append(f"{lang}: leading space differs: {src[:50]!r}")
    if LRELEASE is None:
        return out + [f"{lang}: lrelease not found (install Qt 6's linguist tools or PySide6)"]
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([LRELEASE, str(ts), "-qm", f"{d}/x.qm"], capture_output=True, text=True)
        if r.returncode != 0 or "unfinished" in r.stdout and " 0 unfinished" not in r.stdout:
            out.append(f"{lang}: lrelease: {r.stdout.strip()} {r.stderr.strip()}")
    return out


def main(langs):
    if not langs:
        langs = sorted(p.stem.removeprefix("proton_vpn_qt_") for p in I18N.glob("proton_vpn_qt_*.ts")
                       if not p.stem.endswith("_en"))
    bad = [p for lang in langs for p in problems(lang)]
    for p in bad[:200]:
        print(p)
    print(f"{len(langs)} language(s), {len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
