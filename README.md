# ProtonVPN Qt (unofficial)

An open-source Linux client for [Proton VPN](https://protonvpn.com), written in Qt Quick.

> **Unofficial.** This project is not made, endorsed or supported by Proton AG. It drives Proton's
> own Linux libraries, so you need a Proton VPN account, and connections behave exactly like
> the official app's. Report problems here, not to Proton support.

![Connected, with the route on the map](docs/connected.png)

| Secure Core: entry and exit server on the route | Light theme | Arabic, right to left |
|---|---|---|
| ![Secure Core](docs/securecore.png) | ![Light](docs/light.png) | ![Arabic](docs/arabic.png) |

Proton's official Linux app is GTK. This one follows the layout of Proton's Windows client
(map, sidebar, connection card) and adds things that matter on unreliable networks: it shows the
route your traffic takes, keeps a log of what the connection did, and fails over by itself when
a network quietly kills a tunnel. All VPN work (sign-in, servers, connections, kill switch, port
forwarding) goes through **Proton's own Linux libraries** (`python-proton-vpn-api-core`, the same
ones the GTK app uses); no VPN logic is reimplemented.

## Features

- Sign-in with two-factor codes, in the Windows login window layout
- Home: the protection state leads the screen (Protected / Unprotected / Connecting, with the
  session time), then the connection card (fastest country / current server, connect, cancel,
  disconnect), the details panel (IP, country, server load, protocol, forwarded port) and the
  state-coloured glow (red unprotected, green protected)
- After a failed connection the main button connects to **another** server (the failed one is
  skipped); "Retry <server>" stays available as a link. If Proton can't be reached at start-up,
  the app says why in plain words, counts down to the next automatic retry, and offers copy
  details / open logs / sign out
- Sidebar: country search (Ctrl+F), All / Secure Core / P2P / Tor tabs, expandable cities
  and servers, load bars, Plus badges, maintenance markers
- World map: country pins with hover callouts, click to connect, drag to pan, wheel / pinch /
  + − buttons to zoom, a fit button. While connected it draws the **route**: your country, the
  Secure Core entry server when there is one, and the exit server, with traffic flowing along it.
  The line turns amber when traffic stalls
- **Activity**: the last 12 things the connection did (connected, stalled, reconnected on a fresh
  route, skipped a server, switched protocol, back online after N s), one click from the home screen
- **Crash guard**: the app runs under a small supervisor that restarts it if it crashes, with the
  window shown or hidden as it was, also after the kernel's out-of-memory killer. It never
  restarts after you choose Quit, and after 5 crashes in 10 minutes it stops and tells you with a
  desktop notification. The tunnel belongs to NetworkManager, so a restart never drops the VPN.
  Set `PROTON_VPN_QT_NO_GUARD=1` to run without it
- One copy per user: launching it again (menu, autostart) shows the running window
- Title bar takes the app's own colours through KDE (seamless, keeps native shadows/snapping)
- Settings: protocol (Smart, WireGuard, Stealth, OpenVPN...), NetShield, kill switch,
  port forwarding, VPN Accelerator, moderate NAT, IPv6, crash reports; sign out
- Recents (last 8 connections, one click to reconnect), connect on app start
  (off / fastest / last), launch at login, start minimized
- Automatic failover (Windscribe-style), for censored / mobile networks where a server works
  for a while and then stops passing traffic: connections target a country/city/profile rather
  than one server; candidates (one per entry IP, best score first) are probed in parallel and
  silent ones skipped. A stall watchdog (every protocol: nothing received for 12 s, or once a
  minute, and the tunnel gateway does not answer twice) treats a dead tunnel as a cut-off: that
  server is skipped for 6 h and the next one used, also when Proton's library reconnects by
  itself. Per network (Wi-Fi name), a protocol cut off twice within 3 h steps down the ladder
  WireGuard → Stealth → OpenVPN UDP → OpenVPN TCP, and the protocol that holds for 2 h becomes
  that network's preferred one (dropped again if it is cut off twice). Toggle and reset in
  Settings; every failover decision is logged (`failover:` lines in the app log).
