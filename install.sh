#!/bin/sh
# ProtonVPN Qt installer for Arch, Debian/Ubuntu and Fedora (and their derivatives).
#
#   curl -fsSL https://raw.githubusercontent.com/ibra-kdbra/protonvpn-qt/main/install.sh | sh
#   wget -qO-  https://raw.githubusercontent.com/ibra-kdbra/protonvpn-qt/main/install.sh | sh
#
# Options (after `sh -s --` when piped):  --uninstall   remove the app (Proton's libraries stay)
#                                         --version X   install release X instead of the latest
#                                         --from DIR    use packages from DIR (offline, testing)
# It adds Proton's package repository where the distro needs it, installs the release package
# with the system package manager after checking it against the release's SHA256SUMS, and on
# Ubuntu 24.04 (no PySide6 package) puts PySide6 in /opt/proton-vpn-qt/venv.
set -eu

REPO=ibra-kdbra/protonvpn-qt
PROTON_DEB=protonvpn-stable-release_1.0.10_all.deb
PROTON_DEB_SHA256=c8a9fffb4ebdd63db08ce7f11c9b0ac394064ae6a210feb9ab63a0f7d8d060a7
VENV=/opt/proton-vpn-qt/venv

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

ACTION=install WANT="" FROM=""
while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) ACTION=uninstall ;;
    --version) WANT=${2:?--version needs a value}; shift ;;
    --from) FROM=${2:?--from needs a directory}; shift ;;
    -h|--help) sed -n '2,13p' "$0" 2>/dev/null || true; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
  shift
done

if [ "$(id -u)" = 0 ]; then SUDO=""
elif command -v sudo >/dev/null; then SUDO=sudo
else die "run as root or install sudo"; fi

fetch() {  # fetch URL FILE
  if command -v curl >/dev/null; then curl -fsSL --retry 3 -o "$2" "$1"
  elif command -v wget >/dev/null; then wget -q -O "$2" "$1"
  else die "needs curl or wget"; fi
}

[ -r /etc/os-release ] || die "cannot tell the distribution (/etc/os-release missing)"
# Read only what is needed, in a subshell: os-release also sets VERSION, NAME, ... which must
# not overwrite this script's own variables (it did: --version took Ubuntu's "24.04.5 LTS").
# shellcheck source=/dev/null
osr() { (. /etc/os-release && eval "printf '%s' \"\${$1:-}\""); }
ID=$(osr ID) ID_LIKE=$(osr ID_LIKE) VERSION_ID=$(osr VERSION_ID)
case " ${ID} ${ID_LIKE} " in
  *" arch "*) FAMILY=arch ;;
  *" fedora "*) FAMILY=fedora ;;
  *" debian "*|*" ubuntu "*) FAMILY=debian ;;
  *) die "unsupported distribution '${ID:-?}': Arch, Debian/Ubuntu or Fedora families only" ;;
esac

if [ "$ACTION" = uninstall ]; then
  say "Removing ProtonVPN Qt"
  case $FAMILY in
    arch) $SUDO pacman -Rns --noconfirm proton-vpn-qt ;;
    debian) $SUDO apt-get remove -y proton-vpn-qt ;;
    fedora) $SUDO dnf remove -y proton-vpn-qt ;;
  esac
  $SUDO rm -rf "$(dirname "$VENV")"
  say "Done. Your settings stay in ~/.config/proton-vpn-qt; Proton's libraries stay installed."
  exit 0
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

case $FAMILY in arch) PATTERN='*.pkg.tar.zst' ;; debian) PATTERN='*_all.deb' ;; fedora) PATTERN="*.fc${VERSION_ID:-}.noarch.rpm" ;; esac   # Fedora rpms are per release (Python ABI)

# ── the package ──
if [ -n "$FROM" ]; then
  FROM=$(cd "$FROM" && pwd)         # absolute: apt reads "dir/x.deb" as a package name
  PKG=$(find "$FROM" -maxdepth 1 -name "$PATTERN" | sort | tail -n 1)
  [ -n "$PKG" ] || die "no $PATTERN in $FROM"
  if [ -f "$FROM/SHA256SUMS" ]; then (cd "$FROM" && sha256sum --ignore-missing -c SHA256SUMS >/dev/null) || die "checksum mismatch in $FROM"; fi
