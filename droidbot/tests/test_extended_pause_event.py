"""Tests for DroidBot's manual-intervention pause event."""

import importlib
import sys
import time
import types
from pathlib import Path


_DROIDBOT_DIR = Path(__file__).resolve().parents[1]
if "droidbot" not in sys.modules:
    package = types.ModuleType("droidbot")
    package.__path__ = [str(_DROIDBOT_DIR)]
    sys.modules["droidbot"] = package

input_event_mod = importlib.import_module("droidbot.input_event")
monitor_mod = importlib.import_module("droidbot.user_interaction_monitor")
ExtendedPauseEvent = input_event_mod.ExtendedPauseEvent
user_interaction_monitor = monitor_mod.user_interaction_monitor


class _FakeDevice:
    def __init__(self, activities):
        self._activities = iter(activities)

    def get_top_activity_name(self):
        return next(self._activities)


def test_extended_pause_resumes_when_target_app_is_already_foreground(monkeypatch, capsys):
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(time, "time", lambda: 123.0)
    monkeypatch.setattr(user_interaction_monitor, "last_user_interaction", 0)

    event = ExtendedPauseEvent(reason="app_exit", wait_for_activity="com.demo")
    event.send(_FakeDevice(["com.demo.MainActivity"]))

    assert sleeps == [10]
    assert user_interaction_monitor.last_user_interaction == 123.0
    assert event.pause_message_shown is False
    output = capsys.readouterr().out
    assert "App detected: com.demo.MainActivity" in output
    assert "Resuming exploration" in output


def test_extended_pause_waits_until_user_returns_to_target_app(monkeypatch, capsys):
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(time, "time", lambda: 456.0)
    monkeypatch.setattr(user_interaction_monitor, "last_user_interaction", 0)

    event = ExtendedPauseEvent(reason="unrecoverable_state", wait_for_activity="com.demo")
    event.send(_FakeDevice(["com.other.Settings", "com.demo.Home"]))

    assert sleeps == [2, 10]
    assert user_interaction_monitor.last_user_interaction == 456.0
    assert event.pause_message_shown is True
    output = capsys.readouterr().out
    assert "Waiting for app: com.demo" in output
    assert "App detected: com.demo.Home" in output
