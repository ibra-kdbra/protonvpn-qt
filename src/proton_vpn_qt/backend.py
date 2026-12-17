"""Bridge between Proton's Python VPN libraries and the Qt Quick UI.

Threading follows the official GTK app: every Proton coroutine runs on ONE asyncio
loop in a background thread (the connector and NetworkManager backend bind to that
loop), and results come back to the GUI thread as queued Qt signals.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
from concurrent.futures.thread import ThreadPoolExecutor   # the class itself, never a lazy name (below)
import gc
import threading
import time
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot

from proton.vpn import logging
from proton.vpn.connection import states
from proton.vpn.core.api import ProtonVPNAPI
from proton.vpn.core.session_holder import ClientTypeMetadata
from proton.vpn.session.servers.types import ServerFeatureEnum, TierEnum

from .failover import (HELD_H, UPLINK_PROBE_IPS, BlockList, ProtocolHealth, candidates, net_label, network_key,
                       outside_reachable, probe, uplink, vpn_server)
from .extras import (AppConfig, TrafficMonitor, active_proton_connections, human_bytes, human_rate,
                     other_vpn, tunnel_device)
from . import nmfixes
from .i18n import SCRIPT_FONTS, tr
from .models import CityModel, CountryModel

logger = logging.getLogger(__name__)

PROTOCOLS = [  # (settings value, label)
    ("protun-smart", "Smart"),
    ("wireguard", "WireGuard"),
    ("protun-udp", "WireGuard (UDP)"),
    ("protun-tcp", "WireGuard (TCP)"),
    ("protun-tls", "Stealth"),
    ("openvpn-udp", "OpenVPN (UDP)"),
    ("openvpn-tcp", "OpenVPN (TCP)"),
]


def resolve_lazy_executor():
    """Python 3.15 imports concurrent.futures' executors lazily, and once PySide6 6.11 is loaded,
    reading `concurrent.futures.ThreadPoolExecutor` returns the unresolved lazy object instead of
    the class (Fedora 45, Dec 2026). asyncio's set_default_executor then fails its isinstance
    check and the whole backend thread dies. Put the real class back."""
    if not isinstance(vars(concurrent.futures).get("ThreadPoolExecutor"), type):
        concurrent.futures.ThreadPoolExecutor = ThreadPoolExecutor


class AsyncLoop:
    """One asyncio loop on a daemon thread; submit() returns concurrent futures."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="proton-asyncio", daemon=True)
        self._thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        resolve_lazy_executor()
        self.loop.set_default_executor(ThreadPoolExecutor())
        self.loop.run_forever()

    def submit(self, fn: Callable, *args, **kwargs) -> concurrent.futures.Future:
        if inspect.iscoroutinefunction(fn):
            return asyncio.run_coroutine_threadsafe(fn(*args, **kwargs), self.loop)

        async def in_executor():     # a plain function: off the loop thread too, in its executor
            return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*args, **kwargs))
        return asyncio.run_coroutine_threadsafe(in_executor(), self.loop)

    def stop(self, timeout: float = 3.0):
        """Stop the loop and wait for its thread, so nothing calls back into Qt afterwards."""
        if self.loop.is_closed():
            return
        self.loop.call_soon_threadsafe(self.loop.stop)
        if self._thread is not threading.current_thread():
            self._thread.join(timeout)


def collect_garbage_on_gui_thread(parent: QObject, tick_ms: int = 1000) -> QTimer:
    """Run Python's cycle collector only on the GUI thread.

    Automatic collection runs on whichever thread happens to allocate. When that was the
    asyncio thread, it freed a stored network error whose traceback held a Qt object, so the
    object's C++ side was destroyed off its thread while a GUI timer still pointed at it
    (SIGSEGV in Qt; the backend tests hit it on every run from PySide6 6.12.1 on, Dec 2026).

    Same generations as Python's own collector, just on this thread: the young generation
    every tick, the middle one every 10, and a full pass every 30 minutes. A full pass costs
    100-500 ms with Proton's server list loaded, so survivors are frozen afterwards and the
    frequent passes never scan them.
    """
    gc.disable()
    ticks = 0

    def collect():
        nonlocal ticks
        ticks += 1
        if ticks % 1800 == 0 or ticks == 30:       # 30 s after start-up, then every 30 min
            t0 = time.monotonic()
            gc.unfreeze()
            gc.collect()
            gc.freeze()
            logger.info(f"gc: full pass {(time.monotonic() - t0) * 1000:.0f} ms, "
                        f"{gc.get_freeze_count()} objects frozen")
        elif ticks % 10 == 0:
            gc.collect(1)
        else:
            gc.collect(0)
    return QTimer(parent, interval=tick_ms, timeout=collect)


class _StateSubscriber:
    """VPNStateSubscriber called on the loop thread; forwards to a Qt signal."""

    def __init__(self, signal):
        self._signal = signal

    def status_update(self, state):
        self._signal.emit(state)


class Superseded(Exception):
    """A newer connect or the user's Disconnect replaced this attempt before it reached the tunnel."""


