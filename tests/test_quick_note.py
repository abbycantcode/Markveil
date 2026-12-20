"""Quick Note interaction and restart checks, using only a disposable Inbox."""

from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch

import gi
import pytest

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


def _run_capture(scenario, tmp_path):
    from mdviewer.quick_note import QuickNoteApplication
    from mdviewer.notes_store import NoteStore

    application = QuickNoteApplication(NoteStore(tmp_path / "notes.db"),
                                       application_id=f"dev.abby.Test.n{uuid4().hex}")
    errors = []

    def check():
        try:
            scenario(application, tmp_path)
        except BaseException as exc:
            errors.append(exc)
        finally:
            for window in application.get_windows():
                window.destroy()
            application.quit()
        return False

    GLib.idle_add(check)
    application.run(["quick-note-test"])
    if errors:
        raise errors[0]


def desktop_identity(capture, tmp_path):
    from mdviewer import APP_ID

    desktop = Path(__file__).resolve().parents[1] / f"{APP_ID}.desktop"
    entry = GLib.KeyFile()
    entry.load_from_file(str(desktop), GLib.KeyFileFlags.NONE)
    assert capture.get_application_id() != APP_ID
    assert GLib.get_prgname() == Gdk.get_program_class() == entry.get_string("Desktop Entry", "StartupWMClass")
    assert capture.get_windows()[0].get_icon_name() == entry.get_string("Desktop Entry", "Icon")
    assert entry.get_string("Desktop Action QuickNote", "Exec") == "markveil --quick-note"


def second_activation_and_immediate_dismissal(capture, tmp_path):
    window = capture.get_windows()[0]
    window.editor.get_buffer().set_text("a thought")
    capture.activate()
    assert capture.get_windows() == [window]
    assert window.editor.is_focus()
    plain_enter = SimpleNamespace(keyval=Gdk.KEY_Return, state=0)
    assert not window._key_press(window, plain_enter)
    window.editor.emit("insert-at-cursor", "\nsecond line\n")
    with patch.object(capture.store, "suggestions", return_value=[]) as lookup:
        assert window._key_press(window, SimpleNamespace(
            keyval=Gdk.KEY_Return, state=Gdk.ModifierType.CONTROL_MASK))
        lookup.assert_not_called()
    assert capture.get_windows() == []
    assert [n.body for n in window.binding.store.list_recent()] == ["a thought\nsecond line\n"]


def empty_capture_and_failed_close_preserve_text(capture, tmp_path):
    window = capture.get_windows()[0]
    store = window.binding.store
    window.editor.get_buffer().set_text("   ")
    window.dismiss()
    assert not store.list_recent() and not capture.get_windows()
    capture.activate()
    window = capture.get_windows()[0]
    window.editor.get_buffer().set_text("keep this\n")
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("BEGIN IMMEDIATE")
        window.dismiss()
        assert window.get_visible()
        assert window.binding.body == "keep this\n"
        assert "locked" in window.status.get_text()
    window.dismiss()
    assert not capture.get_windows()
    assert store.list_recent()[0].body == "keep this\n"


def cleared_capture_restore_and_delete(capture, tmp_path):
    window = capture.get_windows()[0]
    store = window.binding.store
    buffer = window.editor.get_buffer()
    buffer.set_text("original\n")
    assert window.binding.flush()
    buffer.set_text("")
    with patch.object(window, "_cleared_choice", return_value="restore"):
        window.dismiss()
    assert window.binding.body == "original\n"
    assert store.list_recent()[0].body == "original\n"
    buffer.set_text("  ")
    with patch.object(window, "_cleared_choice", return_value="delete"):
        window.dismiss()
    assert store.list_recent() == [] and not capture.get_windows()


_CHILD = """
import sys
from gi.repository import GLib
from mdviewer.quick_note import QuickNoteApplication
from mdviewer.notes_store import NoteStore
app = QuickNoteApplication(NoteStore(sys.argv[1]), application_id=sys.argv[2])
app.register()
app.activate()
win = app.get_windows()[0]
win.editor.get_buffer().set_text('\\tfirst\\nsecond\\n\\n')
def check():
    if win.status.get_text() != 'Saved':
        return True
    print('saved', flush=True)
    if sys.stdin.readline().strip() == 'edit':
        win.editor.get_buffer().set_text('unacknowledged replacement')
        print('edited', flush=True)
        sys.stdin.readline()  # Keep the next debounce pending until the parent terminates us.
    return False
GLib.timeout_add(10, check)
GLib.MainLoop().run()
"""


def _message(process):
    assert select.select([process.stdout], [], [], 8)[0], "capture timed out"
    return process.stdout.readline().strip()


@pytest.mark.parametrize("pending", [False, True])
def test_restart_after_process_termination(tmp_path, pending):
    from mdviewer import quick_note  # noqa: F401

    if not Gtk.init_check()[0]:
        pytest.skip("Quick Note requires a GTK display")
    path = tmp_path / "notes.db"
    app_id = f"dev.abby.Test.n{uuid4().hex}"
    env = os.environ.copy()
    for directory in ("DATA", "CONFIG", "STATE", "CACHE"):
        env[f"XDG_{directory}_HOME"] = str(tmp_path / directory.lower())
    process = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(path), app_id], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True, env=env, cwd=Path(__file__).resolve().parents[1],
    )
    try:
        assert _message(process) == "saved"
        if pending:
            process.stdin.write("edit\n")
            process.stdin.flush()
            assert _message(process) == "edited"
    finally:
        process.kill()
        process.wait(timeout=5)
        process.stdin.close()
        process.stdout.close()
    result = subprocess.check_output([
        sys.executable, "-c",
        "import sys,json; from mdviewer.notes_store import NoteStore; "
        "print(json.dumps([n.body for n in NoteStore(sys.argv[1]).list_recent()]))",
        str(path),
    ], env=env, text=True)
    assert json.loads(result) == ["\tfirst\nsecond\n\n"]


