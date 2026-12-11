#!/bin/sh
# Arch / EndeavourOS / Manjaro, run as root in archlinux:latest. Starts from a bare image: makepkg -s
# installs only what the PKGBUILD declares, and check() runs the whole suite as a normal user,
# exactly like an AUR build, so a missing dependency fails here (it hid behind a pre-installed
# list before: qt6-svg, Dec 2026).
set -eu
for try in 1 2 3 4; do  # mirrors drop connections now and then
  pacman -Syu --noconfirm --needed --disable-download-timeout base-devel git sudo dbus && break
  [ $try = 4 ] && exit 1
done
useradd -m builder
echo "builder ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/builder
chown -R builder . 2>/dev/null || true
mkdir -p /run/dbus
dbus-daemon --system --fork 2>/dev/null || true  # libnm wants a system bus
su builder -c 'cd packaging && makepkg -sf --noconfirm -p PKGBUILD.local'
# installing it is tools/ci/install-test.sh's job, on a clean image
mkdir -p dist && cp packaging/proton-vpn-qt-*.pkg.tar.zst dist/