else
  say "Finding the ${WANT:+v${WANT#v} }release"
  # Release files by URL, not through GitHub's API (60 anonymous requests an hour per address,
  # shared on offices, carrier NAT and CI): SHA256SUMS names every file in the release.
  if [ -n "$WANT" ]; then BASE=https://github.com/$REPO/releases/download/v${WANT#v}
  else BASE=https://github.com/$REPO/releases/latest/download; fi
  fetch "$BASE/SHA256SUMS" "$TMP/SHA256SUMS" || die "no ${WANT:+v${WANT#v} }release found"
  name=$(awk '{print $2}' "$TMP/SHA256SUMS" | grep -E "^$(printf '%s' "$PATTERN" | sed 's/\./\\./g; s/\*/.*/g')\$" | head -n 1)
  [ -n "$name" ] || die "the release has no $PATTERN package"
  PKG=$TMP/$name
  say "Downloading $name"
  fetch "$BASE/$name" "$PKG"
  (cd "$TMP" && sha256sum --ignore-missing -c SHA256SUMS >/dev/null) || die "checksum mismatch: refusing to install"
fi

# ── Proton's libraries and the app ──
case $FAMILY in
  arch)
    say "Installing (Proton's libraries come from Arch's own repositories)"
    $SUDO pacman -U --noconfirm --needed "$PKG" ||
      die "pacman could not install it; bring the system up to date (sudo pacman -Syu) and run this again"
    ;;
  debian)
    export DEBIAN_FRONTEND=noninteractive
    if ! grep -rqs repo.protonvpn.com /etc/apt/sources.list /etc/apt/sources.list.d/; then
      say "Adding Proton's apt repository"
      fetch "https://repo.protonvpn.com/debian/dists/stable/main/binary-all/$PROTON_DEB" "$TMP/$PROTON_DEB"
      echo "$PROTON_DEB_SHA256  $TMP/$PROTON_DEB" | sha256sum -c - >/dev/null || die "Proton's repository package failed its checksum"
      chmod 644 "$TMP/$PROTON_DEB" && chmod 755 "$TMP"     # apt's sandbox user must read it
      $SUDO apt-get update -qq
      $SUDO apt-get install -y "$TMP/$PROTON_DEB"           # pulls gnupg, which minimal systems lack
    fi
    $SUDO apt-get update -qq
    say "Installing"
    $SUDO apt-get install -y "$PKG"
    if ! python3 -c 'import PySide6.QtQuick' 2>/dev/null; then
      say "No PySide6 package here (Ubuntu 24.04): installing it into $VENV"
      $SUDO apt-get install -y python3-venv libegl1 libgl1 libxkbcommon0 libfontconfig1
      $SUDO python3 -m venv --system-site-packages "$VENV"
      $SUDO "$VENV/bin/pip" install --quiet --upgrade PySide6-Essentials
    fi
    ;;
  fedora)
    if ! dnf repolist 2>/dev/null | grep -qi protonvpn; then
      say "Adding Proton's rpm repository"
      base="https://repo.protonvpn.com/fedora-${VERSION_ID}-stable/protonvpn-stable-release"
      fetch "$base/" "$TMP/index.html" || die "Proton has no repository for Fedora ${VERSION_ID}"
      rel=$(grep -o 'protonvpn-stable-release-[0-9.]*-[0-9]*\.noarch\.rpm' "$TMP/index.html" | sort -uV | tail -n 1)
      [ -n "$rel" ] || die "Proton has no repository package for Fedora ${VERSION_ID}"
      $SUDO dnf install -y "$base/$rel"
    fi
    say "Installing"
    $SUDO dnf install -y "$PKG"
    ;;
esac

say "Installed. Start \"ProtonVPN Qt\" from your applications menu, or run: proton-vpn-qt"
