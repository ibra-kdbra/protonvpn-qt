#!/usr/bin/env python3
"""Pre-render the world map into a tile pyramid (like web maps), for both themes.

  QT_QPA_PLATFORM=offscreen python3 tools/build_tiles.py

Writes src/proton_vpn_qt/assets/map/tiles/<theme>/<level>/<col>_<row>.png and
tiles/index.json. Level L is the whole world rendered 2048 * 2**L px wide, cut into
512 px tiles; all-ocean tiles are skipped (the app draws the ocean itself).
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "proton_vpn_qt" / "assets" / "map"
TILE = 512
LEVELS = (0, 1, 2, 3)          # 2048, 4096, 8192, 16384 px wide
THEMES = {"dark": "world.svg", "light": "world-light.svg"}

_app = None
_renderers = {}


def _render(job):
    global _app
    theme, level, col, row = job
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    if _app is None:
        _app = QGuiApplication.instance() or QGuiApplication([])
    meta = json.loads((ROOT / "meta.json").read_text())
    full_w = 2048 * 2 ** level
    k = meta["width"] / full_w                       # map units per pixel
    r = _renderers.get((theme, level))
    if r is None:
        # border drawn ~1.1 px wide on every level (not scaled up with the zoom)
        import re
        from PySide6.QtCore import QByteArray
        svg = (ROOT / THEMES[theme]).read_text()
        svg = re.sub(r'stroke-width="[0-9.]+"', f'stroke-width="{1.1 * k:.4f}"', svg)
        r = _renderers[(theme, level)] = QSvgRenderer(QByteArray(svg.encode()))
    x0, y0 = col * TILE * k, row * TILE * k
    img = QImage(TILE, TILE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    r.setViewBox(QRectF(x0, y0, TILE * k, TILE * k))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, TILE, TILE))
    p.end()
    # skip tiles with no land at all (the app paints the ocean itself)
    alpha = img.convertToFormat(QImage.Format.Format_Alpha8)
    if not any(bytes(alpha.constBits())[: alpha.sizeInBytes()]):
        return None
    out = ROOT / "tiles" / theme / str(level) / f"{col}_{row}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    # full colour (a palette shifts the land's purple tint); flat areas compress well
    img.convertToFormat(QImage.Format.Format_ARGB32).save(str(out), "PNG", 0)
    return f"{theme}/{level}/{col}_{row}"


def main():
    meta = json.loads((ROOT / "meta.json").read_text())
    aspect = meta["height"] / meta["width"]
    jobs, levels = [], {}
    for level in LEVELS:
        full_w = 2048 * 2 ** level
        cols = -(-full_w // TILE)
        rows = -(-int(full_w * aspect) // TILE)
        levels[level] = {"width": full_w, "cols": cols, "rows": rows}
        for theme in THEMES:
            jobs += [(theme, level, c, r) for c in range(cols) for r in range(rows)]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        present = [t for t in ex.map(_render, jobs, chunksize=8) if t]
    index = {"tile": TILE, "levels": levels, "present": sorted(present)}
    (ROOT / "tiles" / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    size = sum(f.stat().st_size for f in (ROOT / "tiles").rglob("*.png"))
    print(f"{len(present)} tiles written of {len(jobs)} ({size // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
