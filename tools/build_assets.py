#!/usr/bin/env python3
"""Build UI assets from a checkout of ProtonVPN/win-app (GPL-3.0).

  tools/build_assets.py <win-app>/src/Client/Common/ProtonVPN.Client.Common.UI/Assets

Writes into src/proton_vpn_qt/assets/:
  icons/paths.json   Proton icon-set glyphs (16 and 20 px SVG path data) for QML Shapes
  map/world.svg      World land outline in Web Mercator, from Map.geojson
  map/meta.json      Projection bounds, so pins can be placed by latitude/longitude
"""
import json
import math
import re
import sys
from pathlib import Path

ICONS = [
    "LockFilled", "LockOpenFilled", "Earth", "BrandTor", "ArrowRightArrowLeft", "Globe",
    "ChevronRight", "ChevronDown", "ChevronLeft", "Magnifier", "ClockRotateLeft",
    "ThreeDotsVertical", "Wrench", "CrossCircleFilled", "Cross", "ArrowLeft", "Sliders",
    "Bookmark", "CogWheel", "Shield", "ShieldFilled", "Bolt", "PowerOff", "SignOut",
    "InfoCircle", "Checkmark", "Play", "WindowTerminal", "Servers",
    "SwitchOn", "Eye", "EyeSlash", "User", "UserCircle", "Shield2Bolt", "Shield2",
    "ShieldHalfFilled", "BoltFilled", "ArrowInToRectangle", "ArrowsSwitch", "Lightbulb", "Filter",
    "Plus", "Minus", "ArrowsToCenter", "MapPin", "Squares", "SquaresInSquare",
]

ROOT = Path(__file__).resolve().parents[1] / "src" / "proton_vpn_qt" / "assets"

W = 2000.0                      # SVG width in px
LAT_MAX, LAT_MIN = 84.0, -58.0  # crop polar regions (Antarctica) like the Windows map


def merc_y(lat):
    lat = max(min(lat, 89.5), -89.5)
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


Y_TOP, Y_BOT = merc_y(LAT_MAX), merc_y(LAT_MIN)
H = W * (Y_TOP - Y_BOT) / (2 * math.pi)


def project(lon, lat):
    x = (lon + 180.0) / 360.0 * W
    y = (Y_TOP - merc_y(lat)) / (Y_TOP - Y_BOT) * H
    return x, y


def build_icons(assets: Path):
    out = {}
    for name in dict.fromkeys(ICONS):
        f = assets / "Icons" / "PathIcons" / f"{name}.cs"
        if not f.exists():
            continue
        src = f.read_text()
        entry = {}
        for size in (16, 20, 24):
            m = re.search(rf'IconGeometry{size}\s*\{{\s*get;\s*\}}\s*=\s*"([^"]+)"', src)
            if m:
                entry[str(size)] = m.group(1)
        if entry:
            out[name] = entry
    (ROOT / "icons").mkdir(parents=True, exist_ok=True)
    (ROOT / "icons" / "paths.json").write_text(json.dumps(out, separators=(",", ":")))
    missing = sorted(set(ICONS) - set(out))
    print(f"icons: {len(out)} written" + (f", missing: {', '.join(missing)}" if missing else ""))


def ring_points(ring, tol):
    pts, last = [], None
    for lon, lat, *_ in ring:
        x, y = project(lon, lat)
        p = (round(x, 2), round(y, 2))
        if last is None or abs(p[0] - last[0]) + abs(p[1] - last[1]) >= tol:
            pts.append(p)
            last = p
    return pts


def ring_path(ring, tol=0.2):
    pts, last = [], None
    for lon, lat, *_ in ring:
        x, y = project(lon, lat)
        p = (round(x, 2), round(y, 2))
        if last is None or abs(p[0] - last[0]) + abs(p[1] - last[1]) >= tol:
            pts.append(p)
            last = p
    if len(pts) < 3:
        return ""
    return "M" + "L".join(f"{x:g},{y:g}" for x, y in pts) + "Z"


def build_map(assets: Path):
    geo = json.loads((assets / "Map" / "Data" / "Map.geojson").read_text())
    parts = []
    for feat in geo["features"]:
        g = feat.get("geometry") or {}
        polys = g["coordinates"] if g.get("type") == "MultiPolygon" else \
            [g["coordinates"]] if g.get("type") == "Polygon" else []
        for poly in polys:
            for ring in poly:
                d = ring_path(ring)
                if d:
                    parts.append(d)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:.1f}" '
           f'width="{W:g}" height="{H:.1f}"><path fill="#3E3A4A" stroke="#676278" '
           f'stroke-width="0.6" stroke-linejoin="round" fill-rule="evenodd" d="'
           + "".join(parts) + '"/></svg>')
    (ROOT / "map").mkdir(parents=True, exist_ok=True)
    (ROOT / "map" / "world.svg").write_text(svg)
    # light theme variant (Windows light map colours)
    (ROOT / "map" / "world-light.svg").write_text(
        svg.replace('fill="#3E3A4A"', 'fill="#FFFFFF"').replace('stroke="#676278"', 'stroke="#C9C7C3"'))
    meta = {"width": W, "height": round(H, 1), "latMax": LAT_MAX, "latMin": LAT_MIN}
    (ROOT / "map" / "meta.json").write_text(json.dumps(meta))
    # per-country shapes (the GeoJSON has no names; the app matches them to countries by
    # testing which shape contains a country's server coordinates)
    shapes = []
    for feat in geo["features"]:
        g = feat.get("geometry") or {}
        polys = g["coordinates"] if g.get("type") == "MultiPolygon" else \
            [g["coordinates"]] if g.get("type") == "Polygon" else []
        rings = [ring_points(r, 0.35) for poly in polys for r in poly]
        rings = [r for r in rings if len(r) >= 3]
        if not rings:
            continue
        xs = [x for r in rings for x, _ in r]
        ys = [y for r in rings for _, y in r]
        shapes.append({"bbox": [min(xs), min(ys), max(xs), max(ys)],
                       "rings": [[[round(x, 1), round(y, 1)] for x, y in r] for r in rings]})
    (ROOT / "map" / "shapes.json").write_text(json.dumps(shapes, separators=(",", ":")))
    print(f"shapes: {len(shapes)} countries, {(ROOT / 'map' / 'shapes.json').stat().st_size // 1024} KB")
    print(f"map: {len(parts)} rings, {len(svg) // 1024} KB, {W:g}x{H:.0f}")


if __name__ == "__main__":
    assets = Path(sys.argv[1])
    build_icons(assets)
    build_map(assets)
