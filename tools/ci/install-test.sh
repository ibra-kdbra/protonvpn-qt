#!/bin/sh
# Start to finish on a clean image, as a user would: install, start the installed app,
# uninstall, and check it is gone. Run as root in the distro image.
#   install-test.sh DIR       install.sh --from the packages CI built
#   install-test.sh --online  the README's one-liner: the published installer and release
set -eu
PKGS=${1:?usage: install-test.sh DIR-WITH-PACKAGES | --online}
URL=https://raw.githubusercontent.com/ibra-kdbra/protonvpn-qt/main/install.sh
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
installer() {   # installer [ARGS]: the way the README says, or the checkout's copy with --from
  if [ "$PKGS" != --online ]; then sh install.sh --from "$PKGS" "$@"
  elif [ "$FETCH" = wget ]; then wget -qO- "$URL" | sh -s -- "$@"
  else curl -fsSL "$URL" | sh -s -- "$@"; fi
}
installer
installer                                     # a second run changes nothing and does not fail
tools/ci/smoke.sh
if [ "$PKGS" = --online ]; then installer --uninstall; else sh install.sh --uninstall; fi
! command -v proton-vpn-qt || { echo "still installed after --uninstall"; exit 1; }
[ ! -e /opt/proton-vpn-qt ] || { echo "/opt/proton-vpn-qt left behind"; exit 1; }
left=$(ls -d /usr/lib/python3*/*-packages/proton_vpn_qt /usr/lib64/python3*/*-packages/proton_vpn_qt 2>/dev/null || true)
[ -z "$left" ] || { echo "left behind: $left"; exit 1; }
if [ "$PKGS" != --online ] && [ "${GITHUB_REF_TYPE:-}" != tag ]; then
  # this checkout's installer against the latest published release, over the internet (not in a
  # release run: that release is the previous one until this one is published; published.yml checks it)
  sh install.sh
  command -v proton-vpn-qt >/dev/null || { echo "download install did not install"; exit 1; }
  sh install.sh --uninstall
fi
echo "install-test ok"