def concurrent_reload_keeps_text_if_note_disappears(app, tmp_path):
    window = app.get_windows()[0]
    buffer = window.editor.get_buffer()
    buffer.set_text("initial")
    assert window.binding.flush()
    old = window.binding
    external = old.store.update(old.note_id, 1, "external")
    buffer.set_text("my pending text")
    assert not old.flush()

    def delete_and_reload():
        old.store.delete(old.note_id, external.revision)
        return Gtk.ResponseType.REJECT

    with patch.object(Gtk.MessageDialog, "run", side_effect=delete_and_reload) as choice:
        window.retry.clicked()
    choice.assert_called_once()
    assert window.get_visible() and window.binding is old
    assert "deleted" in window.status.get_text()
    assert buffer.get_text(*buffer.get_bounds(), True) == "my pending text"
    assert old.store.get(old.note_id) is None


def second_process_presents_unfinished_capture(primary, tmp_path):
    from gi.repository import GLib
    from time import monotonic, sleep

    first = primary.get_windows()[0]
    first.editor.get_buffer().set_text("still typing")
    activated = []
    primary.connect_after("activate", lambda _app: activated.append(True))
    # This starts the same application on the disposable bus under the
    # fixture's unique ID. A second primary would remain open and time out.
    process = subprocess.Popen([
        sys.executable, "-c",
        "import sys; from mdviewer.quick_note import QuickNoteApplication; "
        "from mdviewer.notes_store import NoteStore; "
        "sys.exit(QuickNoteApplication(NoteStore(sys.argv[2]),sys.argv[1]).run(['mdv']))",
        primary.get_application_id(), str(tmp_path / "secondary.db"),
    ])
    try:
        deadline = monotonic() + 6
        while monotonic() < deadline and (process.poll() is None or not activated):
            GLib.MainContext.default().iteration(False)
            sleep(.002)
        assert process.poll() == 0 and activated == [True]
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    assert primary.get_windows() == [first]
    assert first.binding.body == "still typing"
    assert not (tmp_path / "secondary.db").exists()


@pytest.mark.parametrize("scenario", [
    desktop_identity,
    second_activation_and_immediate_dismissal,
    empty_capture_and_failed_close_preserve_text,
    cleared_capture_restore_and_delete,
    second_process_presents_unfinished_capture,
    concurrent_reload_keeps_text_if_note_disappears,
])
def test_capture_window(tmp_path, scenario):
    if not Gtk.init_check()[0]:
        pytest.skip("Quick Note requires a GTK display")
    # As in production, the standalone application gets a fresh GTK process.
    process = multiprocessing.get_context("spawn").Process(target=_run_capture,
                                                           args=(scenario, tmp_path))
    process.start()
    try:
        process.join(12)
        assert process.exitcode == 0
    finally:
        if process.is_alive():
            process.kill()
            process.join(5)


def spin_until(condition):
    from time import monotonic, sleep
    deadline = monotonic() + 4
    while not condition() and monotonic() < deadline:
        GLib.MainContext.default().iteration(False)
        sleep(.002)
    assert condition()


def project_and_earlier_note_actions(app, tmp_path):
    store = app.store
    project = store.create_project("Field notes")
    body = "A familiar bird is nesting in the birch tree."
    earlier = store.create(str(uuid4()), body, project.id)
    app.get_windows()[0].dismiss()
    app.activate()
    window = app.get_windows()[0]
    assert window.project.get_active_text() == "Inbox"
    assert window.project.set_active_id(project.id)
    window.editor.get_buffer().set_text(body)
    spin_until(window.view_earlier.get_visible)
    assert store.get(window.binding.note_id).project_id == project.id
    with patch.object(Gtk.Dialog, "run", return_value=Gtk.ResponseType.REJECT):
        window.view_earlier.clicked()
    assert not window.view_earlier.get_visible()
    assert store.get(earlier.id) == earlier
    window.dismiss()

    app.activate()
    window = app.get_windows()[0]
    assert window.project.get_active_text() == "Inbox"
    assert window.project.set_active_id(project.id)
    window.editor.get_buffer().set_text(body)
    spin_until(window.view_earlier.get_visible)
    source = window.binding.note
    with patch.object(Gtk.Dialog, "run", return_value=Gtk.ResponseType.ACCEPT):
        window.view_earlier.clicked()
    assert not app.get_windows()
    assert store.get(source.id).body == body
    assert any(n.body.count(body) == 2 for n in store.list_recent())


def slow_suggestions_do_not_block_capture_or_reappear(app, tmp_path):
    from threading import Event
    window = app.get_windows()[0]
    started, release = Event(), Event()
    body = "yellow finches scatter from the red crabapple tree"
    earlier = app.store.create(str(uuid4()), body)
    def lookup(note_id):
        started.set()
        assert release.wait(4)
        return [earlier]
    with patch.object(app.store, "suggestions", side_effect=lookup):
        try:
            window.editor.get_buffer().set_text(body)
            assert window.binding.flush()
            assert started.wait(2)
            window.editor.get_buffer().set_text("later local edit")
            assert not window.view_earlier.get_visible()
            window.dismiss()
            assert app.get_windows() == []
            assert app.store.get(window.binding.note_id).body == "later local edit"
        finally:
            release.set()
    assert not window.view_earlier.get_visible()


@pytest.mark.parametrize("scenario", [project_and_earlier_note_actions,
                                      slow_suggestions_do_not_block_capture_or_reappear])
def test_repeated_observation_window(tmp_path, scenario):
    test_capture_window(tmp_path, scenario)
