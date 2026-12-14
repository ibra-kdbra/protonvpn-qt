"""List models for the QML country/city lists, built from Proton's ServerList."""
from __future__ import annotations

import locale
from collections import Counter, defaultdict

from PySide6.QtCore import (QAbstractListModel, QByteArray, QModelIndex, QSortFilterProxyModel,
                            Qt, Property, Signal, Slot)

from proton.vpn.session.servers.country_codes import get_country_name_by_code
from proton.vpn.session.servers.types import ServerFeatureEnum as F, TierEnum

from .i18n import fold, localized_country, sort_key


def _english_name(cc: str) -> str:
    try:
        return get_country_name_by_code(cc.upper()) or cc.upper()
    except Exception:
        return cc.upper()


def _country_name(cc: str) -> str:
    return localized_country(cc, _english_name(cc))


def _avg_load(servers) -> int:
    live = [s.load for s in servers if s.enabled]
    return round(sum(live) / len(live)) if live else 0


def _coord(server, attr: str):
    """Server latitude/longitude.

    python-proton-vpn-api-core 5.8.x reads the old `Location.Lat/Long` fields, but the
    API now sends `ExitLocation.Latitude/Longitude`, so the library returns None. Read the
    new field from the raw data and fall back to the library's property.
    """
    raw = getattr(server, "_data", None)
    if isinstance(raw, dict):
        loc = raw.get("ExitLocation") or {}
        val = loc.get("Latitude" if attr == "latitude" else "Longitude")
        if val is not None:
            return val
    try:
        return getattr(server, attr, None)
    except Exception:
        return None


def _anchor(servers) -> tuple[float, float]:
    """Where a country's pin goes: the server location most of its servers share, a real city
    in that country (smart-routing servers carry the coordinates of the country they serve).
    An average of the cities can fall in another country: Canada's Vancouver..Montreal
    averaged to the US Midwest, so the map lit up the US."""
    points = Counter((_coord(s, "latitude"), _coord(s, "longitude")) for s in servers)
    points.pop((None, None), None)
    if not points:
        return 0.0, 0.0
    (lat, lon), _ = points.most_common(1)[0]
    return lat or 0.0, lon or 0.0


class _RoleModel(QAbstractListModel):
    ROLES: tuple[str, ...] = ()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {Qt.UserRole + i: QByteArray(r.encode()) for i, r in enumerate(self.ROLES)}

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        i = role - Qt.UserRole
        if 0 <= i < len(self.ROLES):
            return self._rows[index.row()].get(self.ROLES[i])
        return None

    def _reset(self, rows):
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()


class CountryModel(_RoleModel):
    """One row per exit country (Secure Core and Tor servers counted as features)."""

    ROLES = ("code", "name", "load", "free", "upgradeRequired", "underMaintenance",
             "cityCount", "serverCount", "p2p", "tor", "streaming", "secureCore", "smartRouting",
             "lat", "lon", "search")
    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._names: dict[str, str] = {}
        self.serverCount = 0

    def relabel(self):
        """Language changed: rebuild names and order from the last server list."""
        if getattr(self, "_last", None):
            self.load(*self._last)

    def load(self, server_list, user_tier: int):
        self._last = (server_list, user_tier) if server_list is not None else None
        if server_list is None:
            self._names = {}
            self.serverCount = 0
            self._reset([])
            self.countChanged.emit()
            return
        by_cc: dict[str, list] = defaultdict(list)
        for s in server_list.logicals:
            by_cc[s.exit_country.upper()].append(s)
        free_user = user_tier == TierEnum.FREE
        rows = []
        for cc, servers in by_cc.items():
            regular = [s for s in servers if F.SECURE_CORE not in s.features and F.TOR not in s.features]
            feats = {f for s in servers for f in s.features}
            free = any(s.tier == TierEnum.FREE for s in regular)
            avail = [s for s in regular if s.enabled and s.tier <= user_tier]
            anchor = _anchor(regular or servers)
            name = _country_name(cc)
            self._names[cc] = name
            rows.append({
                "code": cc, "name": name,
                "search": fold(name + " " + _english_name(cc)),   # either language finds it
                "load": _avg_load(avail or regular),
                "free": free,
                "upgradeRequired": free_user and not free,
                "underMaintenance": not any(s.enabled for s in regular) if regular else True,
                "cityCount": len({s.city for s in regular if s.city}),
                "serverCount": len(regular),
                "p2p": F.P2P in feats, "tor": F.TOR in feats, "streaming": F.STREAMING in feats,
                "secureCore": F.SECURE_CORE in feats,
                "smartRouting": any(s.host_country for s in regular),
                "lat": anchor[0], "lon": anchor[1],
            })
        rows.sort(key=lambda r: (0 if (free_user and r["free"]) else 1, sort_key(r["name"])))
        self.serverCount = len(server_list.logicals)
        self._reset(rows)
        self.countChanged.emit()

    def name_for(self, cc: str) -> str:
        return self._names.get(cc.upper()) or (_country_name(cc) if cc else "")

    count = Property(int, lambda s: len(s._rows), notify=countChanged)

    @Slot(result="QVariantList")
    def pins(self):
        """Map pins: one per country that has at least one server."""
        return [{"code": r["code"], "name": r["name"], "lat": r["lat"], "lon": r["lon"],
                 "upgradeRequired": r["upgradeRequired"]} for r in self._rows
                if r["lat"] or r["lon"]]