class VpnBackend(QObject):
    # ── signals to QML ──
    phaseChanged = Signal()          # starting | login | twofa | verify | ready
    busyChanged = Signal()
    errorChanged = Signal()
    connectionChanged = Signal()
    accountChanged = Signal()
    settingsChanged = Signal()
    loginFailed = Signal(str)
    toast = Signal(str)
    recentsChanged = Signal()
    splitChanged = Signal()
    profilesChanged = Signal()
    appSettingsChanged = Signal()
    trafficChanged = Signal()
    timelineChanged = Signal()

    # ── internal, emitted from the loop thread (queued to the GUI thread) ──
    _stateArrived = Signal(object)
    _done = Signal(object, object)   # (callback, future)
    _serversArrived = Signal()
    _refreshError = Signal(object)

    RETRYABLE = {"Timeout", "TunnelSetupFailed", "DeviceDisconnected", "UnexpectedError"}
    MAX_RETRIES = 5
    OFFLINE_RETRY_S = 20   # after MAX_RETRIES, an offline network is retried this often, forever

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loop = AsyncLoop()
        self._api: ProtonVPNAPI | None = None
        self._connector = None
        self._phase = "starting"
        self._pending = None     # (user, password, (verification, authenticated) | None) while signing in
        self._busy = False
        self._error = ""
        self._settings = None
        # connection snapshot shown by the UI
        self._conn: dict[str, Any] = {"state": "disconnected"}
        self._connected_at = 0.0
        self.countries = CountryModel(self)
        self.cities = CityModel(self)
        self._cfg = AppConfig()
        self.traffic = TrafficMonitor(self)
        self.traffic.changed.connect(self.trafficChanged)
        self._target = None          # logical server name of the last requested connection
        self._target_ip = ""         # entry IP of the physical server we connected to
        self._spec = None            # what the user asked for: {"kind", "cc", "city", "name"}
        self._spec_protocol = None   # protocol forced by a profile, if any
        self._failures = []          # timestamps of failovers (loop guard: MAX_FAILOVERS in 10 min)
        self._stall_strikes = 0
        self._timeline: list[dict] = []   # connection events for the home timeline, newest first
        self._same_at = -1e9         # monotonic time of the last same-server reconnect
        self._probing = False
        self._last_probe_ok = 0.0
        self._protocol = ""          # protocol of the current/last connection (settings value)
        self._held_marked = False
        self._netkey = ""
        self._outage = None          # the outage being recovered from: see _outage_begin
        self._uplink_waits = 0       # stall decisions deferred because the uplink itself was down
        self._tick_wall = 0.0        # wall time of the last watchdog tick (sleep detection)
        self._user_disconnect = False
        self._attempt = 0            # bumped by every connect and Disconnect (see Superseded)
        self._retries = 0
        self._boot_retries = 0
        self._retry_timer = QTimer(self, singleShot=True, timeout=self._retry)
        self._autoconnect_done = False
        nmfixes.apply()
        self._blocks = BlockList(self._cfg)
        self._health = ProtocolHealth(self._cfg)
        if self._cfg.get("netProtocol"):      # old rule (remember Stealth after 2 quick cut-offs)
            self._cfg.set("netProtocol", {})  # replaced by ProtocolHealth, which learns what holds
        self._watchdog = QTimer(self, interval=5000, timeout=self._watchdog_tick)
        self._apps_cache: list[dict] | None = None
        self._split_starting = False

        self._stateArrived.connect(self._on_state)
        # Always queued: a job that finished before _run attached its callback would otherwise
        # run the callback inside the caller (e.g. retryStartup), before the caller is done.
        self._done.connect(lambda cb, fut: cb(fut), Qt.ConnectionType.QueuedConnection)
        self._serversArrived.connect(self._refresh_servers)
        self._refreshError.connect(self._on_refresh_error)
        self._clock = QTimer(self, interval=1000, timeout=self.connectionChanged.emit)
        self._boot_timer = QTimer(self, singleShot=True, timeout=self.retryStartup)
        self._other_vpn = ""
        self._vpn_watch = QTimer(self, interval=3000, timeout=self._poll_other_vpn)
        self._other_polling = False
        self._vpn_watch.start()
        self._gc_timer = collect_garbage_on_gui_thread(self)
        self._gc_timer.start()
        QTimer.singleShot(0, self._check_other_vpn)

        self._run(self._bootstrap, self._after_bootstrap)

    # ── plumbing ────────────────────────────────────────────────────────
    def _run(self, fn, on_done=None, *args, **kwargs):
        fut = self._loop.submit(fn, *args, **kwargs)
        if on_done:
            fut.add_done_callback(lambda f: self._done.emit(on_done, f))
        else:
            fut.add_done_callback(lambda f: self._done.emit(self._report_exception, f))
        return fut

    def _report_exception(self, fut):
        exc = fut.exception()
        if exc:
            self._set_error(self._describe(exc))

    @staticmethod
    def _describe(exc: BaseException) -> str:
        msg = getattr(exc, "error", None) or str(exc) or type(exc).__name__
        return str(msg)

    def _set_busy(self, v: bool):
        if self._busy != v:
            self._busy = v
            self.busyChanged.emit()

    def _set_error(self, msg: str):
        if msg:                                  # "" is the UI clearing it, not an error
            logger.warning(f"UI error: {msg}")
        self._error = msg
        self.errorChanged.emit()

    def _set_phase(self, phase: str):
        if self._phase != phase:
            self._phase = phase
            self.phaseChanged.emit()

    # ── startup ─────────────────────────────────────────────────────────
    @staticmethod
    def _clean_stale_killswitch():
        """Remove INACTIVE leftovers that make Proton's library time out at start-up.

        If the app is killed mid-connect, NetworkManager can keep several in-memory
        `pvpn-killswitch-ipv6` dummies, and a tunnel that went down without the app leaves its
        `ProtonVPN <server>` profile and Proton's record of it behind. Active connections are
        never touched.
        """
        import subprocess
        try:
            out = subprocess.run(["nmcli", "-t", "-f", "UUID,NAME,ACTIVE", "connection", "show"],
                                 capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
        rows = [l.split(":", 2) for l in out.splitlines() if l.count(":") >= 2]
        stale = [u for u, name, active in rows if name == "pvpn-killswitch-ipv6" and active == "no"]
        # a Proton VPN profile left behind when its tunnel went down without the app (app killed,
        # crashed, or the tunnel taken down outside it); the library can't restore it and times out
        dead_vpn = [u for u, name, active in rows if name.startswith("ProtonVPN ") and active == "no"]
        for uuid in stale + dead_vpn:
            subprocess.run(["nmcli", "connection", "delete", "uuid", uuid], capture_output=True, timeout=10)
        if stale:
            logger.warning(f"removed {len(stale)} stale pvpn-killswitch-ipv6 connections")
        if dead_vpn:
            logger.warning(f"removed {len(dead_vpn)} inactive Proton VPN connection profile(s)")
        active = {u for u, _name, a in rows if a == "yes"}
        removed = len(stale) + len(dead_vpn) + VpnBackend._clean_stale_persistence(active)
        return removed + VpnBackend._clean_stale_ks_devices()

    KS_DEVICES = ("ipv6leakintrf0", "ipv6leakintrf1", "pvpnksintrf0", "pvpnksintrf1")

    @staticmethod
    def _clean_stale_ks_devices() -> int:
        """Leftover kill-switch dummy DEVICES with no active connection.

        Proton adds its kill-switch / IPv6 leak-protection profile and then waits for
        NetworkManager to announce the device as *added*. If an old device with that name is
        still there (left behind when its profile went away), no "added" event comes, Proton
        times out after 10 s and skips the rest of its set-up, including saving the connection
        record (seen 2026-10-19 on every OpenVPN connect). Devices in use are never touched.
        """
        import subprocess
        try:
            out = subprocess.run(["nmcli", "-t", "-f", "DEVICE,STATE", "device"],
                                 capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
        idle = [d for d, _, st in (l.partition(":") for l in out.splitlines())
                if d in VpnBackend.KS_DEVICES and not st.startswith(("connected", "connecting"))]
        for dev in idle:
            subprocess.run(["nmcli", "device", "delete", dev], capture_output=True, timeout=10)
        if idle:
            logger.warning(f"removed leftover kill-switch device(s): {', '.join(idle)}")
        return len(idle)

    @staticmethod
    def _clean_stale_persistence(active_uuids: set) -> int:
        """Proton's record of "the current connection" when that connection is no longer active."""
        import json
        import os
        from pathlib import Path
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        f = cache / "Proton" / "VPN" / "connection" / "connection_persistence.json"
        try:
            cid = json.loads(f.read_text()).get("connection_id")
        except (OSError, ValueError):
            return 0
        if cid and cid not in active_uuids:
            f.unlink(missing_ok=True)
            logger.warning("removed Proton's record of a connection that is no longer active")
            return 1
        return 0

    async def _bootstrap(self):
        if self._api is None:
            self._api = ProtonVPNAPI(ClientTypeMetadata(type="gui"))
        logged_in = self._api.is_user_logged_in()
        try:
            connector = await self._api.get_vpn_connector()
        except (TimeoutError, asyncio.TimeoutError):
            loop = asyncio.get_running_loop()
            if await loop.run_in_executor(None, self._clean_stale_killswitch):
                connector = await self._api.get_vpn_connector()
            else:
                raise
        self._connector = connector
        self._connector.register(_StateSubscriber(self._stateArrived))
        return logged_in

    def _after_bootstrap(self, fut):
        exc = fut.exception()
        if exc is None:
            self._boot_retries = 0
            if fut.result():
                self._enter_ready()
            else:
                self._set_phase("login")
            return
        logger.warning(f"startup failed: {exc!r}")
        try:
            logged_in = bool(self._api and self._api.is_user_logged_in())
        except Exception:
            logged_in = False
        if not logged_in:
            self._set_error(self._describe(exc))
            self._set_phase("login")
            return
        # Signed in, but Proton/NetworkManager is not answering: retry, never sign out.
        delay = min(60, 5 * 2 ** self._boot_retries)
        self._boot_retries += 1
        self._problem = self._plain_startup_error(exc)
        self._problem_detail = f"{type(exc).__name__}: {self._describe(exc)}"
        self._problem_retry_at = int((time.time() + delay) * 1000)
        self.problemChanged.emit()
        self._set_phase("problem")
        self._boot_timer.start(delay * 1000)

    @staticmethod
    def _plain_startup_error(exc: BaseException) -> str:
        """What went wrong, in words a person can act on (the raw error goes to problemDetail)."""
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return tr("Proton's servers or NetworkManager didn't answer in time. If you're online, "
                      "your network may be blocking Proton.")
        if isinstance(exc, (ConnectionError, OSError)) or "network" in str(exc).lower():
            return tr("This computer couldn't reach Proton's servers. Check that you're online.")
        return tr("The VPN service didn't start properly.")

    problemChanged = Signal()
    problem = Property(str, lambda s: getattr(s, "_problem", ""), notify=problemChanged)
    problemDetail = Property(str, lambda s: getattr(s, "_problem_detail", ""), notify=problemChanged)
    # epoch ms of the next automatic retry; 0 while a retry is running
    problemRetryAt = Property("qint64", lambda s: getattr(s, "_problem_retry_at", 0), notify=problemChanged)

    @Slot()
    def retryStartup(self):
        self._boot_timer.stop()
        self._problem_retry_at = 0
        self.problemChanged.emit()
        self._run(self._bootstrap, self._after_bootstrap)

    def _enter_ready(self):
        self._set_phase("ready")
        self._set_busy(True)
        refresher = self._api.refresher
        emit = self._serversArrived.emit
        refresher.set_server_list_updated_callback(emit)
        refresher.set_server_loads_updated_callback(emit)
        refresher.set_error_callback(self._refreshError.emit)
        self._run(refresher.enable, self._after_refresher)

    def _after_refresher(self, fut):
        self._set_busy(False)
        if fut.exception():
            self._set_error(self._describe(fut.exception()))
            return
        self._refresh_servers()
        self.accountChanged.emit()
        self._remember_home()
        self._run(self._api.load_settings, self._got_settings)
        if self._connector is not None:
            self._on_state(self._connector.current_state)
        # auto-connect runs once the settings are loaded (_got_settings): the protocol for this
        # network is chosen from them, otherwise Proton silently uses its default protocol

    @staticmethod
    def _take_down_orphans():
        """Proton tunnels NetworkManager still runs but Proton's library no longer tracks
        (its connection record was lost): stop them so a new connection doesn't run beside one."""
        import subprocess
        names = active_proton_connections()
        for name in names:
            subprocess.run(["nmcli", "connection", "down", "id", name], capture_output=True, timeout=15)
        if names:
            logger.warning(f"took down {len(names)} Proton tunnel(s) the app had lost track of")
        return len(names)

    def _maybe_autoconnect(self):
        if self._autoconnect_done or self._conn.get("state") != "disconnected" or self._settings is None:
            return
        self._autoconnect_done = True
        orphans = active_proton_connections()
        if orphans:
            # A Proton tunnel is up but the library lost track of it (no connection record):
            # reconnect to the same server through the app, so the window shows the truth and
            # the stall watchdog covers it. The user was connected, so this ignores autoConnect.
            logger.warning(f"adopting Proton tunnel the app had lost track of: {orphans[0]}")
            self.connectServer(orphans[0].removeprefix("ProtonVPN ").strip())
            return
        mode = self._cfg.get("autoConnect")
        if mode == "fastest":
            self.quickConnect()
        elif mode == "last" and self._cfg.get("recents"):
            self.connectRecent(0)

    def _on_refresh_error(self, exc):
        from proton.session.exceptions import ProtonAPIAuthenticationNeeded
        if isinstance(exc, ProtonAPIAuthenticationNeeded):
            self.toast.emit(tr("Your session expired. Please sign in again."))
            self.logout()
        else:
            logger.warning(f"refresher error: {exc!r}")

    def _refresh_servers(self):
        if not self._api or not self._api.vpn_session_loaded:
            return
        self.countries.load(self._api.server_list, self._api.user_tier)
        self.accountChanged.emit()

    # ── account / login ─────────────────────────────────────────────────
    phase = Property(str, lambda s: s._phase, notify=phaseChanged)
    busy = Property(bool, lambda s: s._busy, notify=busyChanged)
    error = Property(str, lambda s: s._error, notify=errorChanged)

    @Slot()
    def clearError(self):
        self._set_error("")

    @Slot(str, str)
    def login(self, username: str, password: str):
        self._set_busy(True)
        self._pending = (username.strip(), password, None)
        self._run(self._api.login, self._after_login, username.strip(), password)

    def _after_login(self, fut):
        self._set_busy(False)
        exc = fut.exception()
        if exc:
            self._pending = None
            if self._phase == "verify":
                self._set_phase("login")
        if isinstance(exc, ValueError):
            self.loginFailed.emit(tr("Enter a valid Proton username or email."))
            return
        if exc:
            self.loginFailed.emit(self._describe(exc))
            return
        res = fut.result()
        hv = getattr(res, "human_verification", None)
        if getattr(res, "human_verification_required", False):   # api-core 7+: a CAPTCHA or email/SMS code
            if hv is None:                                       # the last one expired or was refused
                self._pending = None
                self._set_phase("login")
                self.loginFailed.emit(tr("The verification was not accepted. Sign in again."))
                return
            self._pending = self._pending[:2] + ((hv, res.authenticated),)
            self._set_phase("verify")
            self.openVerification()
            return
        self._pending = None
        if res.twofa_required:
            self._set_phase("twofa")
        elif res.success:
            self._enter_ready()
        else:
            self.loginFailed.emit(tr("Incorrect login credentials. Please try again."))

    @Slot()
    def openVerification(self):
        """Proton's verification page (https only, checked by api-core) in the user's browser."""
        if self._pending and self._pending[2]:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(self._pending[2][0].url))

    @Slot()
    def continueVerification(self):
        """After the user completed the verification in the browser: send it, then carry on
        like a login (2FA may follow)."""
        if not (self._pending and self._pending[2]):
            return
        user, password, (hv, authenticated) = self._pending
        self._set_busy(True)
        if authenticated:   # the API holds the session until it gets the verification
            self._run(self._api.submit_human_verification, self._after_login, hv)
        else:
            self._run(self._api.login, self._after_login, user, password, hv)

    @Slot()
    def cancelVerification(self):
        held = self._pending and self._pending[2] and self._pending[2][1]
        self._pending = None
        self.logout() if held else self._set_phase("login")

    @Slot(str)
    def submitTwoFactor(self, code: str):
        self._set_busy(True)
        self._run(self._api.submit_2fa_code, self._after_2fa, code.strip())

    def _after_2fa(self, fut):
        self._set_busy(False)
        if fut.exception():
            self.loginFailed.emit(self._describe(fut.exception()))
        elif fut.result().success:
            self._enter_ready()
        else:
            self.loginFailed.emit(tr("Incorrect two-factor code."))

    @Slot()
    def cancelTwoFactor(self):
        self.logout()

    @Slot()
    def logout(self):
        self._boot_timer.stop()
        self._retry_timer.stop()          # a pending reconnect must not bring the VPN back after sign-out
        self._watchdog.stop()
        self._user_disconnect = True
        self._spec = None
        self._set_busy(True)
        self._run(self._api.logout, self._after_logout)

    def _after_logout(self, fut):
        self._set_busy(False)
        self.countries.load(None, 0)
        self._conn = {"state": "disconnected"}
        self.connectionChanged.emit()
        self._set_phase("login")

    def _account(self):
        try:
            return self._api.account_data if self._api and self._api.vpn_session_loaded else None
        except Exception:  # session not loaded yet
            return None

    accountName = Property(str, lambda s: (s._api.account_name or "") if s._account() else "",
                           notify=accountChanged)
    planTitle = Property(str, lambda s: (s._account().plan_title or "Free") if s._account() else "",
                         notify=accountChanged)
    isFree = Property(bool, lambda s: (s._api.user_tier == TierEnum.FREE) if s._account() else True,
                      notify=accountChanged)
    publicIp = Property(str, lambda s: (s._account().location.IP if s._account() and
                                        s._account().location else ""), notify=accountChanged)
    publicCountry = Property(str, lambda s: (s._account().location.Country if s._account() and
                                             s._account().location else ""), notify=accountChanged)
    serverCount = Property(int, lambda s: s.countries.serverCount, notify=accountChanged)
    pins = Property("QVariantList", lambda s: s.countries.pins(), notify=accountChanged)
    countryCount = Property(int, lambda s: s.countries.rowCount(), notify=accountChanged)

    # ── connecting ──────────────────────────────────────────────────────
    # Connections are made to a *target* (fastest / country / city / server ...), not a fixed
    # server: candidates are probed in parallel, blocked IPs are skipped, and on failure the
    # next server (and, on repeats, Stealth) is tried — like Windscribe's automatic mode.
    failoverChanged = Signal()

    def _connect_spec(self, spec: dict, recent: dict | None = None, protocol: str | None = None,
                      failover: bool = False):
        if failover and (self._user_disconnect or not self._spec):
            return      # a queued automatic reconnect: the user disconnected or signed out since
        if not self._api or self._warn_if_other_vpn():
            return
        self._retry_timer.stop()
        self._user_disconnect = False
        if not failover:
            self._spec, self._spec_protocol = dict(spec), protocol
            self._failures = []
        if recent is not None:
            self._cfg.add_recent(recent)
            self.recentsChanged.emit()
        cc = (spec.get("cc") or "").upper()
        self._conn = {"state": "connecting", "server": "", "country": cc, "city": spec.get("city", ""),
                      "load": 0, "secureCore": spec.get("kind") == "securecore", "entry": ""}
        self.connectionChanged.emit()
        self._attempt += 1
        self._run(self._pick_and_connect, self._after_pick, dict(spec), protocol, failover, self._attempt)

    def _protocol_for(self, forced):
        if forced:
            return forced
        base = self._settings.protocol if self._settings else None
        if self._cfg.get("failover") is False or not base:
            return base
        return self._health.choose(self._netkey, base)

    async def _pick_and_connect(self, spec, forced_protocol, failover, attempt):
        loop = asyncio.get_running_loop()
        old, self._netkey = self._netkey, await loop.run_in_executor(None, network_key)
        if old and old != self._netkey:
            logger.info(f"network: {net_label(old)} -> {net_label(self._netkey)}")
        # An inactive leftover 'pvpn-killswitch-ipv6' keeps the new one from activating; Proton
        # then times out adding IPv6 leak protection, skips saving its connection record, and a
        # restarted app no longer recognises the tunnel (seen 2026-10-19). Clear leftovers first.
        await loop.run_in_executor(None, self._clean_stale_killswitch)
        if not self._connector.is_connection_active:
            await loop.run_in_executor(None, self._take_down_orphans)
        protocol = self._protocol_for(forced_protocol)
        if attempt != self._attempt:
            raise Superseded()
        if failover and self._connector.is_connection_active:
            await self._connector.disconnect()          # probes must not go into a dead tunnel
            await asyncio.sleep(1.0)
        sl = self._api.server_list
        cands = candidates(sl, self._api.user_tier, spec, self._blocks.is_blocked)
        if not cands:
            raise RuntimeError(tr("No available server for that choice (some are skipped after failing; reset "
                                  "them in Settings).") if self._blocks.count()
                               else tr("No available server for that choice."))
        if not self._connector.is_connection_active:
            top = cands[:6]
            reach = await probe([p.entry_ip for _, p in top])
            if not reach:
                raise ConnectionError(tr("None of the best servers answered. Your network may be offline "
                                         "or blocking VPN servers."))
            for _, p in top:                            # network is up, so silence means blocked
                if p.entry_ip not in reach:
                    self._blocks.block(p.entry_ip)
            cands = [(l, p) for l, p in top if p.entry_ip in reach]
        logical, phys = cands[0]
        # record the target *before* connecting: an error can arrive before _after_pick runs
        self._target, self._target_ip = logical.name, phys.entry_ip
        self._protocol = protocol or ""
        logger.info(f"failover: connecting {logical.name} {phys.entry_ip} via {protocol} on {net_label(self._netkey)}")
        server = vpn_server(logical, phys, self._api.refresher.client_config)
        if attempt != self._attempt:                    # Disconnect or a newer connect came meanwhile
            raise Superseded()
        await self._connector.connect(server, protocol=protocol)
        return logical, phys, protocol

    def _after_pick(self, fut):
        exc = fut.exception()
        if isinstance(exc, Superseded):
            self._after_user_disconnect(None)
            return
        if exc is not None:
            msg = self._describe(exc)
            self._conn = {"state": "error", "errorText": msg, "country": self._conn.get("country", "")}
            self.connectionChanged.emit()
            if isinstance(exc, ConnectionError) and not self._user_disconnect:
                self._schedule_retry("NoServerReachable")
            else:
                self._set_error(msg)
            return
        logical, phys, protocol = fut.result()
        self._target, self._target_ip = logical.name, phys.entry_ip
        self._conn.update(server=logical.name, country=logical.exit_country, city=logical.city or "",
                          load=logical.load, secureCore=ServerFeatureEnum.SECURE_CORE in logical.features,
                          entry=logical.entry_country)
        self.connectionChanged.emit()
        self.failoverChanged.emit()

    def _connect_logical(self, logical, recent: dict | None = None, protocol: str | None = None):
        """Connect to one named server (kept for callers that resolve a server themselves)."""
        if logical is None:
            return
        self._connect_spec({"kind": "server", "cc": logical.exit_country, "name": logical.name},
                           recent, protocol)

    def _pick(self, fn):
        try:
            return fn()
        except Exception as exc:
            self._set_error(self._describe(exc))
            return None

    otherVpnChanged = Signal()
    otherVpn = Property(str, lambda s: s._other_vpn, notify=otherVpnChanged)

    def _proton_active(self) -> bool:
        return self._conn.get("state") in ("connected", "connecting", "disconnecting")

    def _check_other_vpn(self):
        """Right now, on the GUI thread: only before a connect the user asked for."""
        self._set_other_vpn(other_vpn(self._proton_active()))

    def _poll_other_vpn(self):
        """Every 3 s, off the GUI thread: nmcli can hang for its whole timeout when NM is wedged."""
        if self._other_polling:
            return
        self._other_polling = True
        self._run(other_vpn, self._after_poll_other_vpn, self._proton_active())

    def _after_poll_other_vpn(self, fut):
        self._other_polling = False
        if not fut.exception():
            self._set_other_vpn(fut.result())

    def _set_other_vpn(self, name: str):
        if name != self._other_vpn:
            self._other_vpn = name
            self.otherVpnChanged.emit()

    def _warn_if_other_vpn(self):
        self._check_other_vpn()
        if self._other_vpn:
            self.toast.emit(tr("{vpn} is connected. Disconnect it first: two VPNs at once "
                               "fight over the network route.").format(vpn=self._other_vpn))
            return True
        return False

    @Slot()
    def quickConnect(self):
        self._retries = 0
        self._connect_spec({"kind": "fastest"}, {"kind": "fastest"})

    @Slot(str)
    def connectCountry(self, cc: str):
        self._retries = 0
        self._connect_spec({"kind": "country", "cc": cc}, {"kind": "country", "cc": cc})

    @Slot(str, str)
    def connectCity(self, cc: str, city: str):
        self._retries = 0
        self._connect_spec({"kind": "city", "cc": cc, "city": city}, {"kind": "city", "cc": cc, "city": city})

    @Slot(str)
    def connectSecureCore(self, cc: str):
        if self.isFree:
            self.toast.emit(tr("Secure Core needs a Proton VPN Plus plan."))
            return
        self._retries = 0
        self._connect_spec({"kind": "securecore", "cc": cc}, {"kind": "securecore", "cc": cc})

    @Slot(str)
    def connectServer(self, name: str):
        self._retries = 0
        logical = self._pick(lambda: self._api.server_list.get_by_name(name))
        if logical is not None:
            spec = {"kind": "server", "cc": logical.exit_country, "name": name}
            self._connect_spec(spec, dict(spec))

    @Slot()
    def connectAnother(self):
        """After a failure: skip the server that failed and connect to the next best one for the
        same choice. A single named server is widened to its country so there is somewhere to go."""
        self._retries = 0
        if self._target_ip:
            self._blocks.block(self._target_ip)
        spec = dict(self._spec or {"kind": "fastest"})
        if spec.get("kind") == "server":
            spec = {"kind": "country", "cc": spec.get("cc", "")}
        self._spec = spec
        self.failoverChanged.emit()
        self._connect_spec(spec, None, self._spec_protocol, failover=True)

    @Slot()
    def retrySame(self):
        """Try the same choice again without skipping anything."""
        self._retries = 0
        if self._spec:
            self._retry()
        else:
            self.quickConnect()

    @Slot(int)
    def connectRecent(self, index: int):
        rec = self._cfg.get("recents") or []
        if not 0 <= index < len(rec):
            return
        r = rec[index]
        kind = r.get("kind")
        if kind == "fastest":
            self.quickConnect()
        elif kind == "country":
            self.connectCountry(r["cc"])
        elif kind == "city":
            self.connectCity(r["cc"], r["city"])
        elif kind == "securecore":
            self.connectSecureCore(r["cc"])
        elif kind == "server":
            self.connectServer(r["name"])
        elif kind == "profile":
            self.connectProfile(r.get("profile", ""))

    # ── profiles ────────────────────────────────────────────────────────
    PROFILE_TARGETS = {
        "fastest": "Fastest country", "country": "Fastest in country", "city": "City",
        "server": "Specific server", "securecore": "Secure Core", "p2p": "Fastest P2P server",
    }

    @Property("QVariantList", notify=profilesChanged)
    def profiles(self):
        out = []
        for p in self._cfg.get("profiles") or []:
            cc = p.get("cc", "")
            name = self.countries.name_for(cc) if cc else ""
            sub = {
                "fastest": tr("Fastest country"),
                "country": name,
                "city": f"{name} · {p.get('city', '')}",
                "server": p.get("server", ""),
                "securecore": f"{tr('Secure Core')} · {name}",
                "p2p": tr("Fastest P2P server") + (f" · {name}" if cc else ""),
            }.get(p.get("target"), "")
            extra = [dict(PROTOCOLS).get(p.get("protocol"), "")] if p.get("protocol") else []
            if p.get("netshield") not in (None, "", -1):
                extra.append([tr("NetShield off"), tr("NetShield: malware"),
                              tr("NetShield: ads & trackers")][int(p["netshield"])])
            out.append(dict(p, subtitle=sub, extra=" · ".join(x for x in extra if x)))
        return out

    @Slot("QVariantMap", result=str)
    def saveProfile(self, prof):
        prof = {k: v for k, v in dict(prof).items() if k not in ("subtitle", "extra")}
        if not str(prof.get("name", "")).strip():
            self.toast.emit(tr("Give the profile a name."))
            return ""
        saved = self._cfg.save_profile(prof)
        self.profilesChanged.emit()
        return saved["id"]

    @Slot(str)
    def deleteProfile(self, pid: str):
        self._cfg.delete_profile(pid)
        self.profilesChanged.emit()

    @Slot(str)
    def connectProfile(self, pid: str):
        prof = next((p for p in self._cfg.get("profiles") or [] if p.get("id") == pid), None)
        if prof is None or not self._api:
            return
        sl, tier = self._api.server_list, self._api.user_tier
        cc, target = prof.get("cc", ""), prof.get("target", "fastest")

        spec = {"kind": target if target in ("fastest", "country", "city", "securecore", "p2p", "server")
                else "fastest", "cc": cc, "city": prof.get("city", ""), "name": prof.get("server", "")}
        if target == "server":
            logical = self._pick(lambda: sl.get_by_name(prof.get("server", "")))
            if logical is None:
                return
            spec["cc"] = logical.exit_country
        ns = prof.get("netshield")
        if ns not in (None, "", -1) and self._settings is not None and \
                int(self._settings.features.netshield) != int(ns):
            self._settings.features.netshield = int(ns)
            self._netshield_excludes_custom_dns(self._settings)
            self.settingsChanged.emit()
            self._run(self._api.save_settings, self._after_save, self._settings)
        self._retries = 0
        self._connect_spec(spec, {"kind": "profile", "cc": spec["cc"], "name": prof["name"], "profile": pid},
                           protocol=prof.get("protocol") or None)

    @Slot(result="QVariantList")
    def countryOptions(self):
        return [{"code": self.countries._rows[i]["code"], "name": self.countries._rows[i]["name"]}
                for i in range(self.countries.rowCount())]

    @Slot(str, result="QVariantList")
    def cityOptions(self, cc: str):
        if not self._api or not self._api.vpn_session_loaded:
            return []
        return sorted({s.city for s in self._api.server_list.logicals
                       if s.exit_country.upper() == cc.upper() and s.city})

    @Slot(int)
    def removeRecent(self, index: int):
        self._cfg.remove_recent(index)
        self.recentsChanged.emit()

    @Property("QVariantList", notify=recentsChanged)
    def recents(self):
        out = []
        for r in self._cfg.get("recents") or []:
            kind, cc = r.get("kind"), r.get("cc", "")
            name = self.countries.name_for(cc) if cc else ""
            title, sub = {
                "fastest": (tr("Fastest country"), tr("Quick connect")),
                "country": (name, tr("Fastest server")),
                "city": (name, r.get("city", "")),
                "securecore": (name, tr("Secure Core")),
                "server": (name, r.get("name", "")),
                "profile": (r.get("name", ""), tr("Profile · {country}").format(country=name)),
            }.get(kind, (name, ""))
            out.append({"kind": kind, "cc": cc, "title": title, "subtitle": sub})
        return out

    @Slot()
    def disconnect(self):
        self._user_disconnect = True
        self._attempt += 1                  # a connect still picking a server stops before the tunnel
        self._retry_timer.stop()
        if self._connector:
            self._conn["state"] = "disconnecting"
            self.connectionChanged.emit()
            self._run(self._connector.disconnect, self._after_user_disconnect)

    def _after_user_disconnect(self, fut):
        """Disconnect of a tunnel that never came up sends no state event: settle the UI here."""
        if fut is not None and fut.exception():
            self._report_exception(fut)
            return
        if self._user_disconnect and self._conn.get("state") in ("disconnecting", "connecting") \
                and not self._connector.is_connection_active:
            self._conn = {"state": "disconnected"}
            self.connectionChanged.emit()

    @Slot(str)
    def showCities(self, cc: str):
        if self._api and self._api.vpn_session_loaded:
            self.cities.load(self._api.server_list, self._api.user_tier, cc)

    def _on_state(self, state):
        kind = {
            states.Disconnected: "disconnected", states.Connecting: "connecting",
            states.Connected: "connected", states.Disconnecting: "disconnecting",
            states.Error: "error",
        }.get(type(state), "disconnected")
        ctx = state.context
        if kind == "disconnecting" and getattr(ctx, "reconnection", None):
            kind = "connecting"
        conn = ctx.connection if ctx else None
        if conn is not None and self._api and self._api.vpn_session_loaded:
            logical = self._api.server_list.get_by_name(conn.server_name)
            if logical:
                self._conn.update(server=logical.name, country=logical.exit_country,
                                  city=logical.city or "", load=logical.load,
                                  secureCore=ServerFeatureEnum.SECURE_CORE in logical.features,
                                  entry=logical.entry_country)
            self._conn["protocol"] = dict(PROTOCOLS).get(conn.protocol, conn.protocol) \
                if hasattr(conn, "protocol") else ""
        prev = self._conn.get("state")
        if prev == "connected" and kind != "connected" and not self._user_disconnect \
                and self._stall_strikes > 0:
            # Proton's library gave up on the tunnel while our probe was already failing
            # (it then reconnects by itself): still skip that server and count the protocol.
            self._stall_strikes = 0
            self._note_cut("dropped while stalling")
        if kind == "connected" and prev != "connected":
            name = self._conn.get("server", "") or getattr(conn, "server_name", "")
            if self._outage:
                self._event("ok", tr("Back online on {server} after {seconds} s").format(
                    server=name, seconds=int(time.time() - self._outage["t0"])))
            else:
                self._event("connected", tr("Connected to {server}").format(server=name)
                            + (f" · {self._conn['protocol']}" if self._conn.get("protocol") else ""))
        if kind == "connected" and prev != "connected" and self._outage:
            o, self._outage = self._outage, None
            logger.warning(f"outage: over after {time.time() - o['t0']:.0f} s; recovered by "
                           f"{o.get('how') or 'Proton'} on {getattr(conn, 'server_name', '') or self._target} "
                           f"via {getattr(conn, 'protocol', '') or self._protocol} (network {net_label(self._netkey)}); "
                           f"cause: {o.get('cause') or 'unknown'}")
        if prev == "connected" and kind in ("error", "disconnected") and not self._user_disconnect:
            self._event("lost", tr("Connection lost"))
            event = getattr(ctx, "event", None)
            self._outage_begin(f"Proton reported {type(event).__name__ if event else kind}")
        if kind == "disconnected" and self._user_disconnect and prev in ("connected", "connecting", "disconnecting"):
            self._event("off", tr("Disconnected"))
        if kind == "disconnected" and self._user_disconnect and self._outage:
            logger.warning(f"outage: ended by the user after {time.time() - self._outage['t0']:.0f} s")
            self._outage = None
        if kind == "connected" and prev != "connected":
            self._connected_at = time.time()
            self._held_marked = False
            self._last_probe_ok = time.monotonic()
            if conn is not None and getattr(conn, "protocol", ""):
                self._protocol = conn.protocol
            if conn is not None:
                # also when attaching to a tunnel that was already up (app restarted): failover
                # needs the server, its address and the network to skip/count a later cut-off
                self._target = getattr(conn, "server_name", "") or self._target
                self._target_ip = getattr(conn, "server_ip", "") or self._target_ip
            if not self._netkey:
                self._netkey = network_key()
        self._conn["state"] = kind
        self._conn["port"] = getattr(state, "forwarded_port", None) or 0
        if kind == "error":
            event = getattr(ctx, "event", None)
            self._conn["errorText"] = self._error_text(event)
            if prev == "connected" and time.time() - self._connected_at < self.BRIEF_S \
                    and not self._user_disconnect and self._spec and self._cfg.get("failover") is not False:
                self._failover("Dropped right after connecting")
            else:
                self._handle_error(type(event).__name__ if event else "")
        if kind == "connected":
            self._stall_strikes = 0
            if not self._watchdog.isActive():
                self._tick_wall = 0.0
            self._clock.start()
            self._watchdog.start()
            if not self.traffic._timer.isActive():
                self.traffic.use_device(tunnel_device())     # proton0 (ProTun) or tunN (OpenVPN)
                self.traffic.start()
        else:
            self._clock.stop()
            self._watchdog.stop()
            if kind != "connecting":
                self.traffic.stop()
        if kind in ("connected", "disconnected"):
            self.accountChanged.emit()  # exit IP is refreshed by the connector
        if kind == "disconnected":
            QTimer.singleShot(4000, self._remember_home)
        self.connectionChanged.emit()

    # ── automatic reconnect / failover ──────────────────────────────────
    FAILOVER_EVENTS = {"Timeout", "TunnelSetupFailed", "UnexpectedError", "Stalled"}
    BRIEF_S = 60        # a session shorter than this that drops counts as a failed connection
    OPENVPN_STALL_S = 60  # OpenVPN: probes must fail this long before it counts as a stall
    MAX_FAILOVERS = 6

    def _handle_error(self, event_name: str):
        if self._user_disconnect or not self._spec:
            return
        if event_name == "Stalled" and self._reconnect_same():
            return
        if event_name in self.FAILOVER_EVENTS and self._cfg.get("failover") is not False:
            self._failover(event_name)
        else:
            self._schedule_retry(event_name)

    SAME_SERVER_S = 300  # one same-server reconnect per stall; a second stall within this fails over

    def _reconnect_same(self) -> bool:
        """Windscribe's recovery: the network kills one tunnel *flow*, not the server (logs
        2026-10-29: a fresh connection to the same IP worked within 2 s). Rebuild the tunnel to
        the same server, which gets a new source port, before skipping the server."""
        now = time.monotonic()
        if not self._target or now - self._same_at < self.SAME_SERVER_S:
            return False
        self._same_at = now
        self._mark_recovery("same-server reconnect")
        self._event("retry", tr("Reconnecting to {server} on a fresh route").format(server=self._target))
        logger.warning(f"failover: stalled on {self._target} {self._target_ip} via {self._protocol}; "
                       f"reconnecting to the same server (network {net_label(self._netkey)})")
        self._conn["errorText"] = tr("Reconnecting…")
        self.connectionChanged.emit()
        spec = {"kind": "server", "cc": self._conn.get("country", ""), "name": self._target}
        QTimer.singleShot(0, lambda: self._connect_spec(spec, None, self._protocol or None, failover=True))
        return True

    def _note_cut(self, reason: str):
        """A connection was cut off: skip that server for a while, count it against the protocol."""
        now_net = network_key()
        if now_net != self._netkey or (self._outage or {}).get("cause", "").startswith("uplink down"):
            logger.warning(f"failover: {reason} on {self._target} via {self._protocol}, but "
                           + (f"the network changed ({net_label(self._netkey)} -> {net_label(now_net)})" if now_net != self._netkey
                              else "the uplink itself was down")
                           + ": not counted against the server or the protocol")
            return
        logger.warning(f"failover: {reason} on {self._target} {self._target_ip} via {self._protocol} "
                       f"(network {net_label(self._netkey)})")
        if self._target_ip:
            self._blocks.block(self._target_ip)
        self._health.cut(self._netkey, self._protocol)
        self.failoverChanged.emit()

    def _failover(self, reason: str):
        """The server stopped answering: skip its IP and connect to the next one. A protocol that
        keeps getting cut off on this network is replaced by the next one on the ladder."""
        now = time.time()
        self._failures = [t for t in self._failures if now - t < 600] + [now]
        old_protocol = self._protocol
        self._note_cut(reason)
        self._mark_recovery("failover to another server")
        if len(self._failures) > self.MAX_FAILOVERS:
            self._conn["errorText"] = tr("Tried {n} servers in 10 minutes; none held. "
                                         "Your network may be blocking VPN traffic right now.").format(n=self.MAX_FAILOVERS)
            self.connectionChanged.emit()
            return
        protocol = self._spec_protocol or self._protocol_for(None)
        self._event("switch", tr("Skipped {server}; trying another server").format(
            server=self._target or tr("The server")))
        if protocol and old_protocol and protocol != old_protocol:
            names = dict(PROTOCOLS)
            self._event("protocol", tr("Switching from {old} to {new} on this network").format(
                old=names.get(old_protocol, old_protocol), new=names.get(protocol, protocol)))
            self.toast.emit(tr("{old} keeps getting cut off on this network. Switching to {new}.").format(
                old=names.get(old_protocol, old_protocol), new=names.get(protocol, protocol)))
        else:
            server = self._target or tr("The server")
            self.toast.emit((tr("{server} stopped passing traffic. Trying another server…") if reason == "Stalled"
                             else tr("{server} stopped answering. Trying another server…")).format(server=server))
        self._conn["errorText"] = tr("Switching to another server…")
        self.connectionChanged.emit()
        spec = dict(self._spec)
        QTimer.singleShot(800, lambda: self._connect_spec(spec, None, protocol, failover=True))

    # Stall watchdog (every protocol: proton0 for WireGuard/Stealth, tunN for OpenVPN).
    # "Connected" but the tunnel stopped carrying traffic -> treat it as a cut-off.
    # Probe when nothing has arrived for 12 s, and at least once a minute anyway.
    @staticmethod
    def probe_command() -> str:
        """The probe script; the device name arrives as "$1", never pasted into the script."""
        return ("gw=$(ip -4 -o addr show dev \"$1\" 2>/dev/null | awk '{split($4,a,\".\"); "
                "print a[1]\".\"a[2]\".0.1\"}'); "
                "ping -c1 -W3 -I \"$1\" \"${gw:-10.2.0.1}\" >/dev/null 2>&1 || "
                "ping -c1 -W3 -I \"$1\" 1.1.1.1 >/dev/null 2>&1")

    PROBE = probe_command.__func__()

    def _watchdog_tick(self):
        now_wall = time.time()
        if self._tick_wall and now_wall - self._tick_wall > 30:
            logger.warning(f"outage: the app was paused for {(now_wall - self._tick_wall) / 60:.0f} min "
                           f"(system asleep?) on {self._target} via {self._protocol}")
            # strikes from before the sleep say nothing about the tunnel now: judge it afresh
            self._stall_strikes = self._uplink_waits = 0
        self._tick_wall = now_wall
        if self._conn.get("state") != "connected" or not self.traffic.available or self._probing:
            return
        up = time.time() - self._connected_at
        if up >= self.BRIEF_S:
            self._retries = 0               # this connection holds: the retry budget starts over
        if up < 20:
            return
        if up >= HELD_H * 3600 and not self._held_marked:
            self._held_marked = True        # this protocol holds here: prefer it on this network
            self._health.held(self._netkey, self._protocol)
            self.failoverChanged.emit()
        receiving = time.monotonic() - self.traffic.last_rx_change < 12
        if receiving and time.monotonic() - self._last_probe_ok < 60:
            self._stall_strikes = 0
            return
        from PySide6.QtCore import QProcess
        self._probing = True
        p = QProcess(self)
        p.finished.connect(lambda code, _st, p=p: self._probe_done(code, p))
        p.errorOccurred.connect(lambda err, p=p: self._probe_failed_to_start(err, p))
        p.start("sh", ["-c", self.PROBE, "sh", self.traffic.device_name])

    def _probe_failed_to_start(self, err, proc):
        """No `finished` comes after FailedToStart: free the watchdog. No strike: nothing was tested."""
        from PySide6.QtCore import QProcess
        if err == QProcess.ProcessError.FailedToStart:
            logger.warning("tunnel probe could not start (sh missing?); stall detection is off")
            proc.deleteLater()
            self._probing = False

    def _probe_done(self, code: int, proc):
        proc.deleteLater()
        self._probing = False
        if self._conn.get("state") != "connected":
            return
        if code == 0:
            self._stall_strikes = 0
            self._uplink_waits = 0
            self._last_probe_ok = time.monotonic()
            if self._outage:
                logger.warning(f"outage: over after {time.time() - self._outage['t0']:.0f} s; the tunnel "
                               f"recovered by itself on {self._target} via {self._protocol}")
                self._event("ok", tr("Back online on {server} after {seconds} s").format(
                    server=self._target, seconds=int(time.time() - self._outage["t0"])))
                self._outage = None
                self.connectionChanged.emit()         # linkHealth
            return
        self._stall_strikes += 1
        if self._stall_strikes == 1:
            self._event("stall", tr("No traffic on {server}; checking the tunnel").format(server=self._target))
            self.connectionChanged.emit()             # linkHealth
            self._stall_since = time.monotonic()
            self._outage_begin(f"probe failed, nothing received for "
                               f"{time.monotonic() - self.traffic.last_rx_change:.0f} s")
        # WireGuard/Stealth die silently, so act after two failed probes. OpenVPN rides out short
        # 4G blackouts by itself (and survives carrier IP changes), so only a minute of continuous
        # failure counts; reacting sooner swapped a healthy tunnel and logged a false cut-off.
        patient = str(self._protocol).startswith("openvpn")
        failing_for = time.monotonic() - getattr(self, "_stall_since", time.monotonic())
        logger.warning(f"tunnel probe failed ({self._stall_strikes}"
                       + (f", {failing_for:.0f}/{self.OPENVPN_STALL_S} s)" if patient else "/2)"))
        if self._stall_strikes >= 2 and (not patient or failing_for >= self.OPENVPN_STALL_S):
            self._stall_strikes = 0
            self._run(self._check_uplink, self._after_uplink_check, self._target_ip)

    # ── outage diagnosis (`outage:` lines in the log) ──────────────────
    def _outage_begin(self, noticed: str):
        if self._outage is None:
            up = time.time() - self._connected_at if self._connected_at else 0
            self._outage = {"t0": time.time(), "how": "", "cause": ""}
            logger.warning(f"outage: started on {self._target} {self._target_ip} via {self._protocol} "
                           f"(network {net_label(self._netkey)}) after {up / 60:.0f} min connected; noticed: {noticed}")

    def _mark_recovery(self, how: str):
        if self._outage is not None:
            self._outage["how"] = how

    @staticmethod
    async def _check_uplink(server_ip: str):
        """Is the uplink up, and does the server still answer outside the tunnel?"""
        net, dev = await asyncio.get_running_loop().run_in_executor(None, uplink)
        try:
            return net, await outside_reachable([ip for ip in (server_ip, *UPLINK_PROBE_IPS) if ip], dev)
        except OSError as exc:
            return net, exc

    UPLINK_WAITS = 3   # a down uplink defers the stall decision at most this often (then act anyway)

    def _after_uplink_check(self, fut):
        if self._conn.get("state") != "connected":
            return                                  # Proton already gave up on the tunnel
        net, reach = fut.result() if not fut.exception() else ("", fut.exception())
        if isinstance(reach, BaseException):
            cause, detail = "unknown (uplink check failed)", repr(reach)
        else:
            detail = ", ".join(f"{ip} {'%.0f ms' % (t * 1000) if t is not None else 'no answer'}"
                               for ip, t in reach.items())
            others = [t for ip, t in reach.items() if ip != self._target_ip]
            if net != self._netkey:
                cause = f"network changed ({net_label(self._netkey)} -> {net_label(net)})"
            elif all(t is None for t in reach.values()):
                cause = "uplink down (no internet outside the tunnel)"
            elif self._target_ip in reach and reach[self._target_ip] is None:
                cause = "server unreachable from this network (others answer)"
            else:
                cause = "the network cut this tunnel's flow (server still answers)" if others else "flow cut"
        if self._outage is not None:
            self._outage["cause"] = cause
        logger.warning(f"outage: stall on {self._target} via {self._protocol}; outside the tunnel on "
                       f"{net_label(net)}: {detail}; cause: {cause}")
        if cause.startswith("uplink down") and self._uplink_waits < self.UPLINK_WAITS:
            self._uplink_waits += 1             # reconnecting now would fail; the tunnel may come back
            logger.warning(f"outage: waiting for the uplink instead of reconnecting "
                           f"({self._uplink_waits}/{self.UPLINK_WAITS})")
            return
        self._uplink_waits = 0
        self._handle_error("Stalled")

    autoFailover = Property(bool, lambda s: s._cfg.get("failover") is not False, notify=failoverChanged)
    blockedCount = Property(int, lambda s: s._blocks.count(), notify=failoverChanged)
    networkName = Property(str, lambda s: s._netkey, notify=failoverChanged)
    # the protocol that has held on this network (shown in Settings and the home failover note)
    networkProtocol = Property(str, lambda s: dict(PROTOCOLS).get(s._health.preferred(s._netkey), ""),
                               notify=failoverChanged)

    @Slot(bool)
    def setAutoFailover(self, on: bool):
        self._cfg.set("failover", bool(on))
        self.failoverChanged.emit()

    @Slot()
    def resetFailover(self):
        self._blocks.clear()
        self._health.forget(self._netkey or network_key())
        self.failoverChanged.emit()
        self.toast.emit(tr("Skipped servers and the remembered protocol were reset."))

    def _schedule_retry(self, event_name: str):
        if self._user_disconnect or not self._spec:
            return
        if event_name == "ExpiredCertificate":
            self._run(self._force_cert_refresh, lambda f: self._retry())
            return
        if event_name not in self.RETRYABLE | {"NoServerReachable"}:
            return
        if self._retries >= self.MAX_RETRIES:
            if event_name != "NoServerReachable":
                return
            # Offline (a 4G blackout, a dead hotspot): keep trying, like Windscribe, so the
            # tunnel comes back by itself when the network does.
            self._retries += 1
            logger.warning(f"outage: network still offline, retry {self._retries} in {self.OFFLINE_RETRY_S} s")
            self._retry_timer.start(self.OFFLINE_RETRY_S * 1000)
            return
        delay = min(60, 2 ** (self._retries + 1))
        self._retries += 1
        self._conn["errorText"] = (self._conn.get("errorText") or tr("The connection failed.")) + " " + \
            tr("Retrying in {delay} s ({n}/{max}).").format(delay=delay, n=self._retries, max=self.MAX_RETRIES)
        self._retry_timer.start(delay * 1000)

    async def _force_cert_refresh(self):
        result = self._api.refresher.force_refresh_certificate()
        if asyncio.iscoroutine(result):
            await result

    def _retry(self):
        if self._user_disconnect or not self._spec or not self._api:
            return
        self._mark_recovery(f"retry {self._retries}")
        self._connect_spec(dict(self._spec), None, self._spec_protocol, failover=True)

    @staticmethod
    def _error_text(event) -> str:
        name = type(event).__name__ if event else ""
        return {
            "Timeout": tr("The connection timed out."),
            "AuthDenied": tr("The server refused the connection."),
            "TunnelSetupFailed": tr("The VPN tunnel could not be set up."),
            "DeviceDisconnected": tr("The network device disconnected."),
            "ExpiredCertificate": tr("The connection certificate expired; reconnecting."),
            "MaximumSessionsReached": tr("You reached the maximum number of VPN connections for your plan."),
        }.get(name, tr("The connection failed."))

    connectionState = Property(str, lambda s: s._conn.get("state", "disconnected"),
                               notify=connectionChanged)
    serverName = Property(str, lambda s: s._conn.get("server", ""), notify=connectionChanged)
    countryCode = Property(str, lambda s: s._conn.get("country", ""), notify=connectionChanged)
    entryCountry = Property(str, lambda s: s._conn.get("entry", ""), notify=connectionChanged)
    secureCore = Property(bool, lambda s: bool(s._conn.get("secureCore")), notify=connectionChanged)
    cityName = Property(str, lambda s: s._conn.get("city", ""), notify=connectionChanged)
    serverLoad = Property(int, lambda s: int(s._conn.get("load") or 0), notify=connectionChanged)
    protocolName = Property(str, lambda s: s._conn.get("protocol", ""), notify=connectionChanged)
    forwardedPort = Property(int, lambda s: int(s._conn.get("port") or 0), notify=connectionChanged)
    connectionError = Property(str, lambda s: s._conn.get("errorText", ""), notify=connectionChanged)

    TIMELINE_LEN = 12

    def _event(self, kind: str, text: str):
        """One line of the connection timeline: connected, stall, retry, switch, protocol, ok, lost, off."""
        self._timeline = [{"time": time.strftime("%H:%M"), "kind": kind, "text": text}] \
            + self._timeline[:self.TIMELINE_LEN - 1]
        self.timelineChanged.emit()

    timeline = Property("QVariantList", lambda s: s._timeline, notify=timelineChanged)

    @Property(str, notify=connectionChanged)
    def linkHealth(self):
        """good | degraded (a probe failed or an outage is being recovered) | the connection state."""
        st = self._conn.get("state", "disconnected")
        if st != "connected":
            return st
        return "degraded" if self._outage or self._stall_strikes else "good"

    @Property(str, notify=connectionChanged)
    def sessionTime(self):
        if self._conn.get("state") != "connected" or not self._connected_at:
            return ""
        t = int(time.time() - self._connected_at)
        return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"

    trafficAvailable = Property(bool, lambda s: s.traffic.available, notify=trafficChanged)
    downRate = Property(str, lambda s: human_rate(s.traffic.down), notify=trafficChanged)
    upRate = Property(str, lambda s: human_rate(s.traffic.up), notify=trafficChanged)
    totalTraffic = Property(str, lambda s: human_bytes(s.traffic.totalDown + s.traffic.totalUp),
                            notify=trafficChanged)
    trafficHistory = Property("QVariantList", lambda s: s.traffic.history, notify=trafficChanged)

    autoConnect = Property(str, lambda s: s._cfg.get("autoConnect"), notify=appSettingsChanged)
    themeMode = Property(str, lambda s: s._cfg.get("theme") or "dark", notify=appSettingsChanged)
    notificationsEnabled = Property(bool, lambda s: s._cfg.get("notifications") is not False,
                                    notify=appSettingsChanged)
    userDisconnected = Property(bool, lambda s: s._user_disconnect, notify=connectionChanged)
    startMinimized = Property(bool, lambda s: bool(s._cfg.get("startMinimized")), notify=appSettingsChanged)
    launchAtLogin = Property(bool, lambda s: AppConfig.launch_at_login(), notify=appSettingsChanged)

    @Slot(str, "QVariant")
    def setAppSetting(self, key: str, value):
        if key == "launchAtLogin":
            AppConfig.set_launch_at_login(bool(value))
        elif key in ("autoConnect", "startMinimized", "notifications", "theme"):
            self._cfg.set(key, value)
        elif key == "language":
            self._cfg.set(key, str(value))
            self.languageRequested.emit(str(value))   # app.py swaps catalogues and retranslates
        self.appSettingsChanged.emit()

    # Interface language: "system" or a code from i18n.LANGUAGES. uiLanguage is the one in use.
    languageRequested = Signal(str)
    languageChanged = Signal()
    language = Property(str, lambda s: s._cfg.get("language") or "system", notify=appSettingsChanged)
    uiLanguage = Property(str, lambda s: getattr(s, "_ui_language", "en"), notify=languageChanged)
    uiFont = Property(str, lambda s: SCRIPT_FONTS.get(getattr(s, "_ui_language", "en"), ""),
                      notify=languageChanged)

    @Property("QVariantList", constant=True)
    def languages(self):
        from .i18n import LANGUAGES
        return [{"value": v, "label": l} for v, l in LANGUAGES]   # QML translates "System"

    def set_ui_language(self, lang: str):
        """Called by app.py after the catalogue is installed: relabel everything built in Python."""
        self._ui_language = lang
        self.countries.relabel()
        self.languageChanged.emit()
        self.recentsChanged.emit()
        self.accountChanged.emit()
        self.connectionChanged.emit()

    @Slot(str, result=str)
    def countryOutline(self, cc: str) -> str:
        """SVG outline (map pixel space) of a country, for the map highlight."""
        from .mapgeo import outline
        for r in self.countries._rows:
            if r["code"] == (cc or "").upper():
                return outline(round(r["lat"], 3), round(r["lon"], 3))
        return ""

    # Your real location (the country Proton sees while you're NOT connected), remembered
    # so the map can draw the connection from there to the VPN server.
    homeChanged = Signal()
    homeCountry = Property(str, lambda s: s._cfg.get("home") or "", notify=homeChanged)

    def _remember_home(self):
        acc = self._account()
        cc = (acc.location.Country if acc and acc.location else "") or ""
        if cc and self._conn.get("state") == "disconnected" and not self._other_vpn \
                and cc.upper() != (self._cfg.get("home") or ""):
            self._cfg.set("home", cc.upper())
            self.homeChanged.emit()

    @Slot(str, result=str)
    def countryName(self, cc: str) -> str:
        return self.countries.name_for(cc)

    # ── settings ────────────────────────────────────────────────────────
    def _got_settings(self, fut):
        if fut.exception():
            self._set_error(self._describe(fut.exception()))
            return
        self._settings = fut.result()
        self.settingsChanged.emit()
        QTimer.singleShot(0, self._maybe_autoconnect)
        # Split tunneling needs Proton's daemon; start it only if the feature is on.
        if self._s(lambda x: x.features.split_tunneling.enabled, False):
            self._ensure_split_backend()

    def _s(self, getter, default):
        try:
            return getter(self._settings) if self._settings else default
        except Exception:
            return default

    protocol = Property(str, lambda s: s._s(lambda x: x.protocol, "wireguard"), notify=settingsChanged)
    netshield = Property(int, lambda s: s._s(lambda x: int(x.features.netshield), 0),
                         notify=settingsChanged)
    killswitch = Property(int, lambda s: s._s(lambda x: int(x.killswitch), 0), notify=settingsChanged)
    portForwarding = Property(bool, lambda s: s._s(lambda x: x.features.port_forwarding, False),
                              notify=settingsChanged)
    vpnAccelerator = Property(bool, lambda s: s._s(lambda x: x.features.vpn_accelerator, True),
                              notify=settingsChanged)
    moderateNat = Property(bool, lambda s: s._s(lambda x: x.features.moderate_nat, False),
                           notify=settingsChanged)
    ipv6 = Property(bool, lambda s: s._s(lambda x: x.ipv6, True), notify=settingsChanged)
    crashReports = Property(bool, lambda s: s._s(lambda x: x.anonymous_crash_reports, True),
                            notify=settingsChanged)

    customDns = Property(bool, lambda s: s._s(lambda x: x.custom_dns.enabled, False), notify=settingsChanged)
    customDnsList = Property(str, lambda s: s._s(
        lambda x: ", ".join(str(e.ip) for e in x.custom_dns.ip_list), ""), notify=settingsChanged)

    @Slot(bool, str)
    def setCustomDns(self, enabled: bool, ips: str):
        """Same rule as the official app: custom DNS and NetShield exclude each other."""
        import ipaddress
        from proton.vpn.core.settings.custom_dns import CustomDNSEntry
        if self._settings is None:
            return
        entries, bad = [], []
        for tok in [t.strip() for t in ips.replace(";", ",").replace(" ", ",").split(",") if t.strip()]:
            try:
                entries.append(CustomDNSEntry(ip=ipaddress.ip_address(tok)))
            except ValueError:
                bad.append(tok)
        if bad:
            self.toast.emit(tr("Not an IP address: {list}").format(list=", ".join(bad)))
            self.settingsChanged.emit()
            return
        if enabled and not entries:
            self.toast.emit(tr("Add at least one DNS server, e.g. 9.9.9.9"))
            self.settingsChanged.emit()
            return
        s = self._settings
        s.custom_dns.ip_list = tuple(entries)   # Proton 6.x settings hold tuples
        s.custom_dns.enabled = enabled
        if enabled and int(s.features.netshield) != 0:
            s.features.netshield = 0
            self.toast.emit(tr("NetShield turned off: it can't run together with custom DNS."))
        self.settingsChanged.emit()
        self._run(self._api.save_settings, self._after_save, s)

    # ── split tunneling ─────────────────────────────────────────────────
    SPLIT_PROTOCOLS = ("wireguard", "protun-")

    def _split(self):
        return self._settings.features.split_tunneling if self._settings else None

    def _split_cfg(self):
        from proton.vpn.core.settings.split_tunneling import SplitTunnelingMode
        st = self._split()
        if st is None:
            return None
        return st.include if st.mode == SplitTunnelingMode.INCLUDE else st.exclude

    def _ensure_split_backend(self, then=None):
        if self._connector is None or self._split_starting:
            return
        if self._connector.is_split_tunneling_available:
            if then:
                then()
            return
        from .splittunnel import attach_to_connector, start_daemon
        self._split_starting = True
        self.splitChanged.emit()

        async def go():
            await start_daemon()
            return await attach_to_connector(self._connector)

        def done(fut):
            self._split_starting = False
            ok = not fut.exception() and fut.result()
            if not ok:
                self.toast.emit(tr("Proton's split tunneling service could not start "
                                   "(proton-vpn-daemon / proton.VPN.service)."))
            self.splitChanged.emit()
            if ok and then:
                then()
        self._run(go, done)

    def _save_split(self):
        self.settingsChanged.emit()
        self.splitChanged.emit()
        self._run(self._api.save_settings, self._after_save, self._settings)

    splitTunneling = Property(bool, lambda s: s._s(lambda x: x.features.split_tunneling.enabled, False),
                              notify=settingsChanged)
    splitMode = Property(str, lambda s: s._s(lambda x: x.features.split_tunneling.mode.value, "exclude"),
                         notify=settingsChanged)
    splitIps = Property(str, lambda s: ", ".join(s._split_cfg().ip_ranges) if s._split_cfg() else "",
                        notify=settingsChanged)
    splitReady = Property(bool, lambda s: bool(s._connector and s._connector.is_split_tunneling_available),
                          notify=splitChanged)
    splitStarting = Property(bool, lambda s: s._split_starting, notify=splitChanged)

    @Property("QVariantList", notify=settingsChanged)
    def splitApps(self):
        from .splittunnel import app_label
        cfg = self._split_cfg()
        if cfg is None:
            return []
        apps = self._apps_cache or []
        return [app_label(p, apps) for p in cfg.app_paths]

    @Slot(result="QVariantList")
    def installedApps(self):
        from .splittunnel import installed_apps
        if self._apps_cache is None:
            try:
                self._apps_cache = installed_apps()
            except Exception as exc:
                logger.warning(f"app discovery failed: {exc!r}")
                self._apps_cache = []
        chosen = set(self._split_cfg().app_paths) if self._split_cfg() else set()
        return [dict(a, chosen=a["path"] in chosen) for a in self._apps_cache]

    @Slot(bool)
    def setSplitTunneling(self, on: bool):
        s = self._settings
        if s is None:
            return
        if on:
            needs_proto = not s.protocol.startswith(self.SPLIT_PROTOCOLS)
            needs_ks = int(s.killswitch) != 0
            if (needs_proto or needs_ks) and self._connector and self._connector.is_connection_active:
                self.toast.emit(tr("Disconnect first: split tunneling needs WireGuard/Smart and the "
                                   "kill switch off."))
                self.settingsChanged.emit()
                return
            notes = []
            if needs_proto:
                s.protocol = "protun-smart"
                notes.append(tr("protocol set to Smart"))
            if needs_ks:
                s.killswitch = 0
                notes.append(tr("kill switch turned off"))
            if notes:
                self.toast.emit(tr("Split tunneling on: {changes}.").format(changes=tr(", ").join(notes)))

            def enable():
                s.features.split_tunneling.enabled = True
                self._save_split()
            self._ensure_split_backend(enable)
        else:
            s.features.split_tunneling.enabled = False
            self._save_split()

    @Slot(str)
    def setSplitMode(self, mode: str):
        from proton.vpn.core.settings.split_tunneling import SplitTunnelingMode
        st = self._split()
        if st is None:
            return
        st.mode = SplitTunnelingMode(mode)
        self._save_split()

    @Slot(str, bool)
    def setSplitApp(self, path: str, chosen: bool):
        cfg = self._split_cfg()
        if cfg is None:
            return
        paths = list(cfg.app_paths)   # Proton 6.x holds a tuple: assign it whole
        if chosen and path not in paths:
            paths.append(path)
        elif not chosen and path in paths:
            paths.remove(path)
        cfg.app_paths = tuple(paths)
        self._save_split()

    @Slot(str)
    def setSplitIps(self, text: str):
        import ipaddress
        cfg = self._split_cfg()
        if cfg is None:
            return
        ranges, bad = [], []
        for tok in [t.strip() for t in text.replace(";", ",").replace(" ", ",").split(",") if t.strip()]:
            try:
                ranges.append(str(ipaddress.ip_network(tok, strict=False)))
            except ValueError:
                bad.append(tok)
        if bad:
            self.toast.emit(tr("Not an IP address or range: {list}").format(list=", ".join(bad)))
            self.settingsChanged.emit()
            return
        cfg.ip_ranges = tuple(ranges)
        self._save_split()

    @Slot(str)
    def copyText(self, text: str):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)
        self.toast.emit(tr("Copied {text}").format(text=text) if len(text) <= 40 and "\n" not in text else tr("Copied"))

    @Property(str, constant=True)
    def versionInfo(self):
        from importlib.metadata import PackageNotFoundError, version
        from . import __version__
        try:
            core = version("proton-vpn-api-core")
        except PackageNotFoundError:
            core = "?"
        import PySide6
        return f"ProtonVPN Qt {__version__} · Proton VPN core {core} · Qt {PySide6.__version__}"

    @Slot()
    def openLogs(self):
        import os
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        base = os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(base, "Proton", "VPN", "logs")))

    @Property("QVariantList", constant=True)
    def protocols(self):
        return [{"value": v, "label": l} for v, l in PROTOCOLS]

    @Slot(str, "QVariant")
    def setSetting(self, key: str, value):
        if self._settings is None:
            return
        s = self._settings
        if key in ("protocol", "killswitch") and self._connector and self._connector.is_connection_active:
            self.toast.emit(tr("Disconnect first to change this setting."))
            self.settingsChanged.emit()
            return
        setters = {
            "protocol": lambda: setattr(s, "protocol", str(value)),
            "killswitch": lambda: setattr(s, "killswitch", int(value)),
            "netshield": lambda: setattr(s.features, "netshield", int(value)),
            "portForwarding": lambda: setattr(s.features, "port_forwarding", bool(value)),
            "vpnAccelerator": lambda: setattr(s.features, "vpn_accelerator", bool(value)),
            "moderateNat": lambda: setattr(s.features, "moderate_nat", bool(value)),
            "ipv6": lambda: setattr(s, "ipv6", bool(value)),
            "crashReports": lambda: setattr(s, "anonymous_crash_reports", bool(value)),
        }
        if key not in setters:
            return
        if key == "killswitch" and int(value) != 0 and s.features.split_tunneling.enabled:
            s.features.split_tunneling.enabled = False  # same conflict rule as the GTK app
            self.toast.emit(tr("Split tunneling turned off: it can't run with the kill switch."))
        if key == "protocol" and not str(value).startswith(self.SPLIT_PROTOCOLS) \
                and s.features.split_tunneling.enabled:
            s.features.split_tunneling.enabled = False
            self.toast.emit(tr("Split tunneling turned off: it needs WireGuard or Smart."))
        setters[key]()
        if key == "netshield":
            self._netshield_excludes_custom_dns(s)
        self.settingsChanged.emit()
        self._run(self._api.save_settings, self._after_save, s)

    def _netshield_excludes_custom_dns(self, s):
        """Proton can't run NetShield with custom DNS (the reverse rule is in setCustomDns)."""
        dns = getattr(s, "custom_dns", None)
        if int(s.features.netshield) != 0 and dns is not None and dns.enabled:
            dns.enabled = False
            self.toast.emit(tr("Custom DNS turned off: it can't run together with NetShield."))

    def _after_save(self, fut):
        if fut.exception():
            self._set_error(self._describe(fut.exception()))
        elif self._connector and self._connector.is_connection_active:
            self.toast.emit(tr("Saved. Some changes apply after you reconnect."))

    # ── shutdown ────────────────────────────────────────────────────────
    def shutdown(self):
        for timer in (self._retry_timer, self._boot_timer, self._watchdog, self._clock):
            timer.stop()
        self.traffic._timer.stop()
        try:
            if self._api:
                self._loop.submit(self._api.refresher.disable).result(timeout=3)
        except Exception:
            pass
        self._loop.stop()
