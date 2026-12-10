#!/bin/sh
# Debian 13 and Ubuntu 24.04+, run as root. Proton's repo as on protonvpn.com/support/official-linux-vpn-debian
set -eu
export DEBIAN_FRONTEND=noninteractive
printf 'Acquire::Retries "5";\nAcquire::http::Pipeline-Depth "0";\n' > /etc/apt/apt.conf.d/80retries
apt_install() { for try in 1 2 3; do apt-get install -y --fix-missing "$@" && return 0; done; return 1; }
apt-get update
apt_install wget ca-certificates gnupg dbus python3-pytest \
  dpkg-dev debhelper dh-python fakeroot
REL=protonvpn-stable-release_1.0.10_all.deb
wget -q https://repo.protonvpn.com/debian/dists/stable/main/binary-all/$REL
dpkg -i $REL
apt-get update
PY=python3
if apt-cache show python3-pyside6.qtquick >/dev/null 2>&1; then
  # Debian 13: PySide6 6.8 from the distro, plus the QML modules it loads.
  apt_install python3-pyside6.qtcore python3-pyside6.qtgui python3-pyside6.qtwidgets \
    python3-pyside6.qtqml python3-pyside6.qtquick python3-pyside6.qtsvg python3-pyside6.qttest \
    qml6-module-qtquick qml6-module-qtquick-controls qml6-module-qtquick-layouts \
    qml6-module-qtquick-shapes qml6-module-qtquick-templates qml6-module-qtquick-window \
    qt6-svg-plugins qt6-l10n-tools fonts-inter
else
  # Ubuntu 24.04 has no PySide6 package: the venv the README describes (sees system packages).
  apt_install python3-venv fonts-inter libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3
  python3 -m venv --system-site-packages /opt/pyside-venv
  /opt/pyside-venv/bin/pip install --quiet PySide6-Essentials
  PY=/opt/pyside-venv/bin/python3
fi
apt_install python3-proton-vpn-api-core python3-proton-keyring-linux
mkdir -p /run/dbus && dbus-daemon --system --fork 2>/dev/null || true  # libnm wants a system bus
PYTHONPATH=src QT_QPA_PLATFORM=offscreen $PY -m pytest -q tests/
dpkg-buildpackage -us -uc -b -d   # -d: no compiler needed for an arch-all python package
mkdir -p dist && cp ../proton-vpn-qt_*_all.deb dist/
apt_install ./dist/proton-vpn-qt_*_all.deb
tools/ci/smoke.sh $PY
