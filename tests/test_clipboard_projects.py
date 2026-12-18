"""Clipboard project routing, independent of the desktop clipboard."""
from unittest.mock import Mock

import pytest

pytest.importorskip("gi")

from gi.repository import GLib

from mdviewer.history import HistoryLimits, load_preferences
from mdviewer.history_app import HistoryApplication
from mdviewer.history_gnome import GnomeCapture
from mdviewer.history_ipc import INTERFACE, object_path


@pytest.fixture
def project_app(tmp_path, monkeypatch):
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
    yield app
    app.project_session.shutdown()


@pytest.fixture
def service(project_app, monkeypatch):
    monkeypatch.setattr(project_app.project_session, "_send", Mock())
    return project_app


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


@pytest.mark.parametrize("mirror_configured", [False, True])
def test_clear_history_keeps_project_only_capture_in_flight(service, mirror_configured):
    service.set_enabled(True)
    service._captured("previous", False)
    start(service, "Scope", ":1.7")
    if mirror_configured:
        assert service.set_project_mirroring(True)
        service.toggle_pause()
    service.capture.discard_pending.reset_mock()
    service.clear()
    service.capture.discard_pending.assert_not_called()
    service._captured("project clip", False)
    assert service.history.entries == []
    assert service.project_session._send.call_args.args[2] == "project clip"


@pytest.mark.parametrize("start_mirroring", ["enable history", "resume history", "enable mirroring"])
def test_queued_project_only_clip_cannot_enter_history(service, start_mirroring):
    bus = Mock()
    bus.call_sync.return_value = GLib.Variant("(b)", (False,))
    service.capture = capture = GnomeCapture(
        bus, service.get_application_id(), service._captured, service.report,
        lambda: service.history.limits.item_bytes, service._forget_current, service._capture_state,
    )
    capture.owner = ":1.2"
    capture.retry()
    if start_mirroring != "enable history":
        service.set_enabled(True)
    if start_mirroring != "enable mirroring":
        assert service.set_project_mirroring(True)
    if start_mirroring == "resume history":
        service.toggle_pause()
    token = start(service, "Scope", ":1.7")

    def bridge_offer(text):
        _, _, generation = bus.call_sync.call_args.args[4].unpack()
        return GLib.Variant("(ubsay)", (generation, False, "utf-8", text.encode()))

    pending = bridge_offer("copied before mirroring")
    if start_mirroring == "enable history":
        service.set_enabled(True)
    elif start_mirroring == "resume history":
        service.toggle_pause()
    else:
        assert service.set_project_mirroring(True)

    capture.receive(capture.owner, pending)
    assert service.history.entries == []
    capture.receive(capture.owner, bridge_offer("copied while mirroring"))
    assert service.history.entries[0].text == "copied while mirroring"
    assert service.project_session._send.call_args.args == (token, "Append", "copied while mirroring")


def test_enabling_history_discards_pending_x11_project_only_capture(service):
    assert service.set_project_mirroring(True)
    start(service, "Scope", ":1.7")
    service.capture.discard_pending.reset_mock()
    service.set_enabled(True)
    service.capture.discard_pending.assert_called_once()


def test_project_only_does_not_admit_implicit_studio_clip_on_backend_loss(service):
    start(service, "Scope", ":1.7")
    service.capture.observing = False
    assert not service.admit("clipboard preview", False, False)
    assert service.history.entries == []


def test_failing_to_open_the_project_document_keeps_recording(project_app):
    bus = project_app.project_session.connection()
    token = start(project_app, "Scope", ":1.8")
    project_app.project_action(token, "open")
    finished = bus.call.call_args.args[-1]
    bus.call_finish.side_effect = GLib.Error("Could not present the document")
    finished(bus, None)

    assert project_app.active_project == token
    assert project_app.observing
    assert "Could not open" in project_app.status


@pytest.mark.parametrize("restarted", [False, True])
def test_append_failure_only_pauses_the_recording_that_sent_the_clip(project_app, restarted):
    bus = project_app.project_session.connection()
    token = start(project_app, "Scope", ":1.8")
    project_app._captured("clip", False)
    finished = bus.call.call_args.args[-1]
    if restarted:
        project_app.project_action(token, "toggle")
        project_app.project_action(token, "toggle")
    bus.call_finish.side_effect = GLib.Error("Could not append to the document")
    finished(bus, None)

    assert project_app.active_project == (token if restarted else None)


