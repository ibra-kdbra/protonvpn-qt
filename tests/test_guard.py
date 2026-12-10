"""Crash guard: restarts after a crash signal, never after a normal or deliberate exit."""
import signal

from proton_vpn_qt import guard


class FakeChild:
    def __init__(self, code):
        self.code = code

    def wait(self):
        return self.code

    def send_signal(self, sig):
        pass


import pytest


@pytest.fixture(autouse=True)
def state_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return guard.window_state_file()


def run_with(codes, clock=None):
    calls, codes = [], list(codes)
    def run(cmd, env):
        calls.append(cmd)
        assert env[guard.CHILD_ENV] == "1"
        return FakeChild(codes.pop(0))
    t = iter(clock or range(0, 10_000, 1))
    return guard.supervise(["--x"], run=run, now=lambda: next(t), notify=lambda _t: None), calls


def test_normal_exit_is_not_restarted():
    code, calls = run_with([0])
    assert code == 0 and len(calls) == 1


def test_deliberate_stop_is_not_restarted():
    for sig in (signal.SIGTERM, signal.SIGINT):
        code, calls = run_with([-sig])
        assert code == -sig and len(calls) == 1


def test_sigkill_nobody_asked_for_is_a_crash():
    """The kernel's OOM killer sends SIGKILL: that leaves a tunnel with no app, so restart."""
    code, calls = run_with([-signal.SIGKILL, 0])
    assert code == 0 and len(calls) == 2


def test_sigkill_after_a_stop_the_guard_passed_on_is_not_restarted():
    calls = []

    class Child(FakeChild):
        def wait(self):                         # the user (or logout) stops the guard meanwhile
            signal.raise_signal(signal.SIGTERM)
            return -signal.SIGKILL
    def run(cmd, env):
        calls.append(cmd)
        return Child(0)
    assert guard.supervise([], run=run) == -signal.SIGKILL and len(calls) == 1


def test_crash_while_quitting_is_not_restarted(state_file):
    state_file.write_text(guard.QUIT)
    code, calls = run_with([-signal.SIGSEGV])
    assert code == 0 and len(calls) == 1


def test_giving_up_tells_the_user():
    told = []
    codes = [-signal.SIGABRT] * 10
    guard.supervise([], run=lambda cmd, env: FakeChild(codes.pop(0)), now=iter(range(100)).__next__,
                    notify=told.append)
    assert len(told) == 1 and "VPN connection and kill switch are unchanged" in told[0]


def test_child_never_imports_from_the_current_folder():
    seen = []
    guard.supervise([], run=lambda cmd, env: seen.append((cmd, env)) or FakeChild(0))
    cmd, env = seen[0]
    assert cmd[1:4] == ["-P", "-m", "proton_vpn_qt"]
    assert env["PYTHONPATH"].split(":")[0] == str(guard.PKG_ROOT)


def test_state_file_is_never_in_a_shared_tmp(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert guard.window_state_file() == tmp_path / "proton-vpn-qt" / "window"


def test_crash_restarts_minimized_in_tray():
    code, calls = run_with([-signal.SIGABRT, -signal.SIGSEGV, 0])
    assert code == 0 and len(calls) == 3
    assert "--start-minimized" not in calls[0]
    assert calls[1][-2:] == ["--x", "--start-minimized"] and calls[2].count("--start-minimized") == 1


def test_crash_loop_gives_up():
    code, calls = run_with([-signal.SIGABRT] * 10)
    assert len(calls) == guard.MAX_CRASHES and code == 128 + signal.SIGABRT


def test_spread_out_crashes_keep_restarting():
    clock = range(0, 100_000, guard.WINDOW_S)         # one crash per 10 minutes
    code, calls = run_with([-signal.SIGABRT] * 8 + [0], clock)
    assert code == 0 and len(calls) == 9


def test_crash_with_window_open_reopens_it(state_file):
    state_file.write_text("1")
    code, calls = run_with([-signal.SIGABRT, 0])
    assert code == 0 and "--start-minimized" not in calls[1]


def test_crash_from_tray_drops_a_stale_flag_once(state_file):
    state_file.write_text("0")
    code, calls = run_with([-signal.SIGSEGV, -signal.SIGSEGV, 0])
    assert calls[2].count("--start-minimized") == 1
