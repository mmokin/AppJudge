"""Tests for Dynamic Interval Exploration's user-input monitor."""

import importlib
import logging
import sys
import types
from pathlib import Path


_DROIDBOT_DIR = Path(__file__).resolve().parents[1]
if "droidbot" not in sys.modules:
    package = types.ModuleType("droidbot")
    package.__path__ = [str(_DROIDBOT_DIR)]
    sys.modules["droidbot"] = package

monitor_mod = importlib.import_module("droidbot.user_interaction_monitor")
UserInteractionMonitor = monitor_mod.UserInteractionMonitor


def test_dynamic_interval_uses_base_interval_before_user_interaction():
    monitor = UserInteractionMonitor()

    assert monitor.get_dynamic_interval(base_interval=1.5, user_cooldown=5) == 1.5


def test_dynamic_interval_returns_remaining_cooldown(monkeypatch):
    monitor = UserInteractionMonitor()
    monitor.last_user_interaction = 10.0
    monkeypatch.setattr(monitor_mod.time, "time", lambda: 12.0)

    assert monitor.get_dynamic_interval(base_interval=1, user_cooldown=5) == 3.0


def test_dynamic_interval_returns_base_after_cooldown(monkeypatch):
    monitor = UserInteractionMonitor()
    monitor.last_user_interaction = 10.0
    monkeypatch.setattr(monitor_mod.time, "time", lambda: 18.0)

    assert monitor.get_dynamic_interval(base_interval=2, user_cooldown=5) == 2


def test_start_and_stop_monitoring_manage_background_thread(monkeypatch):
    created = {}

    class FakeThread:
        def __init__(self, target):
            self.target = target
            self.daemon = False
            self.started = False
            self.join_timeout = None

        def start(self):
            self.started = True

        def join(self, timeout=None):
            self.join_timeout = timeout

    def fake_thread(target):
        thread = FakeThread(target)
        created["thread"] = thread
        return thread

    monkeypatch.setattr(monitor_mod.threading, "Thread", fake_thread)
    monitor = UserInteractionMonitor()

    monitor.start_monitoring()
    assert monitor.monitoring is True
    assert created["thread"].target == monitor._monitor_touch_events
    assert created["thread"].daemon is True
    assert created["thread"].started is True

    monitor.stop_monitoring()
    assert monitor.monitoring is False
    assert created["thread"].join_timeout == 2


def test_stop_monitoring_without_thread_is_safe():
    monitor = UserInteractionMonitor()
    monitor.monitoring = True

    monitor.stop_monitoring()

    assert monitor.monitoring is False


class _FakeProcess:
    def __init__(self, lines):
        self.stdout = iter(lines)
        self.stderr = iter(())


def test_monitor_touch_events_detects_touch_and_keyboard(monkeypatch, capsys):
    lines = [
        "noise\n",
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_X 00000320\n",
        "/dev/input/event2: EV_KEY KEY_A DOWN\n",
    ]

    monkeypatch.setattr(
        monitor_mod.subprocess,
        "Popen",
        lambda *args, **kwargs: _FakeProcess(lines),
    )
    times = iter([10.0, 13.0])
    monkeypatch.setattr(monitor_mod.time, "time", lambda: next(times))
    monitor = UserInteractionMonitor()
    monitor.monitoring = True

    monitor._monitor_touch_events()

    assert monitor.last_user_interaction == 13.0
    output = capsys.readouterr().out
    assert "Manual exploration detected" in output
    assert "Manual typing detected" in output


def test_monitor_touch_events_suppresses_repeated_messages_inside_two_seconds(
    monkeypatch, capsys
):
    lines = [
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_X 00000320\n",
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 00000400\n",
    ]

    monkeypatch.setattr(
        monitor_mod.subprocess,
        "Popen",
        lambda *args, **kwargs: _FakeProcess(lines),
    )
    times = iter([10.0, 11.0])
    monkeypatch.setattr(monitor_mod.time, "time", lambda: next(times))
    monitor = UserInteractionMonitor()
    monitor.monitoring = True

    monitor._monitor_touch_events()

    assert monitor.last_user_interaction == 11.0
    output = capsys.readouterr().out
    assert output.count("Manual exploration detected") == 1


def test_monitor_touch_events_stops_without_recording_when_monitoring_disabled(monkeypatch):
    monkeypatch.setattr(
        monitor_mod.subprocess,
        "Popen",
        lambda *args, **kwargs: _FakeProcess(["EV_KEY KEY_A DOWN\n"]),
    )
    monitor = UserInteractionMonitor()
    monitor.monitoring = False

    monitor._monitor_touch_events()

    assert monitor.last_user_interaction == 0


def test_monitor_touch_events_logs_subprocess_errors(monkeypatch, caplog):
    def fail_popen(*args, **kwargs):
        raise RuntimeError("adb unavailable")

    monkeypatch.setattr(monitor_mod.subprocess, "Popen", fail_popen)
    monitor = UserInteractionMonitor()
    monitor.monitoring = True

    with caplog.at_level(logging.ERROR, logger="UserInteractionMonitor"):
        monitor._monitor_touch_events()

    assert "Error monitoring touch events: adb unavailable" in caplog.text
