#!/bin/sh
# Fedora, run as root. Proton's repo as on protonvpn.com/support/official-linux-vpn-fedora
set -eu
V=$(cut -d' ' -f3 /etc/fedora-release)
dnf install -y --setopt=retries=10 --setopt=timeout=120 curl rpm-build python3-devel python3-pytest dbus-daemon rsms-inter-fonts \
  python3-pyside6 qt6-qtdeclarative qt6-qtsvg qt6-linguist
BASE=https://repo.protonvpn.com/fedora-$V-stable/protonvpn-stable-release
REL=$(curl -sf $BASE/ | grep -o 'protonvpn-stable-release-[0-9.]*-[0-9]*\.noarch\.rpm' | sort -V | tail -1)
dnf install -y --setopt=retries=10 --setopt=timeout=120 $BASE/$REL
dnf install -y --setopt=retries=10 --setopt=timeout=120 python3-proton-vpn-api-core python3-proton-keyring-linux
mkdir -p /run/dbus && dbus-daemon --system --fork 2>/dev/null || true  # libnm wants a system bus
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/
rpmbuild -bb --build-in-place --define "_topdir $PWD/rpmbuild" packaging/proton-vpn-qt.spec
mkdir -p dist && cp rpmbuild/RPMS/noarch/*.rpm dist/
dnf install -y --setopt=retries=10 --setopt=timeout=120 ./dist/proton-vpn-qt-*.noarch.rpm
tools/ci/smoke.sh
