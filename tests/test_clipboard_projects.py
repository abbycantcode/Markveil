"""Clipboard project routing, independent of the desktop clipboard."""
from unittest.mock import Mock

import pytest

pytest.importorskip("gi")

from mdviewer.history import HistoryLimits, load_preferences
from mdviewer.history_app import HistoryApplication


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = HistoryApplication()
    capture = Mock()
    capture.observing = False
    capture.observe.side_effect = lambda enabled: setattr(capture, "observing", enabled)
    app.capture = capture
    monkeypatch.setattr(app, "_update_hold", lambda: None)
    monkeypatch.setattr(app, "_notify_projects", lambda: None)
    monkeypatch.setattr(app.project_session, "connection", Mock())
    monkeypatch.setattr("mdviewer.history_projects.launch", Mock())
    monkeypatch.setattr("mdviewer.history_projects.Gio.bus_watch_name_on_connection", Mock(return_value=0))
    monkeypatch.setattr(app.project_session, "_send", Mock())
    yield app
    app.project_session.shutdown()


def start(app, title, owner):
    assert app.create_project(title)
    key = next(reversed(app.projects))
    assert app.project_session.attach(key, owner)
    app.project_session.ready(key, owner)
    assert app.active_project == key
    return key


def test_fifty_project_copies_preserve_full_history_and_clip_order(service):
    service.set_enabled(True)
    for i in range(100):
        service._captured(f"previous {i}", False)
    before = list(service.history.entries)
    a = start(service, "Scope", ":1.8")
    clips = [f"*.host{i}.test" for i in range(50)] + ["same", "same", " A\r\n B\n"]
    for clip in clips:
        service._captured(clip, False)
    assert service.history.entries == before
    assert [call.args[2] for call in service.project_session._send.call_args_list] == clips
    b = start(service, "Notes", ":1.9")
    service._captured("note", False)
    assert service.project_session._send.call_args.args == (b, "Append", "note")
    service.project_action(a, "toggle")
    service._captured("scope", False)
    assert service.project_session._send.call_args.args == (a, "Append", "scope")
    service.project_action(a, "toggle")
    service._captured("ordinary", False)
    assert service.history.entries[0].text == "ordinary"
    assert len(service.history.entries) == len(before)
    assert service.capture.discard_pending.call_count >= 4


def test_starting_project_does_not_enable_ordinary_history(service):
    key = start(service, "Project", ":1.8")
    assert service.observing and not load_preferences().enabled
    assert service.set_project_mirroring(True)
    service._captured("project only", False)
    assert service.history.entries == []
    service.project_action(key, "toggle")
    assert not service.observing
    service.set_enabled(True)
    service.toggle_pause()
    service.project_action(key, "toggle")
    assert service.observing and service.paused
    service._captured("also project only", False)
    assert service.history.entries == []
    service.toggle_pause()
    service._captured("mirrored", False)
    assert [e.text for e in service.history.entries] == ["mirrored"]
    assert service.apply_limits(HistoryLimits(7, 9))
    assert load_preferences().mirror_project_clips
    assert service.set_project_mirroring(False)
    assert load_preferences().limits == HistoryLimits(7, 9)
    service.project_action(key, "close")
    assert not service.projects and service.active_project is None
    assert service.project_session._send.call_args.args == (key, "Detach")


def test_slots_pending_handshake_and_owner_loss(service):
    for title in ("A", "B", "C", "D"):
        assert service.create_project(title)
    assert not service.create_project("fifth")
    a, b, c, d = service.projects
    assert service.project_session.attach(a, ":1.7") == "A.md"
    assert not service.project_session.attach(a, ":1.8")
    service.project_session.ready(a, ":1.8")
    assert not service.projects[a].ready
    service.project_session.ready(a, ":1.7")
    assert service.active_project is None
    assert service.project_session.attach(d, ":1.10") == "D.md"
    service.project_session.ready(d, ":1.10")
    assert service.active_project == d
    service.project_session.release(d, ":1.3")
    assert service.active_project == d
    service.project_session.release(d, ":1.10")
    assert d not in service.projects and not service.observing
    assert service.create_project("new")


def test_clear_history_keeps_project_only_capture_in_flight(service):
    service.set_enabled(True)
    service._captured("previous", False)
    start(service, "Scope", ":1.7")
    service.capture.discard_pending.reset_mock()
    service.clear()
    service.capture.discard_pending.assert_not_called()
    service._captured("project clip", False)
    assert service.history.entries == []
    assert service.project_session._send.call_args.args[2] == "project clip"


def test_project_only_does_not_admit_implicit_studio_clip_on_backend_loss(service):
    start(service, "Scope", ":1.7")
    service.capture.observing = False
    assert not service.admit("clipboard preview", False, False)
    assert service.history.entries == []
