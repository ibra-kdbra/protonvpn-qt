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
import tempfile
import time
from pathlib import Path

CHILD_ENV = "PROTON_VPN_QT_CHILD"
# Signals that mean the app crashed. SIGKILL/SIGTERM/SIGINT are someone stopping it on purpose.
CRASH_SIGNALS = {signal.SIGABRT, signal.SIGSEGV, signal.SIGBUS, signal.SIGFPE, signal.SIGILL}
MAX_CRASHES, WINDOW_S = 5, 600          # give up after 5 crashes in 10 minutes (a crash loop)


def window_state_file() -> Path:
    """Where the app notes whether its window is shown, so a restart can bring it back the same."""
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / f"proton-vpn-qt-{os.getuid()}.window"


def is_crash(code: int) -> bool:
    return code < 0 and -code in CRASH_SIGNALS


def supervise(argv: list[str], run=subprocess.Popen, now=time.monotonic) -> int:
    """Run `python -m proton_vpn_qt argv` until it exits without crashing; return its exit code."""
    env = dict(os.environ, **{CHILD_ENV: "1"})
    crashes: list[float] = []
    args = list(argv)
    while True:
        child = run([sys.executable, "-m", "proton_vpn_qt", *args], env=env)
        forward = lambda sig, _frame: child.send_signal(sig)   # noqa: E731
        old = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            code = child.wait()
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        if not is_crash(code):
            return code
        t = now()
        crashes = [c for c in crashes if t - c < WINDOW_S] + [t]
        print(f"proton-vpn-qt: crashed ({signal.Signals(-code).name}); "
              f"restart {len(crashes)}/{MAX_CRASHES}", file=sys.stderr, flush=True)
        if len(crashes) >= MAX_CRASHES:
            return 128 - code
        try:
            shown = window_state_file().read_text().strip() == "1"
        except OSError:
            shown = False
        args = [a for a in args if a != "--start-minimized"]
        if not shown:
            args.append("--start-minimized")    # it was in the tray: come back there
