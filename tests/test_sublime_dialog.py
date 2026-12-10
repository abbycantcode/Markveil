"""Preview only the selected workspace and keep an explicit choice for each buffer."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.skipif(os.environ.get("MARKVEIL_TEST_X11") != "1",
                                reason="requires an isolated GTK display")


def test_import_preview_cancel_select_and_repeat(tmp_path, monkeypatch):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.notes_store import NoteStore
    from mdviewer.sublime_dialog import SublimeImportDialog

    store = NoteStore(tmp_path / "db")
    messages = []
    host = SimpleNamespace(window=None, note_store=store, show_status_toast=messages.append)
    path = tmp_path / "Field notes.sublime-workspace"
    original = (Path(__file__).parent / "fixtures" / "sublime-4215.sublime-workspace").read_bytes()
    path.write_bytes(original)

    def cancel(dialog):
        assert not dialog.selected_buffers()
        assert len(dialog.model) == 3
        dialog.toggle("0")
        assert not dialog.selected_buffers()  # Path-only reference.
        dialog.toggle("2")
        assert len(dialog.selected_buffers()) == 1
        return Gtk.ResponseType.CANCEL
    monkeypatch.setattr(SublimeImportDialog, "run", cancel)
    MarkdownViewerApp._preview_sublime_workspace(host, path)
    assert not store.list_recent() and not store.list_roots()

    def accept(dialog):
        dialog.toggle("2")
        return Gtk.ResponseType.ACCEPT
    monkeypatch.setattr(SublimeImportDialog, "run", accept)
    MarkdownViewerApp._preview_sublime_workspace(host, path)
    note, = store.list_recent()
    assert note.body == "Unfiled field observation.\nSecond line.\n"
    assert "Imported 1" in messages[-1] and "skipped 0" in messages[-1]
    assert store.import_source(note.id)
    def repeat(dialog):
        assert "Already imported" in dialog.model[2][dialog.STATUS]
        dialog.toggle("1")
        dialog.toggle("2")
        return Gtk.ResponseType.ACCEPT
    monkeypatch.setattr(SublimeImportDialog, "run", repeat)
    MarkdownViewerApp._preview_sublime_workspace(host, path)
    assert "Imported 1" in messages[-1] and "skipped 1" in messages[-1]
    assert len(store.list_recent()) == 2
    assert path.read_bytes() == original
    assert set(tmp_path.iterdir()) == {store.path, path}


def test_unsupported_workspace_explains_reason_without_importing(tmp_path, monkeypatch):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.notes_store import NoteStore

    workspace = tmp_path / "unsupported.sublime-workspace"
    workspace.write_text('{"windows": []}')
    store = NoteStore(tmp_path / "db")
    messages = []
    monkeypatch.setattr(Gtk.MessageDialog, "run", lambda dialog: messages.append(dialog.props.secondary_text))
    MarkdownViewerApp._preview_sublime_workspace(SimpleNamespace(window=None, note_store=store), workspace)
    assert len(messages) == 1 and "workspace" in messages[0].lower()
    assert store.list_recent() == []
