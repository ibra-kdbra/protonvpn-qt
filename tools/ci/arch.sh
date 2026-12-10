#!/bin/sh
# Arch / EndeavourOS / Manjaro, run as root in archlinux:latest. Arch has no Proton repo: the
# libraries are in the official repos (extra).
set -eu
for try in 1 2 3 4; do  # mirrors drop connections now and then
  pacman -Syu --noconfirm --needed --disable-download-timeout base-devel git python python-pytest pyside6 qt6-tools inter-font \
    python-proton-vpn-api-core python-proton-keyring-linux dbus && break
  [ $try = 4 ] && exit 1
done
useradd -m builder
chown -R builder . 2>/dev/null || true
mkdir -p /run/dbus && dbus-daemon --system --fork 2>/dev/null || true  # libnm wants a system bus
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/
# Build from the checkout; installing it is tools/ci/install-test.sh's job, on a clean image.
su builder -c 'cd packaging && makepkg -f --nocheck -p PKGBUILD.local'
mkdir -p dist && cp packaging/proton-vpn-qt-*.pkg.tar.zst dist/
