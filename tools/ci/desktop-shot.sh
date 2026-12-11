#!/bin/sh
# Start the installed app inside a real desktop session and take a screenshot.
#   desktop-shot.sh xfce   Xfce on a virtual X11 display (Xvfb), with its panel and tray
#   desktop-shot.sh gnome  GNOME Shell on Wayland, headless, AppIndicator tray extension on
# Run as root after install.sh: xfce in a Debian 13 container, gnome on a full Ubuntu VM (GNOME
# Shell needs systemd-logind on a system bus, which containers lack). Writes shots/<desktop>.*
set -eu
DE=${1:?usage: desktop-shot.sh xfce|gnome}
RESULT=$PWD/shots
OUT=/tmp/shots          # the session user cannot enter the runner's home; copied to RESULT at the end
mkdir -p "$OUT" "$RESULT"
export DEBIAN_FRONTEND=noninteractive
common="dbus dbus-x11 gnome-keyring at-spi2-core fonts-noto-core"
# shellcheck disable=SC2086  # $common is a list of package names, split on purpose
case $DE in
  xfce)  apt-get install -y -qq $common xvfb xfce4 xfce4-panel imagemagick >/dev/null ;;
  gnome) apt-get install -y -qq $common gnome-shell gnome-shell-extension-appindicator qt6-wayland >/dev/null ;;
  *) echo "unknown desktop $DE"; exit 2 ;;
esac

install -d -m 1777 /tmp/.X11-unix         # as on any real system: XWayland and Xvfb put sockets here
id demo >/dev/null 2>&1 || useradd -m demo
U=$(id -u demo)
install -d -m700 -o demo "/run/user/$U"
chmod 777 "$OUT"

# Inside the session, as the user: keyring, desktop, then the app through its real launcher.
PY=python3
[ -x /opt/proton-vpn-qt/venv/bin/python3 ] && PY=/opt/proton-vpn-qt/venv/bin/python3   # Ubuntu 24.04
cat > /tmp/session.sh <<'EOS'
set -u
: >"$OUT/$DE.txt"
echo "" | gnome-keyring-daemon --unlock --components=secrets >/dev/null
case $DE in
  xfce)
    startxfce4 >/tmp/de.log 2>&1 &
    sleep 12
    ;;
  gnome)
    gsettings set org.gnome.shell enabled-extensions "['appindicatorsupport@rgcjonas.gmail.com', 'ubuntu-appindicators@ubuntu.com']"
    gsettings set org.gnome.shell welcome-dialog-last-shown-version '99'
    mode=""; [ -f /usr/share/gnome-shell/modes/ubuntu.json ] && mode="--mode=ubuntu"   # as Ubuntu's session starts it
    # shellcheck disable=SC2086  # $mode is empty or one option
    gnome-shell --headless --virtual-monitor 1280x800 --unsafe-mode $mode >/tmp/de.log 2>&1 &
    sock=""
    for _ in $(seq 1 60); do
      sock=$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -name 'wayland-*' -type s 2>/dev/null | head -n 1)
      [ -n "$sock" ] && break; sleep 1
    done
    [ -n "$sock" ] || { echo "gnome-shell did not start:"; tail -n 30 /tmp/de.log; } >>"$OUT/$DE.txt"
    export WAYLAND_DISPLAY="${sock##*/}" QT_QPA_PLATFORM=wayland
    sleep 12
    gnome-extensions list --enabled >>"$OUT/$DE.txt" 2>&1 || true
    ;;
esac
# what Qt sees: is there a system tray here?
"$PY" -c 'from PySide6.QtWidgets import QApplication, QSystemTrayIcon as T; a = QApplication([]); print("tray available:", T.isSystemTrayAvailable()); print("platform:", a.platformName())' >>"$OUT/$DE.txt" 2>&1
proton-vpn-qt >/tmp/app.log 2>&1 &
sleep 20
if pgrep -u "$(id -u)" -f "[p]roton_vpn_qt" >/dev/null; then echo "app running: yes" >>"$OUT/$DE.txt"; else echo "app running: NO" >>"$OUT/$DE.txt"; fi
case $DE in
  xfce)  import -window root "$OUT/$DE.png" ;;
  gnome) gdbus call --session --dest org.gnome.Shell.Screenshot --object-path /org/gnome/Shell/Screenshot \
           --method org.gnome.Shell.Screenshot.Screenshot false false "$OUT/$DE.png" >>"$OUT/$DE.txt" 2>&1 ;;
esac
tail -n 15 /tmp/app.log >>"$OUT/$DE.txt"
echo "--- desktop log ---" >>"$OUT/$DE.txt"; tail -n 20 /tmp/de.log >>"$OUT/$DE.txt"
EOS

if [ "$DE" = xfce ]; then
  Xvfb :99 -screen 0 1280x800x24 -ac >/dev/null 2>&1 &
  sleep 2
  DISPLAY_ENV="DISPLAY=:99"
else
  DISPLAY_ENV="XDG_SESSION_TYPE=wayland"
fi
runuser -u demo -- env HOME=/home/demo DE="$DE" OUT="$OUT" PY="$PY" XDG_RUNTIME_DIR="/run/user/$U" $DISPLAY_ENV \
  timeout 150 dbus-run-session -- sh /tmp/session.sh || true
cp "$OUT"/* "$RESULT"/ 2>/dev/null || true
cat "$OUT/$DE.txt"
test -s "$OUT/$DE.png" || { echo "no screenshot"; exit 1; }
grep -q "app running: yes" "$OUT/$DE.txt" || { echo "the app did not stay up"; exit 1; }
echo "desktop-shot ok: $DE"
