"""Country outlines for the map highlight.

assets/map/shapes.json holds every land polygon from the Windows client's Map.geojson,
already projected to the map's Web Mercator pixel space. The GeoJSON carries no country
names, so a country's outline is the shape that contains its servers' mean coordinate
(nearest shape for small islands just offshore).
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets" / "map"


@lru_cache(maxsize=1)
def _data():
    meta = json.loads((ASSETS / "meta.json").read_text())
    shapes = json.loads((ASSETS / "shapes.json").read_text())
    return meta, shapes


def _merc(lat):
    lat = max(min(lat, 89.5), -89.5)
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def project(lat: float, lon: float) -> tuple[float, float]:
    meta, _ = _data()
    top, bot = _merc(meta["latMax"]), _merc(meta["latMin"])
    return (lon + 180) / 360 * meta["width"], (top - _merc(lat)) / (top - bot) * meta["height"]


def _inside(x, y, ring) -> bool:
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi:
            hit = not hit
        j = i
    return hit


@lru_cache(maxsize=256)
def outline(lat: float, lon: float) -> str:
    """SVG path (map pixel space) of the land shape at lat/lon, or "" if none is near."""
    if not (lat or lon):
        return ""
    _, shapes = _data()
    x, y = project(lat, lon)
    best, best_d = None, 1e9
    for sh in shapes:
        x0, y0, x1, y1 = sh["bbox"]
        if x0 <= x <= x1 and y0 <= y <= y1:
            inside = sum(_inside(x, y, r) for r in sh["rings"]) % 2 == 1
            if inside:
                best = sh
                break
        d = math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))
        if d < best_d:
            best, best_d = sh, d
    if best is None or (best_d < 1e9 and best_d > 12 and not _contains(best, x, y)):
        return ""
    return "".join("M" + "L".join(f"{px:g},{py:g}" for px, py in r) + "Z" for r in best["rings"])


def _contains(sh, x, y) -> bool:
    return sum(_inside(x, y, r) for r in sh["rings"]) % 2 == 1


class MapTileProvider:
    """image://maptile/<theme>/<x>/<y>/<w>/<h>  → that map-unit region, rendered at the
    requested pixel size with QSvgRenderer (only the visible area is painted, so even a
    2.25x screen at high zoom costs ~tens of ms instead of rasterising the whole world)."""

    @staticmethod
    def create():
        import threading
        from PySide6.QtCore import QRectF, QSize, Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtQuick import QQuickImageProvider
        from PySide6.QtSvg import QSvgRenderer

        files = {"dark": ASSETS / "world.svg", "light": ASSETS / "world-light.svg"}
        data = {k: v.read_bytes() for k, v in files.items()}
        local = threading.local()      # one renderer per loader thread (not thread-safe)

        class _Provider(QQuickImageProvider):
            def __init__(self):
                super().__init__(QQuickImageProvider.ImageType.Image,
                                 QQuickImageProvider.Flag.ForceAsynchronousImageLoading)

            def requestImage(self, id_, size, requested):
                try:
                    theme, x, y, w, h = id_.split("/")[:5]
                    x, y, w, h = float(x), float(y), float(w), float(h)
                except ValueError:
                    return QImage()
                pw = max(1, requested.width() if requested.width() > 0 else int(w))
                ph = max(1, requested.height() if requested.height() > 0 else int(h))
                cache = getattr(local, "r", None)
                if cache is None:
                    cache = local.r = {}
                r = cache.get(theme)
                if r is None:
                    r = cache[theme] = QSvgRenderer(data.get(theme, data["dark"]))
                img = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(Qt.GlobalColor.transparent)
                r.setViewBox(QRectF(x, y, w, h))
                p = QPainter(img)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                r.render(p, QRectF(0, 0, pw, ph))
                p.end()
                if size is not None:
                    size.setWidth(pw)
                    size.setHeight(ph)
                return img

        return _Provider()
