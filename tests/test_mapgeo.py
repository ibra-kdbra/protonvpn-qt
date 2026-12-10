"""Unit tests for proton_vpn_qt.mapgeo: projection, point-in-polygon, country outlines, map tiles."""
import math
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from proton_vpn_qt import mapgeo  # noqa: E402

META = mapgeo._data()[0]


# ── projection ───────────────────────────────────────────────────────────
def test_project_corners_and_edges():
    w, h = META["width"], META["height"]
    assert mapgeo.project(META["latMax"], -180) == pytest.approx((0.0, 0.0))
    assert mapgeo.project(META["latMin"], 180) == pytest.approx((w, h))
    x, _ = mapgeo.project(0, 0)
    assert x == pytest.approx(w / 2)


def test_project_is_monotonic():
    ys = [mapgeo.project(lat, 0)[1] for lat in (70, 40, 0, -30, -55)]
    assert ys == sorted(ys)                     # north is up
    xs = [mapgeo.project(0, lon)[0] for lon in (-170, -20, 0, 90, 179)]
    assert xs == sorted(xs)


def test_mercator_clamps_poles():
    assert mapgeo._merc(95) == mapgeo._merc(89.5)
    assert mapgeo._merc(-120) == mapgeo._merc(-89.5)
    assert mapgeo._merc(0) == pytest.approx(0.0)
    assert math.isfinite(mapgeo._merc(90))


# ── _inside ──────────────────────────────────────────────────────────────
SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]
L_SHAPE = [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)]


@pytest.mark.parametrize("pt, want", [((5, 5), True), ((0.1, 9.9), True), ((-1, 5), False),
                                      ((5, 11), False), ((15, 15), False)])
def test_inside_square(pt, want):
    assert mapgeo._inside(*pt, SQUARE) is want


def test_inside_concave():
    assert mapgeo._inside(2, 8, L_SHAPE)
    assert mapgeo._inside(8, 2, L_SHAPE)
    assert not mapgeo._inside(8, 8, L_SHAPE)       # in the bbox, outside the polygon


def test_contains_with_hole():
    sh = {"rings": [SQUARE, [(3, 3), (7, 3), (7, 7), (3, 7)]]}
    assert mapgeo._contains(sh, 1, 1)
    assert not mapgeo._contains(sh, 5, 5)


# ── outline (synthetic data) ─────────────────────────────────────────────
@pytest.fixture
def synthetic(monkeypatch):
    """Two shapes in a 360x180 world with an equirectangular-ish identity projection."""
    big = {"bbox": [100, 50, 140, 90], "rings": [[(100, 50), (140, 50), (140, 90), (100, 90)]]}
    ell = {"bbox": [200, 50, 240, 90],
           "rings": [[(200, 50), (240, 50), (240, 60), (210, 60), (210, 90), (200, 90)]]}
    island = {"bbox": [300, 100, 302, 102], "rings": [[(300, 100), (302, 100), (302, 102), (300, 102)]]}
    shapes = [big, ell, island]
    monkeypatch.setattr(mapgeo, "_data", lambda: (META, shapes))
    monkeypatch.setattr(mapgeo, "project", lambda lat, lon: (lon, lat))
    mapgeo.outline.cache_clear()
    yield {"big": big, "ell": ell, "island": island}
    mapgeo.outline.cache_clear()


def _path(sh):
    return "".join("M" + "L".join(f"{x:g},{y:g}" for x, y in r) + "Z" for r in sh["rings"])


def test_outline_null_island_is_empty(synthetic):
    assert mapgeo.outline(0, 0) == ""


def test_outline_point_inside_shape(synthetic):
    assert mapgeo.outline(70, 120) == _path(synthetic["big"]) == "M100,50L140,50L140,90L100,90Z"


def test_outline_inside_bbox_but_outside_concave_shape(synthetic):
    # (230, 80) lies in the L's bbox but outside it: nearest shape by bbox distance (0) is still the L
    assert mapgeo.outline(80, 230) == _path(synthetic["ell"])


def test_outline_offshore_island_within_tolerance(synthetic):
    assert mapgeo.outline(108, 306) == _path(synthetic["island"])     # ~7 px away


def test_outline_open_sea_is_empty(synthetic):
    assert mapgeo.outline(150, 30) == ""                               # > 12 px from everything


def test_outline_is_cached(synthetic, monkeypatch):
    first = mapgeo.outline(70, 120)
    monkeypatch.setattr(mapgeo, "_data", lambda: (META, []))
    assert mapgeo.outline(70, 120) == first


# ── outline (real map data) ──────────────────────────────────────────────
@pytest.fixture
def real():
    mapgeo.outline.cache_clear()
    yield
    mapgeo.outline.cache_clear()


def test_real_outlines_distinguish_countries(real):
    ch = mapgeo.outline(46.8, 8.2)        # Switzerland → Eurasia landmass
    au = mapgeo.outline(-25.0, 134.0)     # Australia
    br = mapgeo.outline(-10.0, -52.0)     # Brazil → South America
    for p in (ch, au, br):
        assert p.startswith("M") and p.endswith("Z") and "L" in p
    assert len({ch, au, br}) == 3


def test_real_outline_mid_ocean_is_empty(real):
    assert mapgeo.outline(-40.0, -130.0) == ""     # South Pacific


def test_shapes_have_bbox_and_rings():
    _, shapes = mapgeo._data()
    assert shapes
    for sh in shapes[:50]:
        x0, y0, x1, y1 = sh["bbox"]
        assert x0 <= x1 and y0 <= y1 and sh["rings"]


# ── MapTileProvider ──────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def provider():
    return mapgeo.MapTileProvider.create()


def _opaque_pixels(img: QImage, step=8):
    return sum(img.pixelColor(x, y).alpha() > 0
               for x in range(0, img.width(), step) for y in range(0, img.height(), step))


def test_tile_renders_requested_size(provider):
    size = QSize()
    img = provider.requestImage("dark/0/0/2000/1336", size, QSize(200, 134))
    assert not img.isNull()
    assert (img.width(), img.height()) == (200, 134)
    assert (size.width(), size.height()) == (200, 134)
    assert img.format() == QImage.Format.Format_ARGB32_Premultiplied
    assert _opaque_pixels(img) > 0


def test_tile_defaults_to_map_units(provider):
    img = provider.requestImage("light/900/300/120/60", None, QSize(0, 0))
    assert (img.width(), img.height()) == (120, 60)


def test_tile_minimum_one_pixel(provider):
    img = provider.requestImage("dark/0/0/0.2/0.4", QSize(), QSize(-1, -1))
    assert (img.width(), img.height()) == (1, 1)


def test_tile_unknown_theme_uses_dark(provider):
    a = provider.requestImage("sepia/0/0/2000/1336", None, QSize(100, 67))
    b = provider.requestImage("dark/0/0/2000/1336", None, QSize(100, 67))
    assert a == b


def test_tile_themes_differ(provider):
    a = provider.requestImage("light/0/0/2000/1336", None, QSize(100, 67))
    b = provider.requestImage("dark/0/0/2000/1336", None, QSize(100, 67))
    assert a != b


@pytest.mark.parametrize("bad", ["", "dark", "dark/1/2/3", "dark/a/b/c/d"])
def test_tile_bad_ids_give_null_image(provider, bad):
    assert provider.requestImage(bad, QSize(), QSize(10, 10)).isNull()


def test_tile_extra_segments_ignored(provider):
    img = provider.requestImage("dark/0/0/100/100/extra?v=2", None, QSize(16, 16))
    assert (img.width(), img.height()) == (16, 16)
