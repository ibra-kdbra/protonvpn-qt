#!/bin/sh
# After the package is installed: import the installed copy (not the checkout) and start the app
# offscreen for a few seconds, through the installed launcher and the crash guard.
set -eu
PY=python3
[ -x /opt/proton-vpn-qt/venv/bin/python3 ] && PY=/opt/proton-vpn-qt/venv/bin/python3   # Ubuntu 24.04
cd /
export QT_QPA_PLATFORM=offscreen
"$PY" -c 'import proton_vpn_qt.backend as b; print("installed at", b.__file__); assert b.__file__.startswith("/usr/"), b.__file__'
test -x /usr/bin/proton-vpn-qt
test -f /usr/share/applications/proton-vpn-qt.desktop
test -f /usr/share/icons/hicolor/scalable/apps/proton-vpn-qt.svg
# Starts through the crash guard (the real launcher path), still running after 8 s (timeout ends it: exit 124).
# A private session bus and an empty-password login keyring (what the Secret
# Service needs; no account or network involved).
# Runs as a normal user: gnome-keyring refuses to start as root in a container.
id smoke >/dev/null 2>&1 || useradd -m smoke
# what logind provides on a desktop (Proton's libraries write there)
U=$(id -u smoke); install -d -m700 -o smoke /run/user/"$U"
rc=0
runuser -u smoke -- env XDG_RUNTIME_DIR=/run/user/"$U" timeout 20 dbus-run-session -- sh -c '
  echo "" | gnome-keyring-daemon --unlock --components=secrets >/dev/null
  timeout 8 /usr/bin/proton-vpn-qt' >/tmp/smoke.log 2>&1 || rc=$?
cat /tmp/smoke.log
[ "$rc" = 124 ] || { echo "app exited early with $rc"; exit 1; }
echo "smoke ok"
