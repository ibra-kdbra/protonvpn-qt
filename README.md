# ProtonVPN Qt

Copyright (c) 2026 ibra-kdbra and contributors

An unofficial, open-source Qt client for [Proton VPN](https://protonvpn.com) on Linux.
For licensing see [LICENSE](LICENSE); for contributions, [CONTRIBUTING](CONTRIBUTING.md); for
security reports, [SECURITY](SECURITY.md).

> This project is not affiliated with or endorsed by Proton AG. "Proton" and "Proton VPN" are
> trademarks of Proton AG. A Proton VPN account is required.

![ProtonVPN Qt, connected](docs/connected.png)

## Description

ProtonVPN Qt is a desktop front end written in Qt Quick (PySide6). Every VPN operation (sign-in,
server selection, connection, kill switch, port forwarding, split tunnelling) is delegated to
Proton's own Linux libraries, `python3-proton-vpn-api-core`, the same libraries that drive the
official GTK application. No VPN logic is reimplemented, and the tunnel itself is owned by
NetworkManager.

Beyond the official client, it adds:

| Capability | Behaviour |
|---|---|
| Route map | The path of the traffic (home, Secure Core entry, exit server) drawn on the map and tinted by link health |
| Connection activity | A timeline of the last twelve events: connected, stalled, reconnected, server skipped, protocol changed |
| Automatic failover | Detects tunnels that stop passing traffic, reconnects or moves to another server, and learns per network which protocol holds |
| Crash guard | A supervisor restarts the interface after a crash; the VPN, owned by NetworkManager, is not interrupted |
| Accessibility and languages | Keyboard navigation, screen-reader labels, WCAG AA contrast in both themes, 36 languages |

| Secure Core route | Light theme |
|---|---|
| ![Secure Core](docs/securecore.png) | ![Light](docs/light.png) |

## Installation

```shell
curl -fsSL https://raw.githubusercontent.com/ibra-kdbra/protonvpn-qt/main/install.sh | sh
# or
wget -qO- https://raw.githubusercontent.com/ibra-kdbra/protonvpn-qt/main/install.sh | sh
```

The installer identifies the distribution family, adds Proton's package repository where one is
needed, verifies the release package against its `SHA256SUMS`, and installs it with the system
package manager. `sh install.sh --uninstall` removes it. Every
[release](https://github.com/ibra-kdbra/protonvpn-qt/releases) also carries the packages for
manual installation.

On Arch Linux and its derivatives the package is also in the AUR as
[`proton-vpn-qt`](https://aur.archlinux.org/packages/proton-vpn-qt):

```shell
yay -S proton-vpn-qt
```

| Distribution | Package | Proton's libraries from | Installation tested in CI |
|---|---|---|---|
| Arch Linux and derivatives | AUR `proton-vpn-qt`, `.pkg.tar.zst` | Arch `extra` repository | Arch, Manjaro |
| Debian 13 | `.deb` | Proton's apt repository | Debian 13 |
| Ubuntu 24.04 and later | `.deb`; PySide6 in `/opt/proton-vpn-qt/venv` where Ubuntu does not package it | Proton's apt repository | Ubuntu 24.04, 26.04 |
| Fedora 44 and later | `.rpm` | Proton's rpm repository | Fedora 44, latest |

Fedora 43 and earlier are not supported: Proton's repositories there provide an older,
incompatible library.

### Dependencies

Python 3.12 or later; PySide6 6.8 or later with the Qt Quick, Shapes and SVG modules;
`python3-proton-vpn-api-core` 6.x (6.1 or later); `python3-proton-keyring-linux`; a Secret
Service keyring (GNOME Keyring or KWallet); NetworkManager. Proton's GTK application is not
required.

### Files

| Path | Content |
|---|---|
| `~/.config/proton-vpn-qt/app.json` | Preferences, recent connections, profiles, failover memory (mode 0600) |
| `~/.cache/Proton/VPN/logs/proton-vpn-qt.log` | Application log; network names appear only as short hashes |
| System keyring | Proton session, managed by Proton's libraries; the password is never stored |

Anonymised crash reporting to Proton is Proton's own setting and, as in the official
application, enabled by default; it can be disabled under Settings.

### Desktop environments

The application runs on any Linux desktop, under Wayland or X11.

| | KDE Plasma | GNOME | Xfce | Cinnamon, MATE, LXQt, Budgie | Tiling (Hyprland, Sway, i3) |
|---|---|---|---|---|---|
| Tested | daily use | Ubuntu 24.04, Wayland (CI) | Debian 13, X11 (CI) | not yet | not yet |
| Tray icon | built in | with the AppIndicator extension, on by default in Ubuntu | built in | expected built in | needs a bar with a tray |
| Title bar | in the application's colours | Qt's own (GNOME draws none for Wayland applications) | Xfce's | the desktop's | the compositor's |
| Keyring | KWallet | GNOME Keyring | GNOME Keyring | GNOME Keyring | install and start `gnome-keyring` |

Without a tray the application still works: closing its window quits it, and the VPN stays
connected. On Arch, native Wayland needs `qt6-wayland`; without it the application runs through
XWayland. The Desktops workflow repeats the GNOME and Xfce sessions after every release.

## Known issues

Some GLib and libnm releases (GLib 2.90, libnm 1.58) abort inside libnm while it reads
NetworkManager signals, typically after a Wi-Fi scan. The fault lies upstream and affects
Proton's GTK application as well
([ProtonVPN/proton-vpn-gtk-app#218](https://github.com/ProtonVPN/proton-vpn-gtk-app/issues/218));
here the crash guard restarts the interface within a second and the VPN remains connected.

## Folder structure

| Path | Content |
|---|---|
| `src/proton_vpn_qt/` | Application: `backend.py` (Proton integration), `failover.py`, `guard.py` (crash supervisor), `app.py` (window and tray) |
| `src/proton_vpn_qt/qml/` | Interface: pages, components, theme |
| `src/proton_vpn_qt/i18n/` | Translation catalogues |
| `packaging/`, `debian/` | Arch (`PKGBUILD`), Fedora (`.spec`) and Debian packaging; the shared launcher |
| `install.sh` | The installer |
| `tests/` | Test suite |
| `tools/` | Asset, translation and preview tools; `tools/ci/` holds the distribution builds and installation tests |

## Tests

About 760 tests run offline, with Proton's API, NetworkManager and D-Bus replaced by fakes:

```shell
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/
```

They cover the contract with Proton's libraries (every function, field and state the
application uses), the complete backend including failover and its race conditions, the crash
guard, the QML interface driven by simulated input, translations and colour contrast.
Continuous integration runs the suite on Arch, Debian, Ubuntu and Fedora, builds each package,
then installs it with `install.sh` on clean images, starts it and uninstalls it.

## Versioning

Releases follow [Semantic Versioning](https://semver.org) and are published from tags `vX.Y.Z`.
The release workflow builds, tests and installs every package before drafting the release; see
[CONTRIBUTING](CONTRIBUTING.md#releasing).

## License

GPL-3.0-or-later. Flags, icons, map data and the translations shared with Proton's Windows
client come from [ProtonVPN/win-app](https://github.com/ProtonVPN/win-app) (GPL-3.0, © Proton AG).
