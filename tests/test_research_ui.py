"""Real GTK interaction checks with synthetic Inbox and clipboard data."""

import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("MARKVEIL_TEST_X11") != "1",
                                reason="requires a disposable GTK display")


def test_trash_preview_restore_and_explicit_permanent_deletion(tmp_path, monkeypatch):
    from mdviewer.trash import TrashDialog
    from mdviewer.notes_store import NoteStore
    from gi.repository import Gtk

    parent = Gtk.Window()
    store = NoteStore(tmp_path / "data")
    for key in ("First", "Last"):
        store.create(key, key + "\n\nContent")
        store.delete(key, 1)
    dialog = TrashDialog(parent, store)
    try:
        assert dialog._selected().id == "Last"
        dialog.search.set_text("first")
        dialog._filter()
        assert dialog._selected().id == "First"
        assert dialog.preview.get_buffer().props.text == "First\n\nContent"
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda *_: Gtk.ResponseType.CANCEL)
        dialog._purge()
        assert len(store.list_trash()) == 2
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda *_: Gtk.ResponseType.ACCEPT)
        dialog._purge()
        assert not dialog.restore.get_sensitive() and not dialog.menu.get_sensitive()
        dialog.search.set_text("")
        dialog._filter()
        dialog.restore.clicked()
        assert store.get("Last") == dialog.restored
        assert not store.list_trash() and not store.get("First")
    finally:
        dialog.destroy()
        parent.destroy()


def test_context_backlinks_open_citing_note_and_undo_its_deletion(tmp_path, monkeypatch):
    from test_gui_smoke import _run_app_scenario, _wait_for
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.note_excerpts import Excerpt
    from gi.repository import Gtk

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "Plan.md"
    path.write_text("# Pilot\n\nUpdated text")
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))
    note = app.note_store.create_excerpts([Excerpt("Original quote", "Plan", str(path))])

    def check(studio):
        sidebar = studio.sidebar
        sidebar.set_active_tab("context")
        _wait_for(lambda: sidebar._backlink_card is not None, "Expected a backlink")
        button = sidebar._backlink_card.get_children()[1]
        assert "Quote changed" in button.get_accessible().get_name()
        button.clicked()
        assert studio.get_active_tab().note_binding.note_id == note.id
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda *_: Gtk.ResponseType.ACCEPT)
        assert studio.action_delete_note()
        assert studio._undo_trash.get_visible() and not studio.note_store.get(note.id)
        studio._undo_trash.clicked()
        assert studio.get_active_tab().note_binding.note_id == note.id
        assert not studio._undo_trash.get_visible() and not studio.note_store.list_trash()

    _run_app_scenario(app, check)


def test_revisiting_an_inbox_note_refreshes_appended_clips_but_keeps_local_edits(tmp_path, monkeypatch):
    from test_gui_smoke import _run_app_scenario
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    app = MarkdownViewerApp()
    note = app.note_store.create("target", "Original")

    def check(studio):
        tab = studio.open_note(note.id)
        buf = tab.source_buffer
        buf.place_cursor(buf.get_iter_at_offset(3))
        appended = studio.note_store.update(note.id, note.revision, "Original\n\nSecond clip")
        assert studio.open_note(note.id) is tab
        assert tab.get_text() == appended.body and tab.note_binding.note == appended
        assert buf.get_iter_at_mark(buf.get_insert()).get_offset() == 3
        studio.open_note(studio.note_store.create("other", "Other").id)
        newer = studio.note_store.update(note.id, appended.revision, "Original\n\nThree clips")
        studio.notebook.set_current_page(studio.notebook.page_num(tab))
        assert tab.get_text() == newer.body
        buf.set_text("Local edits")
        latest = studio.note_store.update(note.id, newer.revision, "Changed elsewhere")
        try:
            assert studio.open_note(note.id) is tab
            assert tab.get_text() == "Local edits" and tab.dirty
            assert tab.note_binding.note == newer
        finally:
            tab.bind_note(studio.note_store, latest)

    _run_app_scenario(app, check)