- Automatic reconnect for local network drops: exponential backoff (2–32 s, 5 tries),
  certificate refresh on expiry, no retry for session-limit or auth errors; an expired
  Proton session returns to sign-in
- Live speed chart and total traffic (WireGuard / Stealth, read from `proton0`)
- Feature widgets (NetShield, kill switch, split tunneling, port forwarding) show their current
  state; a narrow window collapses them to icons with an on/off dot, and the sidebar to a rail with
  search, profiles and one-click recent connections. Tray icon with state badge, close-to-tray,
  `--start-minimized`
- Settings grouped into Account, Connection, Advanced, General and Support, with a section bar
- Keyboard: Ctrl+F search, Down into the list, Up/Down through countries and cities, Enter to
  connect, Right to open cities, Ctrl+1/Ctrl+2 countries/profiles, Ctrl+, settings, Esc to close;
  visible focus rings everywhere and names for screen readers
- Languages: the same 37 as the official Proton VPN app (Arabic, Belarusian, Catalan, Chinese
  Simplified/Traditional, Czech, Danish, Dutch, English, Filipino in Latin and Baybayin script,
  Finnish, French, Georgian, German, Greek, Hungarian, Indonesian, Italian, Japanese, Korean,
  Norwegian Bokmål, Persian, Polish, Portuguese Brazil/Portugal, Romanian, Russian, Slovak,
  Slovenian, Spanish Spain/Latin America, Swedish, Thai, Turkish, Ukrainian, Vietnamese).
  Wording shared with the official app uses Proton's own translations, and so do country names.
  Arabic and Persian get a full right-to-left layout; each script gets a matching Noto font.
  Search finds a country by its local or English name. Chosen in Settings > General, or taken
  from the system
- Light and dark themes that meet WCAG AA contrast (checked by the test suite); animation speed
  follows KDE's setting, and looping animations stop when animations are turned off

## Install

The app needs Python 3.12 or newer, Qt 6 with PySide6 (6.8 or newer is what CI covers), Proton's
Python libraries (`python3-proton-vpn-api-core` 6.x from 6.1, `python3-proton-keyring-linux`) and a Secret Service
keyring (KWallet or gnome-keyring). It does **not** need Proton's GTK app. CI builds and installs the
package on every family below (`.github/workflows/ci.yml`, scripts in `tools/ci/`).

