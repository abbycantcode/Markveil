"""Exercise the real GTK picker with isolated note sources."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from statistics import quantiles
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("MARKVEIL_TEST_X11") != "1", reason="requires a disposable display",
)


def until(condition):
    from gi.repository import GLib
    context = GLib.MainContext.default()
    end = time.monotonic() + 5
    while time.monotonic() < end:
        if condition():
            return
        if context.pending():
            context.iteration(False)
        else:
            time.sleep(0.001)
    assert condition()


@pytest.fixture
def workspace(tmp_path):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from mdviewer.notes_picker import NotesPicker
    from mdviewer.notes_store import NoteStore

    root = tmp_path / "folder"
    root.mkdir()

    class Tab(Gtk.Box):
        def __init__(self, body, path=None):
            super().__init__()
            self.source_buffer = Gtk.TextBuffer()
            self.source_buffer.set_text(body)
            self.source_view = Gtk.TextView.new_with_buffer(self.source_buffer)
            self.current_file = str(path) if path else None
            self.display_name = path.name if path else "Untitled.md"
            self.edit_generation = self.reads = 0
            self.note_binding = None
            self.dirty = self.clipboard_mode = self.clipboard_project = self.readonly = False
            self.view_mode = "edit"

        def get_text(self):
            assert threading.current_thread() is threading.main_thread()
            self.reads += 1
            return self.source_buffer.get_text(*self.source_buffer.get_bounds(), True)

        def scroll_to_line(self, number):
            self.line = number

        def set_view_mode(self, mode):
            self.view_mode = mode

    tabs = []
    parent = Gtk.Window()
    notebook = Gtk.Notebook()
    parent.add(notebook)
    parent.show_all()

    def add_tab(body, path=None):
        tab = Tab(body, path)
        tabs.append(tab)
        notebook.append_page(tab)
        tab.show_all()
        return tab

    store = NoteStore(tmp_path / "db" / "notes.sqlite3")
    store.add_root(root)
    app = SimpleNamespace(window=parent, notebook=notebook, note_store=store,
                          get_all_tabs=lambda: tabs.copy())
    app.open_file = lambda path, **_: add_tab(Path(path).read_text(), Path(path))
    pickers = []

    def open_picker(**kwargs):
        picker = NotesPicker(app, **kwargs)
        pickers.append(picker)
        picker.show_all()
        picker.present()
        return picker

    yield SimpleNamespace(app=app, root=root, tabs=tabs, add_tab=add_tab, open=open_picker)
    for picker in pickers:
        picker.destroy()
    parent.destroy()


def test_folder_controls_and_live_note_labels(workspace):
    w = workspace
    w.app.note_store.remove_root(str(w.root))
    w.add_tab("Fresh draft")
    w.add_tab("Saved", w.root / "saved.md")
    w.add_tab("Modified", w.root / "changed.md").dirty = True
    picker = w.open()
    until(lambda: not picker._scanning and len(picker.model) == 3)
    assert {row[1]: row[4] for row in picker.model} == {
        "Fresh draft": "Unsaved", "saved.md": "Open", "changed.md": "Unsaved"
    }
    assert picker.folder_hint.get_visible() and not picker.roots.get_visible()
    assert not picker.remove.get_visible() and "file limit" not in picker.status.get_text()
    picker._change_root(w.app.note_store.add_root, str(w.root))
    until(lambda: picker.remove.get_visible() and "file limit" in picker.status.get_text())
    assert picker.roots.get_visible() and not picker.folder_hint.get_visible()
    picker.remove.clicked()
    until(lambda: picker.folder_hint.get_visible() and len(picker.model) == 3)
    assert not picker.roots.get_visible() and not picker.remove.get_visible()
    assert "file limit" not in picker.status.get_text()


def test_find_notes_highlights_literal_unicode_without_changing_selections(workspace):
    from gi.repository import Gtk
    from mdviewer.notes_picker import _highlight

    text = "Take <Straße> & STRASSE"
    assert _highlight(text, "strasse") == "Take &lt;<b><u>Straße</u></b>&gt; &amp; <b><u>STRASSE</u></b>"
    workspace.app.note_store.create("sample", f"Pilot log\n\n{text}")
    picker = workspace.open()
    picker.search.set_text("STRASSE")
    until(lambda: not picker._scanning and len(picker.model) == 1)
    assert picker.model[0][2] == text
    row = picker.model.get_iter_first()
    cell = Gtk.CellRendererText()
    for layout in (2, 0):
        picker._result_cell(None, cell, picker.model, row, layout)
        assert text in cell.props.text
        assert cell.props.attributes is not None
    picker._toggle("0")
    selected, = picker._selected.values()
    assert selected.line == text
    assert selected.source.body[selected.start:selected.end] == "Straße"


def test_compact_results_keep_the_expanded_selection_and_passage_checks(workspace):
    from gi.repository import Gtk

    workspace.app.note_store.create("layout", "Layout notes\n\nFirst pilot check\nSecond pilot check")
    picker = workspace.open()
    picker.search.set_text("pilot")
    until(lambda: not picker._scanning and len(picker.model) == 1)
    group = Gtk.TreePath.new_from_indices([0])
    passage = Gtk.TreePath.new_from_indices([0, 1])
    picker.tree.expand_row(group, False)
    until(lambda: picker.model.iter_n_children(picker.model.get_iter(group)) == 2)
    picker.tree.set_cursor(passage)

    picker.resize(400, 500)
    until(lambda: picker.get_size()[0] == 400 and picker._compact_column.get_visible())
    assert picker.tree.row_expanded(group)
    assert picker.tree.get_cursor()[0].to_string() == passage.to_string()
    picker._compact_column.get_cells()[0].emit("toggled", passage.to_string())
    assert picker.model[passage][5]
    assert picker.save_excerpts.get_visible()

    picker.resize(820, 500)
    until(lambda: picker.get_size()[0] == 820 and not picker._compact_column.get_visible())
    assert picker.tree.row_expanded(group) and picker.model[passage][5]


def test_unicode_passage_keyboard_and_excluded_sources(workspace):
    from gi.repository import Gdk
    w = workspace
    live = w.add_tab("Summary\n  Straße [bracket]")
    w.add_tab("clipboard secret").clipboard_mode = True
    w.add_tab("project secret").clipboard_project = True
    picker = w.open()
    until(lambda: len(picker.model) == 1)
    assert picker.search.get_accessible().get_name() == "Find notes"
    assert picker.get_focus() is picker.search
    picker.search.set_text("STRASSE")
    until(lambda: len(picker.model) == 1)
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    bounds = live.source_buffer.get_selection_bounds()
    assert live.source_buffer.get_text(*bounds, True) == "Straße"
    assert live.line == 2
    picker = w.open()
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = Gdk.KEY_Escape
    picker.emit("key-press-event", event)
    assert not picker.get_visible()


def test_revalidate_changed_external_file_and_missing_draft(workspace):
    w = workspace
    path = w.root / "passage.txt"
    path.write_text("first\nneedle")
    picker = w.open()
    picker.search.set_text("needle")
    until(lambda: len(picker.model) == 1)
    path.write_text("preface\nnew title\n  Needle")
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    opened, = w.tabs
    assert opened.line == 3
    assert opened.source_buffer.get_text(*opened.source_buffer.get_selection_bounds(), True) == "Needle"
    draft = w.add_tab("unsaved draft")
    picker = w.open()
    picker.search.set_text("unsaved")
    until(lambda: len(picker.model) == 1)
    w.tabs.remove(draft)
    picker.search.emit("activate")
    until(lambda: len(picker.model) == 0)
    assert picker.search.get_text() == "unsaved" and picker.get_visible()


def test_mixed_100_sources_warm_typing_and_cold_scan(workspace):
    w = workspace
    for n in range(34):
        w.app.note_store.create(f"note-{n}", f"Duplicate\nmarker {n}")
    for n in range(33):
        (w.root / f"{n}.md").write_text(f"Duplicate\nÉté Straße\nmarker {n}")
        w.add_tab(f"Duplicate\nopen marker {n}")
    dirty = w.add_tab("edited marker source", w.root / "0.md")
    dirty.dirty = True
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in w.root.iterdir()}
    start = time.perf_counter()
    picker = w.open()
    until(lambda: len(picker.model) == 100)
    cold_ms = 1000 * (time.perf_counter() - start)
    assert len({row[0].source.key for row in picker.model}) == 100
    picker.search.set_text("ÉTÉ")
    until(lambda: len(picker.model) == 32)
    assert all(row[0].line_number == 2 for row in picker.model)
    reads = [tab.reads for tab in w.tabs]
    latencies = []
    for n in range(25):
        query = f"marker {n}"
        start = time.perf_counter()
        picker.search.set_text(query)
        until(lambda: len(picker.model) > 0)
        latencies.append(1000 * (time.perf_counter() - start))
        assert query in picker.model[0][0].line
    warm_p95 = quantiles(latencies, n=100, method="inclusive")[94]
    print(f"100 sources: cold {cold_ms:.1f} ms, warm first result p95 {warm_p95:.1f} ms")
    assert reads == [tab.reads for tab in w.tabs]
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in w.root.iterdir()}


def test_folder_removal_discards_old_scans_and_preserves_overlapping_root(workspace, monkeypatch):
    import mdviewer.notes_picker as module

    w = workspace
    child = w.root / "child"
    child.mkdir()
    w.app.note_store.add_root(child)
    (child / "keep.md").write_text("query stays")
    (w.root / "remove.md").write_text("query disappears")
    picker = w.open()
    picker.search.set_text("query")
    until(lambda: len(picker.model) == 2)
    original = module.scan_folders
    started = threading.Event()
    release = threading.Event()

    def blocked(roots, cancelled):
        result = original(roots)
        if not started.is_set():
            started.set()
            assert release.wait(5)
        return result

    monkeypatch.setattr(module, "scan_folders", blocked)
    try:
        picker.refresh()
        until(started.is_set)
        picker.roots.set_active(0)
        picker.remove.clicked()
        assert not len(picker.model)
        assert not any(s.root for s in picker._stored)
    finally:
        release.set()
    until(lambda: not picker._scanning and len(picker.model) == 1)
    assert picker.search.get_text() == "query"
    match = picker.model[0][0]
    assert match.source.key == ("file", str(child / "keep.md"))
    assert (w.root / "remove.md").read_text() == "query disappears"


def test_keyboard_arrows_and_obsolete_query_delivery(workspace, monkeypatch):
    from gi.repository import Gdk
    import mdviewer.notes_picker as module

    w = workspace
    for title in ("first", "second"):
        (w.root / f"{title}.md").write_text(f"{title}\nmarker")
    picker = w.open()
    until(lambda: len(picker.model) == 2)
    original = module.find_matches
    started = threading.Event()
    release = threading.Event()

    def delayed(sources, query, cancelled):
        if query == "first":
            started.set()
            assert release.wait(5)
        return original(sources, query)

    monkeypatch.setattr(module, "find_matches", delayed)
    try:
        picker.search.set_text("first")
        until(started.is_set)
        picker.search.set_text("se")
        picker.search.set_text("second")
    finally:
        release.set()
    until(lambda: len(picker.model) == 1)
    assert picker.model[0][0].source.title == "second.md"
    picker.search.set_text("marker")
    until(lambda: len(picker.model) == 2)
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = Gdk.KEY_Down
    picker.search.emit("key-press-event", event)
    expected = picker.model[1][0].source.key[1]
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    assert w.tabs[-1].current_file == expected


def test_removed_file_and_updated_inbox_shadow(workspace):
    w = workspace
    path = w.root / "only.md"
    path.write_text("file phrase")
    w.app.note_store.create("n", "old title\nold phrase")
    live = w.add_tab("new title\nnew phrase")
    live.note_binding = SimpleNamespace(note_id="n", note=w.app.note_store.get("n"))
    live.display_name = "old title"
    live.dirty = True
    picker = w.open()
    until(lambda: len(picker.model) == 2)
    picker.search.set_text("old")
    until(lambda: picker.status.get_text().startswith("0 results"))
    picker.search.set_text("file phrase")
    until(lambda: len(picker.model) == 1)
    path.unlink()
    picker.search.emit("activate")
    until(lambda: picker.status.get_text().startswith("0 results"))
    assert picker.get_visible() and picker.search.get_text() == "file phrase"
    picker.destroy()

    picker = w.open(inbox_only=True)
    until(lambda: len(picker.model) == 1)
    assert picker.model[0][1] == "new title"
    assert picker.model[0][2] == "new phrase"
    assert picker.model[0][3] == "Inbox"
    picker.search.set_text("new phrase")
    until(lambda: len(picker.model) == 1)
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    assert live.line == 2


def test_long_lines_display_the_matching_passage(workspace):
    w = workspace
    (w.root / "long.md").write_text("x" * 10000 + " needle " + "y" * 10000)
    picker = w.open()
    picker.search.set_text("needle")
    until(lambda: len(picker.model) == 1)
    assert "needle" in picker.model[0][2] and len(picker.model[0][2]) < 200
    assert len(picker.model[0][0].line) == 20008


def test_open_passage_selects_in_real_studio_tab(tmp_path, monkeypatch):
    # Exercise the same process boundary as a normal Studio launch. Clipboard
    # service lifecycle tests in this suite register a different GTK application.
    for variable in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(variable, str(tmp_path / variable))
    subprocess.run([sys.executable, str(Path(__file__).resolve())], check=True, timeout=20,
                   env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])})


def _studio_passage():
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.notes_picker import NotesPicker
    from test_gui_smoke import _run_app_scenario

    app = MarkdownViewerApp(application_id=None)
    note = app.note_store.create("selection", "# Field notes\n  violet quartz")

    def select_passage(app):
        app.action_find_notes()
        picker = next(w for w in Gtk.Window.list_toplevels()
                      if isinstance(w, NotesPicker) and w.get_visible())
        picker.search.set_text("violet quartz")
        until(lambda: len(picker.model) == 1)
        picker.search.emit("activate")
        until(lambda: not picker.get_visible())
        opened = app.get_active_tab()
        assert opened.note_binding.note_id == note.id
        assert opened.view_mode == "edit"
        start, end = opened.source_buffer.get_selection_bounds()
        assert start.get_line() == 1 and start.get_line_offset() == 2
        assert opened.source_buffer.get_text(start, end, True) == "violet quartz"

    _run_app_scenario(app, select_passage)


def test_duplicate_live_file_tabs_activate_the_tab_that_matched(workspace):
    w = workspace
    path = w.root / "same.md"
    path.write_text("disk content")
    w.add_tab("first tab", path)
    matching = w.add_tab("second tab", path)
    picker = w.open()
    picker.search.set_text("second")
    until(lambda: len(picker.model) == 1)
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    assert matching.source_buffer.get_text(*matching.source_buffer.get_selection_bounds(), True) == "second"


def test_recording_after_save_exposes_only_explicitly_saved_text(workspace):
    w = workspace
    path = w.root / "recording.md"
    path.write_text("saved phrase")
    tab = w.add_tab("saved phrase\nprivate new clip", path)
    tab.clipboard_project = tab.dirty = True
    picker = w.open()
    until(lambda: len(picker.model) == 1 and not picker._scanning)
    assert picker.model[0][0].source.body == "saved phrase"
    picker.search.set_text("private")
    until(lambda: picker.status.get_text().startswith("0 results"))


def test_restored_tab_with_an_alias_shadows_its_resolved_file(workspace, tmp_path):
    w = workspace
    document = w.root / "note.md"
    document.write_text("only on disk")
    alias = tmp_path / "link.md"
    alias.symlink_to(document)
    tab = w.add_tab("restored edits", alias)
    tab.dirty = True
    picker = w.open()
    until(lambda: not picker._scanning and picker.status.get_text().startswith(("1 result", "2 results")))
    assert len(picker.model) == 1
    assert picker.model[0][0].source.key == ("file", str(document))
    picker.search.set_text("restored")
    until(lambda: len(picker.model) == 1)
    picker.search.emit("activate")
    until(lambda: not picker.get_visible())
    assert tab.source_buffer.get_text(*tab.source_buffer.get_selection_bounds(), True) == "restored"


def visible_dialog(picker):
    from gi.repository import Gtk
    return next(win for win in Gtk.Window.list_toplevels()
                if isinstance(win, Gtk.Dialog) and win.get_visible() and win.get_transient_for() is picker)


def test_new_project_move_dialog_filter_and_reopen(workspace):
    from gi.repository import Gtk

    w = workspace
    note = w.app.note_store.create("sample", "apple note")
    w.app.note_store.create("other", "pear note")
    (w.root / "unrelated.md").write_text("file")
    w.add_tab("ordinary draft")
    picker = w.open()
    until(lambda: len(picker.model) == 4)
    picker.new_project.clicked()
    dialog = visible_dialog(picker)
    entry = next(child for child in dialog.get_content_area().get_children() if isinstance(child, Gtk.Entry))
    entry.set_text("   ")
    assert not dialog.get_widget_for_response(Gtk.ResponseType.OK).get_sensitive()
    entry.set_text("Field notes")
    dialog.response(Gtk.ResponseType.OK)
    until(lambda: len(w.app.note_store.list_projects()) == 1)
    project, = w.app.note_store.list_projects()
    picker.search.set_text("apple")
    until(lambda: len(picker.model) == 1 and picker.move_project.get_sensitive())
    assert picker.move_project.get_parent() is picker.menu.items
    assert picker.new_project.get_parent() is picker.menu.items
    picker.move_project.clicked()
    dialog = visible_dialog(picker)
    assert [window for window in Gtk.Window.list_toplevels()
            if isinstance(window, Gtk.Dialog) and window.get_transient_for() is picker] == [dialog]
    combo = next(child for child in dialog.get_content_area().get_children()
                 if isinstance(child, Gtk.ComboBoxText))
    assert combo.set_active_id(project.id)
    dialog.response(Gtk.ResponseType.OK)
    until(lambda: len(picker.model) == 1 and picker.model[0][3] == "Field notes")
    picker.destroy()
    picker = w.open()
    until(lambda: len(picker.model) == 4)
    assert picker.project_filter.set_active_id(project.id)
    until(lambda: len(picker.model) == 1)
    assert picker.model[0][0].source.key == ("inbox", note.id)
    picker.project_filter.set_active_id("inbox")
    until(lambda: len(picker.model) == 1)
    assert picker.model[0][0].source.key == ("inbox", "other")
    assert w.app.note_store.get(note.id).body == note.body


def test_move_flushes_open_note_and_retains_editor_on_conflict(workspace):
    from mdviewer.note_binding import NoteBinding

    w = workspace
    store = w.app.note_store
    project = store.create_project("Survey")
    note = store.create("item", "stale text")
    tab = w.add_tab("local edit")
    binding = tab.note_binding = NoteBinding(store, note)
    binding.edit(tab.get_text())
    tab.dirty = True
    picker = w.open(inbox_only=True)
    until(lambda: len(picker.model) == 1 and picker.model[0][0].source.revision == 1)
    source = picker.model[0][0].source
    picker._move_note(source, project.id)
    until(lambda: len(picker.model) == 1 and picker.model[0][3] == "Survey")
    moved = store.get(note.id)
    assert moved.body == "local edit" and moved.project_id == project.id
    assert binding.revision == moved.revision
    binding.edit("unsaved second edit")
    tab.source_buffer.set_text(binding.body)
    newer = store.update(note.id, moved.revision, "other process")
    picker._move_note(picker.model[0][0].source, None)
    assert store.get(note.id) == newer
    assert tab.get_text() == "unsaved second edit" and picker.get_visible()
    assert "save" in picker.status.get_text().lower()
    binding.discard()


def test_external_move_does_not_reassign_folders_or_lose_live_shadow(workspace):
    from mdviewer.note_binding import NoteBinding
    w = workspace
    store = w.app.note_store
    p = store.create_project("Source")
    q = store.create_project("Destination")
    note = store.create("shadow", "database token")
    note = store.move_to_project(note.id, note.revision, p.id)
    tab = w.add_tab("live token")
    tab.note_binding = NoteBinding(store, note)
    tab.dirty = True
    picker = w.open()
    until(lambda: len(picker.model) == 1 and picker.model[0][3] == "Source")
    store.move_to_project(note.id, note.revision, q.id)
    picker.refresh()
    until(lambda: len(picker.model) == 1 and picker.model[0][3] == "Destination")
    picker.project_filter.set_active_id(q.id)
    picker.search.set_text("database")
    until(lambda: picker.status.get_text().startswith("0 results"))
    picker.search.set_text("live")
    until(lambda: len(picker.model) == 1)
    assert picker.model[0][0].source.body == "live token"
    tab.note_binding.discard()


def test_stale_closed_note_move_respects_displayed_revision(workspace):
    w = workspace
    store = w.app.note_store
    project = store.create_project("Letters")
    original = store.create("closed", "original")
    picker = w.open(inbox_only=True)
    until(lambda: len(picker.model) == 1)
    source = picker.model[0][0].source
    newer = store.update(original.id, original.revision, "edited elsewhere")
    picker._move_note(source, project.id)
    assert store.get(original.id) == newer
    assert "Could not move" in picker.status.get_text()


def press(widget, key, control=False):
    from gi.repository import Gdk
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = key
    event.state = Gdk.ModifierType.CONTROL_MASK if control else 0
    return widget.emit("key-press-event", event)


def test_expand_with_keyboard_jump_to_third_live_passage_and_open_parent(workspace):
    from gi.repository import Gdk

    live = workspace.add_tab("Log\nStraße\ntwo STRASSE\n   Straße means street.")
    for child in (False, True):
        picker = workspace.open()
        picker.search.set_text("STRASSE")
        picker.search.set_position(-1)
        until(lambda: not picker._scanning and len(picker.model) == 1)
        assert picker.model[0][2].startswith("3 matches")
        if child:
            assert press(picker.search, Gdk.KEY_Right)
            until(lambda: picker.model.iter_n_children(picker.model[0].iter) == 3)
            assert picker.model[(0, 2)][1] == "Line 4"
            picker.tree.set_cursor((0, 2))
            assert press(picker.tree, Gdk.KEY_Return)
        else:
            picker.search.emit("activate")
        until(lambda: not picker.get_visible())
        assert live.line == (4 if child else 2)
        assert live.source_buffer.get_text(*live.source_buffer.get_selection_bounds(), True) == "Straße"


def test_save_checked_live_inbox_and_folder_passages_together(workspace):
    from uuid import uuid4
    from gi.repository import Gdk

    w = workspace
    note = w.app.note_store.create(str(uuid4()), "# Review\nrollback outside")
    path = w.root / "file.md"
    path.write_text("intro\nrollback from file")
    live = w.add_tab("Draft\nrollback once\nrollback twice\nrollback from edits", w.root / "dirty.md")
    live.dirty = True
    opened = []
    w.app.open_note = opened.append
    picker = w.open()
    picker.search.set_text("rollback")
    until(lambda: not picker._scanning and len(picker.model) == 3)
    indices = {row[1]: i for i, row in enumerate(picker.model)}
    index = indices["dirty.md"]
    picker.tree.expand_row(picker.model[index].path, False)
    until(lambda: picker.model.iter_n_children(picker.model[index].iter) == 3)
    picker.tree.set_cursor((index, 2))
    assert press(picker.tree, Gdk.KEY_space)
    assert picker.save_excerpts.get_visible()
    picker.toggle.emit("toggled", str(indices["Review"]))
    picker.toggle.emit("toggled", str(indices["file.md"]))
    assert picker.status.get_text().startswith("3 selected")
    assert press(picker.tree, Gdk.KEY_Return, control=True)
    picker.save_excerpts.clicked()  # prevent duplicate writes
    until(lambda: bool(opened))
    assert not picker.get_visible()
    saved, = opened
    body = w.app.note_store.get(saved).body
    assert body.index("rollback from edits") < body.index("rollback outside") < body.index("rollback from file")
    assert note.id in body and "(unsaved)" in body
    assert f"{path.as_uri()}#L2" in body and "line 4" in body
    assert "rollback once" not in body and len(w.app.note_store.list_recent()) == 2


@pytest.mark.parametrize("kind", ["file", "inbox", "live"])
def test_changed_source_blocks_the_entire_selection(workspace, kind):
    from uuid import uuid4

    w = workspace
    w.add_tab("one match")
    if kind == "file":
        path = w.root / "note.md"
        path.write_text("another match")
    elif kind == "inbox":
        note = w.app.note_store.create(str(uuid4()), "another match")
    else:
        live = w.add_tab("another match")
    picker = w.open()
    picker.search.set_text("match")
    until(lambda: not picker._scanning and len(picker.model) == 2)
    picker.toggle.emit("toggled", "0")
    picker.toggle.emit("toggled", "1")
    if kind == "file":
        path.write_text("unrelated match")
    elif kind == "inbox":
        w.app.note_store.delete(note.id, note.revision)
    else:
        live.source_buffer.set_text("unrelated match")
        live.edit_generation += 1
    picker.save_excerpts.clicked()
    until(lambda: not picker._saving)
    assert picker.get_sensitive() and picker.get_visible()
    assert "Refresh" in picker.status.get_text()
    assert not w.app.note_store.list_recent()


def test_dense_matches_are_loaded_in_pages_and_can_be_opened(workspace):
    from mdviewer.notes_picker import PAGE_SIZE

    w = workspace
    path = w.root / "many.md"
    path.write_text("match\n" * PAGE_SIZE + "final match")
    picker = w.open()
    picker.search.set_text("match")
    until(lambda: not picker._scanning and len(picker.model) == 1)
    parent = picker.model[0].iter
    assert picker.model.iter_n_children(parent) == 1
    picker.tree.expand_row(picker.model[0].path, False)
    until(lambda: picker.model.iter_n_children(parent) == PAGE_SIZE + 1)
    more = (0, PAGE_SIZE)
    assert "more" in picker.model[more][2]
    picker.tree.row_activated(picker.model[more].path, picker.tree.get_column(1))
    until(lambda: picker.model[more][2] == "final match")
    picker.tree.row_activated(picker.model[more].path, picker.tree.get_column(1))
    until(lambda: not picker.get_visible())
    assert w.tabs[-1].line == PAGE_SIZE + 1


def test_explicit_passage_rechecks_changed_file_and_uses_editor_newlines(workspace):
    w = workspace
    path = w.root / "windows.md"
    path.write_bytes(b"one hit\r\ntwo hits\r\nthird hit")
    picker = w.open()
    picker.search.set_text("hit")
    until(lambda: not picker._scanning and len(picker.model) == 1)
    picker.tree.expand_row(picker.model[0].path, False)
    until(lambda: picker.model.iter_n_children(picker.model[0].iter) == 3)
    path.write_bytes(b"first hit\r\nnew hit")
    picker.tree.row_activated(picker.model[(0, 2)].path, picker.tree.get_column(1))
    until(lambda: len(picker.model) and picker.model[0][0].count == 2)
    assert not w.tabs
    picker.tree.expand_row(picker.model[0].path, False)
    until(lambda: picker.model.iter_n_children(picker.model[0].iter) == 2)
    picker.tree.row_activated(picker.model[(0, 1)].path, picker.tree.get_column(1))
    until(lambda: not picker.get_visible())
    tab, = w.tabs
    assert tab.line == 2
    assert tab.source_buffer.get_text(*tab.source_buffer.get_selection_bounds(), True) == "hit"


def test_folder_scan_finishing_keeps_checked_passages_until_query_changes(workspace, monkeypatch):
    import mdviewer.notes_picker as module

    started = threading.Event()
    release = threading.Event()

    def scan(*_):
        started.set()
        assert release.wait(5)
        return [], 0

    monkeypatch.setattr(module, "scan_folders", scan)
    workspace.add_tab("Draft\nfirst hit\nsecond hit")
    picker = workspace.open()
    picker.search.set_text("hit")
    try:
        until(started.is_set)
        until(lambda: len(picker.model) and picker._scanning and picker.roots.get_visible())
        picker.tree.expand_row(picker.model[0].path, False)
        until(lambda: picker.model.iter_n_children(picker.model[0].iter) == 2)
        picker.toggle.emit("toggled", "0:1")
    finally:
        release.set()
    until(lambda: not picker._scanning and len(picker.model)
          and picker.model.iter_n_children(picker.model[0].iter) == 2)
    assert picker.model[(0, 1)][5] and picker.save_excerpts.get_visible()
    picker.search.set_text("new query")
    until(lambda: picker.status.get_text().startswith("0 results"))
    assert not picker._selected and not picker.save_excerpts.get_visible()


if __name__ == "__main__":
    _studio_passage()