class CityModel(_RoleModel):
    """Cities of one country, plus its individual servers (for the expanded view)."""

    ROLES = ("kind", "city", "name", "load", "upgradeRequired", "underMaintenance",
             "p2p", "tor", "streaming", "secureCore", "entry")
    countryChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cc = ""

    def load(self, server_list, user_tier: int, cc: str):
        self._cc = cc.upper()
        servers = [s for s in server_list.logicals if s.exit_country.upper() == self._cc]
        regular = [s for s in servers if F.SECURE_CORE not in s.features]
        by_city: dict[str, list] = defaultdict(list)
        for s in regular:
            by_city[s.city or s.location or "—"].append(s)
        rows = []
        for city in sorted(by_city, key=locale.strxfrm):
            group = by_city[city]
            rows.append({"kind": "city", "city": city, "name": city,
                         "load": _avg_load(group),
                         "upgradeRequired": all(s.tier > user_tier for s in group),
                         "underMaintenance": not any(s.enabled for s in group),
                         "p2p": any(F.P2P in s.features for s in group),
                         "tor": any(F.TOR in s.features for s in group),
                         "streaming": any(F.STREAMING in s.features for s in group),
                         "secureCore": False, "entry": ""})
            for s in sorted(group, key=lambda s: (not s.enabled, s.load)):
                rows.append({"kind": "server", "city": city, "name": s.name, "load": s.load,
                             "upgradeRequired": s.tier > user_tier,
                             "underMaintenance": not s.enabled,
                             "p2p": F.P2P in s.features, "tor": F.TOR in s.features,
                             "streaming": F.STREAMING in s.features, "secureCore": False,
                             "entry": ""})
        sc = [s for s in servers if F.SECURE_CORE in s.features]
        for s in sorted(sc, key=lambda s: (not s.enabled, s.load)):
            rows.append({"kind": "securecore", "city": "Secure Core", "name": s.name,
                         "load": s.load, "upgradeRequired": s.tier > user_tier,
                         "underMaintenance": not s.enabled, "p2p": False, "tor": False,
                         "streaming": False, "secureCore": True, "entry": s.entry_country.upper()})
        self._reset(rows)
        self.countryChanged.emit()

    country = Property(str, lambda s: s._cc, notify=countryChanged)


class CountryFilter(QSortFilterProxyModel):
    """Search text + feature tab ("all", "securecore", "p2p", "tor") over CountryModel."""

    changed = Signal()

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setSourceModel(source)
        self._text = ""
        self._tab = "all"
        # keep visibleCount live when the server list (re)loads, not only on filter edits
        for sig in (self.modelReset, self.rowsInserted, self.rowsRemoved, self.layoutChanged):
            sig.connect(self.changed)

    def _refilter(self, change):
        """Qt >= 6.10: beginFilterChange/endFilterChange; older: invalidateRowsFilter."""
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            change()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            change()
            self.invalidateRowsFilter()

    def _get_text(self):
        return self._text

    def _set_text(self, v):
        if v != self._text:
            self._refilter(lambda: setattr(self, "_text", fold(v.strip())))
            self.changed.emit()

    def _get_tab(self):
        return self._tab

    def _set_tab(self, v):
        if v != self._tab:
            self._refilter(lambda: setattr(self, "_tab", v))
            self.changed.emit()

    text = Property(str, _get_text, _set_text, notify=changed)
    tab = Property(str, _get_tab, _set_tab, notify=changed)

    def filterAcceptsRow(self, row, parent):
        m = self.sourceModel()
        idx = m.index(row, 0, parent)
        role = lambda name: m.data(idx, Qt.UserRole + CountryModel.ROLES.index(name))
        if self._tab == "securecore" and not role("secureCore"):
            return False
        if self._tab == "p2p" and not role("p2p"):
            return False
        if self._tab == "tor" and not role("tor"):
            return False
        if self._text:
            return self._text in role("search") or self._text == role("code").lower()
        return True

    @Property(int, notify=changed)
    def visibleCount(self):
        return self.rowCount()