| Distro | Proton libraries from | PySide6 from | Status |
|---|---|---|---|
| Arch, EndeavourOS, Manjaro | official repos (`extra`) | `pyside6` | supported |
| Debian 13 | [Proton's apt repo](https://protonvpn.com/support/official-linux-vpn-debian/) | `python3-pyside6.*` (6.8) | supported |
| Ubuntu 24.04 and newer | Proton's apt repo | no package: PyPI venv, below | supported with the venv |
| Fedora 44, 45 | [Proton's rpm repo](https://protonvpn.com/support/official-linux-vpn-fedora/) | `python3-pyside6` | supported |
| Fedora 41 to 43 | Proton's repo stops at api-core 0.46 / 4.18 / 5.8, too old | `python3-pyside6` | not possible until Proton updates it |

**Arch**: `cd packaging && makepkg -si -p PKGBUILD.local` (from a checkout; `PKGBUILD` is the AUR recipe).

**Debian / Ubuntu**: add Proton's repo (`protonvpn-stable-release` from the page above), then
`sudo apt install python3-proton-vpn-api-core python3-proton-keyring-linux`, build with
`dpkg-buildpackage -us -uc -b` and install `../proton-vpn-qt_*_all.deb`. On Debian apt also pulls
PySide6 and the QML modules (they are Recommends). On Ubuntu 24.04, which has no PySide6 package:

```bash
python3 -m venv --system-site-packages ~/.local/share/proton-vpn-qt/venv
~/.local/share/proton-vpn-qt/venv/bin/pip install PySide6-Essentials
```

The launcher uses that venv when it exists.

**Fedora**: add Proton's repo (`protonvpn-stable-release` rpm from the page above), then
`rpmbuild -bb --build-in-place packaging/proton-vpn-qt.spec` and `sudo dnf install` the noarch rpm.

Run without installing: `cd src && python3 -m proton_vpn_qt`. The Inter font is optional (Noto Sans
is the fallback).

## What the app stores and logs

- `~/.config/proton-vpn-qt/app.json` (readable only by you): app preferences, the last 8
  connections, your profiles, your home country, servers skipped for a few hours after failing,
  and per network (by Wi-Fi or wired connection name) which protocol held. Delete the file to
  forget all of it; Settings also resets the failover memory.
- `~/.cache/Proton/VPN/logs/proton-vpn-qt.log`: what the app and Proton's libraries did. Wi-Fi
  names appear there only as a short hash (`net-3fa9c1`); server names and server IPs do appear.
  Look through it before attaching it to a public bug report.
- Your password and session are handled by Proton's libraries and kept in the system keyring.
  "Share crash reports" in Settings is Proton's own anonymised crash reporting (Sentry, sent to
  Proton). Like in Proton's official app it is **on by default**; turn it off there if you prefer.

## Known issue: crashes inside libnm

Some recent GLib / libnm combinations (seen with GLib 2.90 and libnm 1.58) abort inside libnm
while it reads a NetworkManager D-Bus signal, often after a Wi-Fi scan. It happens in the
thread Proton's library runs NetworkManager on, so it affects Proton's GTK app as well:
[ProtonVPN/proton-vpn-gtk-app#218](https://github.com/ProtonVPN/proton-vpn-gtk-app/issues/218).
The crash guard restarts this app within a second, and the VPN stays connected. The crash is
still recorded in the journal (`coredumpctl list python3`).

## Releases

Releases are tags `vX.Y.Z` equal to `__version__` in `src/proton_vpn_qt/__init__.py` (bump it with
`packaging/PKGBUILD*`, the `.spec` and `debian/changelog`; `tests/test_release.py` checks they
agree). Pushing the tag runs `.github/workflows/release.yml`: each package is built, tested,
installed and started in its distro's container, then a **draft** release appears with the
`.pkg.tar.zst`, `.deb`, `.rpm` and `SHA256SUMS`. After publishing it, put the tarball's sum in
`packaging/PKGBUILD` (`updpkgsums`) for the AUR.

## Staying up to date

| What changes | How it is handled |
|---|---|
| **Proton's Linux libraries** (pacman updates `python-proton-vpn-api-core`) | `tests/test_contract.py` checks every Proton function, field, state, event and protocol name the app uses — in under a second, no account needed. Run `python3 -m pytest -q tests/` after a Proton update; a failure names exactly what moved. |
| **This app** | `git pull`, then build and install the package again as in *Install*; nothing updates in the background. |
| **Flags, icons, map** (Proton updates the Windows app) | Pull ProtonVPN/win-app and re-run `tools/build_assets.py`; check with `tools/preview.py`. |
| **Qt / PySide6** | Uses only stable Qt Quick APIs; deprecated calls get a fallback (e.g. the filter-change API). |

Tested with: python-proton-vpn-api-core 6.1.1, proton-vpn-gtk-app 4.19.0, PySide6 6.12.

## Development

- `src/proton_vpn_qt/backend.py` — one asyncio loop on a background thread (the Proton
  connector and NetworkManager backend are bound to it), results marshalled to the GUI
  thread as queued Qt signals; same model as the official GTK app.
- `src/proton_vpn_qt/models.py` — country / city list models and the search filter.
- `src/proton_vpn_qt/failover.py` — candidates, block list, parallel probe, explicit
  physical-server choice (Proton's library picks a random physical server).
- `src/proton_vpn_qt/extras.py` — app preferences and recents (`~/.config/proton-vpn-qt/app.json`),
  launch-at-login entry, traffic monitor.
- `tests/` — about 760 tests, all offline (no account, network, VPN or system changes; Proton's
  API, NetworkManager, D-Bus and subprocesses are faked), ~3 minutes:
  `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/`
  - `test_contract.py` — every Proton library function, field, state and protocol the app uses
  - `test_backend.py` (+ `fakes.py`) — the whole backend: sign-in/2FA/sign-out, start-up problems,
    every setting and its conflict rules, recents, profiles, every connect path, reconnect and
    failover, the stall watchdog, protocol health, other-VPN detection
  - `test_failover.py`, `test_failover_flow.py` — failover logic and the full flow end to end
  - `test_guard.py` — the crash guard: which exits restart (OOM kill yes, Quit no), the crash
    budget, the give-up notification, signals, window state, never importing from the current folder
  - `test_release.py` — every packaging file states the app's version
  - `test_app.py`, `test_extras.py`, `test_splittunnel.py`, `test_mapgeo.py`, `test_logic.py`,
    `test_i18n_unit.py` — tray and start-up, config and traffic, split tunneling, map, models,
    language selection
  - `test_theme.py` — WCAG contrast of every key colour pair in both themes, no stray colours
  - `test_i18n.py` — all 36 catalogues complete with placeholders and plural forms intact,
    country names for every language, the Proton importer
  - `test_ui.py` — real clicks, typing and key presses on the real QML against a recording
    backend; every language loads cleanly, right-to-left only for Arabic and Persian
  Coverage of the Python code is ~99% (`pytest --cov=proton_vpn_qt` with pytest-cov installed).
- `src/proton_vpn_qt/i18n.py` and `src/proton_vpn_qt/i18n/` — translation catalogues (`.ts`
  sources, `.qm` compiled, one per language) and per-language country names. After changing any
  user-visible string:
  1. `python3 tools/i18n.py update` (collects strings; each language gets its plural rules)
  2. `python3 tools/import_proton_translations.py <win-app>/src/Client/Localization/ProtonVPN.Client.Localization/Strings`
     fills every string the official app also has with Proton's translation, and refreshes the
     country names
  3. translate what is left (Qt Linguist or any editor), then `python3 tools/check_translations.py`
     (complete, placeholders intact, compiles) and `python3 tools/i18n.py release`
- `src/proton_vpn_qt/qml/` — `Main.qml`, `pages/` (login, home, settings), `components/`
  (map, rows, buttons, icons), `theme/Theme.qml` (Windows colour, type and motion tokens).
- `tools/build_assets.py <win-app>/src/Client/Common/ProtonVPN.Client.Common.UI/Assets`
  regenerates `assets/icons/paths.json` (Proton icon set as SVG paths), `assets/map/world*.svg`
  and `assets/map/shapes.json` (per-country outlines for the highlight).
- `QT_QPA_PLATFORM=offscreen python3 tools/build_tiles.py` pre-renders the map into a tile
  pyramid (4 levels, 512 px tiles, both themes, ocean-only tiles skipped). The app shows the
  level matching zoom x screen density, so the map stays sharp on HiDPI screens and panning /
  zooming never re-rasterises anything.
- `QT_QPA_PLATFORM=offscreen python3 tools/preview.py OUT state` renders screenshots with
  sample data (states: login, twofa, disconnected, connecting, connected, error, problem,
  othervpn, settings, settings2, split, profiles, narrow, light, securecore, degraded, arabic,
  arabic-settings, arabic-login, arabic-error).

## License

GPL-3.0-or-later. Flags, icons, illustrations, map data, country names and the translations of
strings shared with the official app come from
[ProtonVPN/win-app](https://github.com/ProtonVPN/win-app) (GPL-3.0, © Proton AG). "Proton"
and "Proton VPN" are trademarks of Proton AG; this is an unofficial client and uses its own icon.