@pytest.mark.parametrize("end_before_reply", [None, "close", "lock"])
def test_explicit_open_notifies_only_shell_after_the_attached_studio_presents(
    project_app, monkeypatch, end_before_reply,
):
    app = project_app
    bus = app.project_session.connection()
    shell, studio = ":1.4", ":1.8"
    bus.call_sync.return_value = GLib.Variant("(s)", (shell,))
    monkeypatch.setattr(app, "get_dbus_connection", lambda: bus)
    app._ipc_registration = 1
    token = start(app, "Scope", studio)
    active = start(app, "Other project", ":1.9")
    path = object_path(app.get_application_id())
    parameters = GLib.Variant("(su)", (token, 1240))

    rejected = Mock()
    app._ipc_call(bus, ":1.99", path, INTERFACE, "OpenProject", parameters, rejected)
    rejected.return_dbus_error.assert_called_once()
    bus.call.assert_not_called()

    opened = Mock()
    app._ipc_call(bus, shell, path, INTERFACE, "OpenProject", parameters, opened)
    opened.return_value.assert_called_once_with(None)
    call = bus.call.call_args.args
    assert (call[0], call[3]) == (studio, "Present")
    assert app.active_project == active
    bus.emit_signal.assert_not_called()

    if end_before_reply == "close":
        app.project_action(token, "close")
    elif end_before_reply == "lock":
        app.locked = True
    call[-1](bus, None)

    if end_before_reply:
        bus.emit_signal.assert_not_called()
    else:
        bus.emit_signal.assert_called_once()
        to, signal_path, interface, signal, arguments = bus.emit_signal.call_args.args
        assert (to, signal_path, interface, signal) == (shell, path, INTERFACE, "ProjectPresented")
        assert arguments.unpack() == (studio, 1240)


@pytest.mark.parametrize("history_enabled,history_paused", [(True, True), (True, False), (False, False)])
def test_pause_all_resumes_only_the_original_routes(service, history_enabled, history_paused):
    if history_enabled:
        service.set_enabled(True)
    if history_paused:
        service.toggle_pause()
    service.set_project_mirroring(True)
    other = start(service, "Other", ":1.9")
    active = start(service, "Research", ":1.8")
    service.capture.discard_pending.reset_mock()
    service.project_action(active, "pause-all")
    assert service.all_paused and not service.observing
    assert service.current is None and not service._mirroring_project
    service.capture.discard_pending.assert_called()
    service.project_action(other, "toggle")
    service.capture_current()
    service.capture.capture_current.assert_not_called()
    assert not service.admit("automatic", False, False)
    assert not service.admit("explicit", False, True)
    service._captured("pending", False)
    service._captured("manual", True)
    service.project_session._send.assert_not_called()
    assert service.history.entries == []
    assert not service.create_project("New")
    service.project_action(other, "resume-all")
    assert service.observing and service.active_project == active
    assert service.paused == history_paused and service.preferences.enabled == history_enabled
    service._captured("resumed", False)
    service.project_session._send.assert_called_once_with(active, "Append", "resumed")
    expected = ["resumed"] if history_enabled and not history_paused else []
    assert [entry.text for entry in service.history.entries] == expected


def test_pause_all_handles_closed_project_and_locked_session(service):
    token = start(service, "Project", ":1.8")
    service.set_all_paused(True)
    service.locked = True
    service.project_action(token, "resume-all")
    assert service.all_paused
    service.locked = False
    service.project_action(token, "close")
    service.set_all_paused(False)
    assert service.active_project is None and not service.observing


@pytest.mark.parametrize("failed", [False, True])
def test_manual_batch_is_acknowledged_once_without_changing_capture(project_app, failed):
    app = project_app
    bus = app.project_session.connection()
    token = start(app, "Destination", ":1.8")
    active = start(app, "Recording", ":1.9")
    app.set_all_paused(True)
    done = Mock()
    app.project_session.send_batch(token, "first\n\nsecond", done)
    done.assert_not_called()
    call = bus.call.call_args.args
    assert (call[0], call[3], call[4].unpack()) == (":1.8", "Append", ("first\n\nsecond",))
    if failed:
        bus.call_finish.side_effect = GLib.Error("Unavailable")
    call[-1](bus, None)
    done.assert_called_once_with(not failed)
    assert app.all_paused and app.active_project == active
    app.project_session.close(token, detach=False)
    done.reset_mock()
    app.project_session.send_batch(token, "must not redirect", done)
    done.assert_called_once_with(False)
    assert bus.call.call_count == 1
