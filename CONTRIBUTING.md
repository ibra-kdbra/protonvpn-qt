# Contributing

Issues and pull requests are welcome. Security problems go through [SECURITY.md](SECURITY.md),
not public issues.

## Setting up

The app runs from a checkout once Proton's libraries and PySide6 are installed (see the
README's *Installation*, or run `install.sh` once):

```shell
cd src && python3 -m proton_vpn_qt                       # through the crash guard
PROTON_VPN_QT_NO_GUARD=1 python3 -m proton_vpn_qt        # without it, for a debugger
```

## Before a pull request

```shell
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/
python3 tools/check_translations.py
```

Both must pass; CI repeats them on Arch, Debian, Ubuntu and Fedora, builds the packages and
installs them from scratch. A change in behaviour comes with a test that fails without it.
Commits are small and say why; the history is kept linear.

## Translations

After changing any user-visible string:

1. `python3 tools/i18n.py update` collects strings into `src/proton_vpn_qt/i18n/*.ts`.
2. `python3 tools/import_proton_translations.py <win-app>/src/Client/Localization/ProtonVPN.Client.Localization/Strings`
   fills every string Proton's Windows client also has with Proton's own translation.
3. Translate the rest (Qt Linguist or any editor), then `python3 tools/check_translations.py`
   and `python3 tools/i18n.py release`.

## Assets and screenshots

- `tools/build_assets.py <win-app>/src/Client/Common/ProtonVPN.Client.Common.UI/Assets`
  regenerates the icon paths and map outlines from
  [ProtonVPN/win-app](https://github.com/ProtonVPN/win-app).
- `QT_QPA_PLATFORM=offscreen python3 tools/build_tiles.py` renders the map tile pyramid.
- `QT_QPA_PLATFORM=offscreen python3 tools/preview.py OUT STATE...` renders screenshots with
  sample data (`connected`, `securecore`, `light`, `arabic`, `settings`, ...).

## Releasing

Bump the version in `src/proton_vpn_qt/__init__.py`, `packaging/PKGBUILD*`,
`packaging/proton-vpn-qt.spec` and `debian/changelog` (`tests/test_release.py` checks that they
agree), then push a tag `vX.Y.Z`. The release workflow builds, tests and installs every package
and opens a draft release with `SHA256SUMS`; publish it, then update the AUR package's checksum.
