"""Measure how smoothly the interface animates: frame times while scripted motions run.

    python3 tools/perf.py [OUT.json] [--only WORD,WORD] [--repeat N]

Opens the real QML (sample data from tools/preview.py; no account, no VPN) in a 1280x800 window on
the current display, then runs each scenario for a few seconds and records when every frame
reaches the screen. Per scenario it reports the median, 95th and 99th percentile frame interval,
the longest one, the share of janky frames (an interval longer than 1.5 refresh periods), and the
CPU the process spent per frame (stable even when other work slows the machine down).
Run it on a real desktop: under QT_QPA_PLATFORM=offscreen the numbers mean little.
"""
import json
import time
import statistics
import sys
from pathlib import Path

HERE_TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE_TOOLS))
import preview  # noqa: E402  (sample backend and paths)

import math  # noqa: E402

from PySide6.QtCore import QElapsedTimer, QMetaObject, QObject, QPoint, QPointF, QUrl, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QWheelEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

HERE = preview.HERE


def build(app):
    be = preview.DemoBackend("connected")
    flt = preview.CountryFilter(be.countries)
    eng = QQmlApplicationEngine()
    eng.addImportPath(str(HERE / "qml"))
    from proton_vpn_qt.splittunnel import ThemeIconProvider
    eng.addImageProvider("themeicon", ThemeIconProvider())
    ctx = eng.rootContext()
    for k, v in {"vpn": be, "countryList": flt, "cityList": be.cities,
                 "assetsUrl": QUrl.fromLocalFile(str(HERE / "assets")).toString(),
                 "iconPaths": json.loads((HERE / "assets/icons/paths.json").read_text()),
                 "mapMeta": json.loads((HERE / "assets/map/meta.json").read_text()),
                 "mapTiles": json.loads((HERE / "assets/map/tiles/index.json").read_text()),
                 "trayAvailable": False}.items():
        ctx.setContextProperty(k, v)
    eng.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    win = eng.rootObjects()[0]
    win.setWidth(1280)
    win.setHeight(800)
    win.show()
    be.accountChanged.emit()
    return be, flt, eng, win


def summarise(name, stamps, refresh):
    iv = [b - a for a, b in zip(stamps, stamps[1:])]
    if len(iv) < 5:
        return {"scenario": name, "frames": len(stamps), "note": "too few frames (nothing animated)"}
    iv.sort()
    period = 1000.0 / refresh
    pick = lambda q: iv[min(len(iv) - 1, int(q * len(iv)))]  # noqa: E731
    return {"scenario": name, "frames": len(stamps),
            "fps": round(1000.0 * (len(stamps) - 1) / (stamps[-1] - stamps[0]), 1),
            "p50_ms": round(statistics.median(iv), 1), "p95_ms": round(pick(0.95), 1),
            "p99_ms": round(pick(0.99), 1), "max_ms": round(iv[-1], 1),
            "janky_pct": round(100.0 * sum(1 for x in iv if x > 1.5 * period) / len(iv), 1)}


def main():
    args = sys.argv[1:]
    only, repeat = [], 1
    if "--only" in args:
        i = args.index("--only"); only = args[i + 1].split(","); del args[i:i + 2]
    if "--repeat" in args:
        i = args.index("--repeat"); repeat = int(args[i + 1]); del args[i:i + 2]
    out = Path(args[0]) if args else None
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    be, flt, eng, win = build(app)
    refresh = win.screen().refreshRate() or 60.0
    clock = QElapsedTimer()
    clock.start()
    stamps: list[float] = []
    win.frameSwapped.connect(lambda: stamps.append(clock.nsecsElapsed() / 1e6))
    find = lambda name: win.findChild(QObject, name)  # noqa: E731
    results = []

    def run(name, seconds, step=None, every_ms=16):
        """step(n) runs every `every_ms` (n = 0, 1, 2...) while frames are recorded."""
        if only and not any(w in name for w in only):
            return
        for _ in range(repeat):
            run_once(name, seconds, step, every_ms)

    def run_once(name, seconds, step, every_ms):
        QTest.qWait(400)                              # let the previous scenario settle
        stamps.clear()
        cpu0 = time.process_time()                    # all of this process's threads (GUI + render)
        start = clock.elapsed()
        n = 0
        while clock.elapsed() - start < seconds * 1000:
            if step and clock.elapsed() - start >= n * every_ms:
                step(n)
                n += 1
            QTest.qWait(4)
        res = summarise(name, list(stamps), refresh)
        if len(stamps) > 1:
            # CPU the app spends per frame: unlike frame intervals, a busy machine barely moves it
            res["cpu_ms_per_frame"] = round(1000 * (time.process_time() - cpu0) / len(stamps), 2)
        res["cpu_pct"] = round(100 * (time.process_time() - cpu0) / seconds, 1)   # of one core
        results.append(res)
        print(results[-1], flush=True)

    QTest.qWait(1500)                                 # first layout, tile loading
    wmap = find("worldMap")

    run("idle, connected (route animation)", 4)
    run("map fly-to (overview <-> connection)", 6,
        lambda n: QMetaObject.invokeMethod(wmap, "overview" if n % 2 == 0 else "refocus"), 1500)

    def zoom(n):
        b = find("zoomIn" if (n // 3) % 2 == 0 else "zoomOut")   # three steps in, three out
        if b is not None:
            QMetaObject.invokeMethod(b, "clicked")
    run("zoom in/out buttons", 5, zoom, 350)

    centre = QPointF(win.width() * 0.55, win.height() * 0.5)

    def pan(i):
        if i == 0:
            QTest.mousePress(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre.toPoint())
        x = centre.x() + 250 * math.sin(i / 12)
        QTest.mouseMove(win, QPointF(x, centre.y()).toPoint())
    run("drag-pan the map", 4, pan, 16)
    QTest.mouseRelease(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre.toPoint())

    lv = find("countryListView")

    def scroll(n):
        if lv is None:
            return
        pos = lv.mapToScene(QPointF(lv.width() / 2, lv.height() / 2))
        delta = -120 if (n // 10) % 2 == 0 else 120              # ten notches down, ten up
        ev = QWheelEvent(pos, win.mapToGlobal(pos), QPoint(), QPoint(0, delta),
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        QGuiApplication.sendEvent(win, ev)
    run("scroll the country list", 4, scroll, 50)

    home = find("homePage")
    run("open/close settings", 5, lambda n: home.setProperty("settingsOpen", n % 2 == 0), 1000)

    print(f"\nrefresh rate {refresh:.0f} Hz, platform {app.platformName()}")
    if out:
        out.write_text(json.dumps({"refresh_hz": refresh, "platform": app.platformName(),
                                   "results": results}, indent=1))
    win.close()
    app.quit()


if __name__ == "__main__":
    main()
