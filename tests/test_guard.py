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
    return guard.supervise(["--x"], run=run, now=lambda: next(t)), calls


def test_normal_exit_is_not_restarted():
    code, calls = run_with([0])
    assert code == 0 and len(calls) == 1


def test_deliberate_stop_is_not_restarted():
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGKILL):
        code, calls = run_with([-sig])
        assert code == -sig and len(calls) == 1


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
