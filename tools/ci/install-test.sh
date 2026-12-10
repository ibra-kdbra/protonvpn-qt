#!/bin/sh
# Start to finish on a clean image, as a user would: install.sh --from the packages CI built,
# start the installed app, uninstall, and check it is gone. Run as root in the distro image.
set -eu
PKGS=${1:?usage: install-test.sh DIR-WITH-PACKAGES}
FETCH=${FETCH:-curl}            # FETCH=wget: a machine with wget and no curl
# shellcheck source=/dev/null
. /etc/os-release
# What a user's machine already has: curl (to run the installer), and for this test only a
# Secret Service and a session bus so the app can start without a desktop.
case " ${ID:-} ${ID_LIKE:-} " in
  *" arch "*)   pacman -Syu --noconfirm --needed curl gnome-keyring dbus >/dev/null ;;
  *" fedora "*) dnf install -y -q curl gnome-keyring dbus-daemon util-linux ;;
  *)            apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$FETCH" ca-certificates gnome-keyring dbus >/dev/null ;;
esac
if [ "$FETCH" = wget ]; then
  ! command -v curl >/dev/null || { echo "curl is present: this run would not test wget"; exit 1; }
fi
sh install.sh --from "$PKGS"
sh install.sh --from "$PKGS"                 # a second run changes nothing and does not fail
tools/ci/smoke.sh
sh install.sh --uninstall
! command -v proton-vpn-qt || { echo "still installed after --uninstall"; exit 1; }
[ ! -e /opt/proton-vpn-qt ] || { echo "/opt/proton-vpn-qt left behind"; exit 1; }
left=$(ls -d /usr/lib/python3*/*-packages/proton_vpn_qt /usr/lib64/python3*/*-packages/proton_vpn_qt 2>/dev/null || true)
[ -z "$left" ] || { echo "left behind: $left"; exit 1; }
echo "install-test ok"
