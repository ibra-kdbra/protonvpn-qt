"""Crash guard: runs the app as a child process and starts it again after a crash.

The VPN tunnel belongs to NetworkManager, so it outlives the app. Without this guard a crash
leaves a working VPN with no window and no tray icon (seen 4–8 Dec 2026: SIGABRT inside libnm
reading a freed D-Bus message after the GLib 2.90.2 / PySide6 6.12.1 updates). The restarted app
adopts the running tunnel and comes back in the tray. Imports only the standard library, so the
guard costs a few MB and cannot crash the same way.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

CHILD_ENV = "PROTON_VPN_QT_CHILD"
# Signals that mean the app crashed. SIGTERM/SIGINT/SIGHUP are someone stopping it on purpose;
# SIGKILL counts as a crash only when the guard did not pass a stop on (the kernel's OOM killer).
CRASH_SIGNALS = {signal.SIGABRT, signal.SIGSEGV, signal.SIGBUS, signal.SIGFPE, signal.SIGILL}
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
MAX_CRASHES, WINDOW_S = 5, 600          # give up after 5 crashes in 10 minutes (a crash loop)
QUIT = "quit"                           # the app writes this when the user quits: no restart then
PKG_ROOT = Path(__file__).resolve().parents[1]


def runtime_file(name: str) -> Path:
    """A per-user file in the session's runtime folder (never a predictable name in a shared /tmp,
    where another user could plant a symlink)."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / f"proton-vpn-qt-{os.getuid()}.{name}"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "proton-vpn-qt" / name


def window_state_file() -> Path:
    """Where the app notes whether its window is shown ("1"/"0", or QUIT), for a restart."""
    return runtime_file("window")


def claim_single_instance():
    """Hold the per-user app lock (an fd to keep open), or ask the running copy to show its
    window and return None. The kernel drops the lock when its process dies, crash or not."""
    import fcntl
    path = runtime_file("lock")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        runtime_file("show").write_text(str(time.time()))     # the running copy watches this file
        return None
    return fd


def is_crash(code: int, stopping: bool = False) -> bool:
    return code < 0 and (-code in CRASH_SIGNALS or (-code == signal.SIGKILL and not stopping))


def _read_state() -> str:
    try:
        return window_state_file().read_text().strip()
    except OSError:
        return ""


def _tell_user(text: str):
    """A desktop notification: launched from the menu, nobody sees stderr."""
    try:
        subprocess.run(["notify-send", "-a", "ProtonVPN Qt", "-i", "proton-vpn-qt", "-u", "critical",
                        "ProtonVPN Qt stopped", text], timeout=5, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def supervise(argv: list[str], run=subprocess.Popen, now=time.monotonic, notify=_tell_user) -> int:
    """Run `python -m proton_vpn_qt argv` until it exits without crashing; return its exit code."""
    # -P: never import from the current folder (a checkout with its own proton_vpn_qt/ or proton/),
    # so the package is found through its real location instead.
    env = dict(os.environ, **{CHILD_ENV: "1"},
               PYTHONPATH=os.pathsep.join(p for p in (str(PKG_ROOT), os.environ.get("PYTHONPATH")) if p))
    crashes: list[float] = []
    args = list(argv)
    live = {"child": None, "stopping": False}

    def forward(sig, _frame):
        live["stopping"] = True
        if live["child"] is not None:
            live["child"].send_signal(sig)
    # handlers first: a stop that arrives while the child is starting still reaches it
    old = {s: signal.signal(s, forward) for s in STOP_SIGNALS}
    try:
        while True:
            live["child"] = run([sys.executable, "-P", "-m", "proton_vpn_qt", *args], env=env)
            if live["stopping"]:
                live["child"].send_signal(signal.SIGTERM)
            code = live["child"].wait()
            if not is_crash(code, live["stopping"]):
                return code
            if _read_state() == QUIT:           # crashed while closing after the user chose Quit
                return 0
            t = now()
            crashes = [c for c in crashes if t - c < WINDOW_S] + [t]
            print(f"proton-vpn-qt: crashed ({signal.Signals(-code).name}); "
                  f"restart {len(crashes)}/{MAX_CRASHES}", file=sys.stderr, flush=True)
            if len(crashes) >= MAX_CRASHES:
                notify(f"It crashed {MAX_CRASHES} times in {WINDOW_S // 60} minutes and was not started "
                       "again. Your VPN connection and kill switch are unchanged. Logs: "
                       "~/.cache/Proton/VPN/logs/proton-vpn-qt.log")
                return 128 - code
            args = [a for a in args if a != "--start-minimized"]
            if _read_state() != "1":
                args.append("--start-minimized")    # it was in the tray: come back there
    finally:
        for s, h in old.items():
            signal.signal(s, h)
