"""GTK clipboard project picker tests on a disposable display."""

from __future__ import annotations

import os
import time
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("MARKVEIL_TEST_X11") != "1",
    reason="requires an isolated GTK display",
)


@pytest.fixture(scope="module")
def picker_application():
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("Atk", "1.0")
    from gi.repository import Gio, Gtk

    from mdviewer.history import History, HistoryLimits
    assert Gtk.init_check([])[0]

    class Application(Gtk.Application):
        # Keep the picker fixture from exporting menus on the history integration test's bus.
        def do_dbus_register(self, _connection, _object_path):
            return True

        def do_dbus_unregister(self, _connection, _object_path):
            pass

        def reset(self):
            self.history = History(HistoryLimits())
            self.preferences = SimpleNamespace(enabled=False, mirror_project_clips=False)
            self.projects = {}
            self.active_project = None
            self.capture = None
            self.capture_error = ""
            self.capture_available = True
            self.paused = False
            self.all_paused = False
            self.disable_pending = False
            self.lock_known = True
            self.locked = False
            self.observing = False
            self.status = ""
            self.actions = []

        def capture_current(self):
            self.actions.append("capture")

        def toggle_pause(self):
            self.paused = not self.paused

        def set_all_paused(self, value):
            self.all_paused = value

        def retry(self):
            pass

        def create_project(self, title):
            self.projects[title] = SimpleNamespace(title=title, ready=False, owner=None)
            return True

        def project_action(self, token, action, *, timestamp=0):
            self.actions.append((token, action, timestamp))

        def set_project_mirroring(self, enabled):
            self.preferences.mirror_project_clips = enabled
            return True

    app = Application(application_id="dev.abby.markveil.picker.test", flags=Gio.ApplicationFlags.NON_UNIQUE)
    assert app.register(None)
    yield app, Gtk
    app.connect("activate", lambda _app: None)
    assert app.run([]) == 0


@pytest.fixture
def project_picker(tmp_path, monkeypatch, picker_application):
    from mdviewer.history_picker import Picker

    app, Gtk = picker_application
    app.reset()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    picker = Picker(app)
    picker.show_all()
    picker.present()
    picker.refresh()
    picker.focus_search()
    yield app, picker, Gtk
    picker.destroy()


@pytest.fixture
def large_text(picker_application):
    _app, Gtk = picker_application
    settings = Gtk.Settings.get_default()
    original_dpi = settings.get_property("gtk-xft-dpi")
    settings.set_property("gtk-xft-dpi", 144 * 1024)
    try:
        yield
    finally:
        settings.set_property("gtk-xft-dpi", original_dpi)


def descendants(widget):
    yield widget
    if hasattr(widget, "get_children"):
        for child in widget.get_children():
            yield from descendants(child)


def accessible(widget, name, widget_type=None):
    return next((child for child in descendants(widget)
                 if (widget_type is None or isinstance(child, widget_type))
                 and child.get_accessible().get_name() == name), None)


def test_picker_and_launcher_share_a_distinct_history_icon(project_picker):
    from pathlib import Path

    from gi.repository import GdkPixbuf, GLib

    _, picker, _ = project_picker
    root = Path(__file__).resolve().parents[1]
    entry = GLib.KeyFile()
    entry.load_from_file(str(root / "dev.abby.markveil.history.desktop"), GLib.KeyFileFlags.NONE)
    icon = entry.get_string("Desktop Entry", "Icon")
    assert picker.get_icon_name() == icon == "markveil-history"
    for suffix, size in ((".svg", 256), ("-48.png", 48), ("-128.png", 128), ("-256.png", 256)):
        bitmap = GdkPixbuf.Pixbuf.new_from_file(str(root / "assets/icons" / (icon + suffix)))
        assert (bitmap.get_width(), bitmap.get_height()) == (size, size)
        assert bitmap.get_has_alpha()


def test_open_capture_windows_follow_saved_and_system_themes(project_picker, tmp_path, monkeypatch):
    from mdviewer.config import AppConfig, save_config
    from mdviewer.notes_store import NoteStore
    from mdviewer.quick_note import QuickNoteWindow

    app, picker, Gtk = project_picker
    note = QuickNoteWindow(app, NoteStore(tmp_path / "capture.db"))
    note.show_all()
    windows = (picker, note)

    def wait_for(theme):
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            if all(window._appearance.theme_id == theme for window in windows):
                return
            time.sleep(0.01)
        assert [w._appearance.theme_id for w in windows] == [theme, theme]

    try:
        # Each save atomically replaces the file, including the very first save.
        for theme in ("kanagawa", "folio", "nord"):
            save_config(AppConfig(theme=theme))
            wait_for(theme)
        monkeypatch.setattr("mdviewer.gtk_styles.detect_system_dark", lambda: True)
        save_config(AppConfig(theme="auto"))
        wait_for("tokyo-night")
        monkeypatch.setattr("mdviewer.gtk_styles.detect_system_dark", lambda: False)
        Gtk.Settings.get_default().notify("gtk-theme-name")
        wait_for("folio")
    finally:
        note.destroy()


def test_history_search_shows_matching_text_even_when_results_do_not_change(project_picker):
    app, picker, _gtk = project_picker
    original = "First line\nSecond <idea>\n" + "x" * 240 + "\nStraße\u202e"
    app.history.add(original)
    picker.refresh()
    for query, excerpt in (("idea", "Second &lt;idea&gt;"), ("STRASSE", "Straße\\u202e"), ("", "First line")):
        picker.search.set_text(query)
        picker.refresh()
        assert excerpt in picker.rows[0][0]
        assert picker._selected().text == original


def test_clip_type_filter_switches_in_one_click_and_keeps_hidden_selections(project_picker):
    from test_control_interactions import _click, _toggle_twice

    app, picker, _ = project_picker
    link = app.history.add("https://example.org/sample")
    code = app.history.add("SELECT sample FROM draft")
    app.history.add("Unrelated text")
    picker.search.set_text("sample")
    picker.refresh()
    picker.move(30, 30)
    menu = picker.filter_menu
    assert menu.items[""][1].get_text() == "2"
    assert not menu.items["Text"][0].get_sensitive()
    _toggle_twice(menu)
    _click(menu)
    _click(picker.menu_button)
    assert picker.menu.get_mapped() and not menu.panel.get_mapped()
    assert menu.get_has_tooltip() and not picker.menu_button.get_has_tooltip()
    _click(picker.menu_button)
    assert not picker.menu.get_mapped()
    assert picker.menu_button.get_tooltip_text() == "Clipboard actions"
    _click(menu)
    _click(menu.items["Code"][0])
    assert not menu.get_active() and [row[2] for row in picker.rows] == [code]
    assert "Code" in menu.get_tooltip_text()
    picker._select_clips()
    batch = picker._batch
    try:
        assert [row[1] for row in batch.rows] == [code]
        batch._toggle(0)
        batch.filter_menu.items["Link"][0].clicked()
        assert [row[1] for row in batch.rows] == [link] and batch.selected == {code}
        batch._toggle(0)
        batch.filter_menu.items[""][0].clicked()
        assert len(batch.rows) == 2 and all(row[2] for row in batch.rows)
    finally:
        batch.destroy()
    picker.clear_type.clicked()
    assert len(picker.rows) == 2 and picker.search.get_text() == "sample"


def test_clip_preview_pages_only_matching_originals_and_scrolls_to_the_first_hit(project_picker, monkeypatch):
    from gi.repository import Gdk
    from test_gui_smoke import _wait_for

    app, picker, _ = project_picker
    app.history.add("Will not be included")
    table = app.history.add("Name\tDescription\tLength\nEast\tStraße\t10")
    long_note = app.history.add("Line\n" * 100 + "<b>Straße</b>  \t👋")
    restored = []
    monkeypatch.setattr(app, "restore", restored.append, raising=False)
    picker.search.set_text("strasse")
    picker.refresh()
    picker._preview_selected()
    preview = picker.preview
    buffer = preview.text.get_buffer()
    assert buffer.props.text == long_note.text and preview.position.get_text() == "1 of 2"
    assert buffer.get_iter_at_offset(long_note.text.index("ß")).has_tag(preview._match)
    def hit_visible():
        rect = preview.text.get_visible_rect()
        hit = preview.text.get_iter_location(buffer.get_iter_at_offset(long_note.text.index("ß")))
        return hit.y > 100 and rect.y <= hit.y <= rect.y + rect.height

    _wait_for(hit_visible, "long clip match was below the fold")
    preview.next.clicked()
    assert buffer.props.text == table.text and not preview.next.get_sensitive()
    assert buffer.get_start_iter().has_tag(preview._table)
    assert preview.position.get_text() == "2 of 2" and restored == []
    key = SimpleNamespace(keyval=Gdk.KEY_Left, state=Gdk.ModifierType.MOD1_MASK)
    assert picker._window_key(None, key)
    assert buffer.props.text == long_note.text and not preview.previous.get_sensitive()
    assert restored == []
    picker._restore_selected()
    assert restored == [long_note]
    app.history.clear()
    picker.refresh()
    assert not buffer.props.text and not picker._preview_entry and not len(picker.rows)


def test_live_clip_preserves_reader_selection_during_capture_then_purges_on_disconnect(project_picker):
    from mdviewer.live_clipboard import ClipboardPage

    app, _, Gtk = project_picker
    window = Gtk.Window()
    page = ClipboardPage(SimpleNamespace(get_dbus_connection=app.get_dbus_connection,
                                         config=SimpleNamespace(clipboard_list_width=0)))
    window.add(page)
    try:
        clip = page.app.history.add("Clip 1\n\nLonger original.")
        page.app.history.add("Clip 2")
        page.refresh()
        page.results.set_cursor(1)
        buffer = page.detail_text.get_buffer()
        buffer.select_range(buffer.get_start_iter(), buffer.get_iter_at_offset(4))
        page.app.history.add("Clip 3")
        page.refresh()
        assert page._selected() is clip and buffer.get_has_selection()
        page.search.set_text("CLIP")
        page.refresh()
        assert buffer.get_start_iter().has_tag(page.detail._match)
        page._preview_selected()
        page.app._offline("Disconnected")
        assert not buffer.props.text and not page.preview_text.get_buffer().props.text
        assert page._selected() is None and page._preview_entry is None and not len(page.rows)
    finally:
        window.destroy()


def test_typed_clip_details_preserve_the_original_text_and_escape_markup(project_picker, monkeypatch):
    from mdviewer.clip_views import clip_kind, clip_row

    app, picker, Gtk = project_picker
    cases = [
        ("https://example.org/notes?one&two", "Link"),
        ("SELECT name FROM sample", "Code"),
        ("## Notes", "Markdown"),
        ("- Red\n- Green", "List"),
        ("a\tb\n1\t2", "Table"),
        ("Plain text", "Text"),
        ("Résumé <b> & draft\n\nKeep  this\tspacing.\n", "Note"),
    ]
    restored = []
    monkeypatch.setattr(app, "restore", restored.append, raising=False)
    for text, kind in cases:
        entry = app.history.add(text)
        assert clip_kind(entry) == kind
        markup, icon = clip_row(entry, "")
        assert icon == f"markveil-clip-{kind.lower()}-symbolic"
        if kind == "Note":
            assert "Résumé &lt;b&gt; &amp; draft" in markup
            assert "Note  ·  3 lines" in markup
        picker.refresh()
        picker.results.set_cursor(0)
        picker.preview_action.clicked()
        preview = picker.preview
        assert preview.title.get_text() == kind
        assert preview.text.get_monospace() == (kind in ("Markdown", "Code", "Table"))
        buffer = preview.text.get_buffer()
        assert buffer.props.text == text
        assert buffer.get_start_iter().has_tag(preview._title_tag) == (kind == "Note")
        assert f"{len(text)} characters" in preview.metadata.get_text()
        assert f"{len(text.encode())} B" in preview.metadata.get_text()
        accessible(preview, "Copy clip", Gtk.Button).clicked()
        assert restored[-1] is entry
        picker._close_preview()
        assert not buffer.props.text and not preview.metadata.get_text()


def test_add_project_requires_a_name_and_counts_pending_projects(project_picker):
    from mdviewer.history_picker import Picker

    app, picker, Gtk = project_picker
    add = accessible(picker.get_titlebar(), "New clipboard project")
    assert add is not None and add.get_sensitive()
    assert not picker.project_list.get_visible()
    assert picker.get_focus() is picker.search
    add.clicked()
    dialog = next(window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, Gtk.Dialog) and window.get_transient_for() is picker)
    name = accessible(dialog, "Project name", Gtk.Entry)
    assert dialog.get_focus() is name
    confirm = dialog.get_widget_for_response(Gtk.ResponseType.OK)
    assert not confirm.get_sensitive()
    name.set_text("   ")
    assert not confirm.get_sensitive()
    name.set_text("  Research notes  ")
    assert confirm.get_sensitive()
    confirm.clicked()
    assert list(app.projects) == ["Research notes"]
    assert not picker.get_visible()

    for number in range(3):
        app.create_project(f"Project {number}")
    picker = Picker(app)
    picker.show_all()
    picker.refresh()
    picker.focus_search()
    add = accessible(picker.get_titlebar(), "New clipboard project")
    assert not add.get_sensitive()
    assert len(picker.project_list.get_children()) == 5  # heading and four actual rows
    assert picker.get_focus() is picker.search
    assert picker.list_area.get_preferred_height()[0] >= 90
    picker.destroy()


def test_project_rows_expose_named_actions_and_preserve_keyboard_focus(project_picker, monkeypatch):
    app, picker, Gtk = project_picker
    monkeypatch.setattr(Gtk, "get_current_event_time", lambda: 1240)
    app.create_project("Field notes")
    project = app.projects["Field notes"]
    picker.refresh()
    assert picker.project_list.get_visible()
    assert accessible(picker.project_list, "Starting…") is not None
    assert not accessible(picker.project_list, "Open Field notes in Markveil").get_sensitive()
    assert accessible(picker.project_list, "Close project Field notes").get_sensitive()

    project.owner = ":1.10"
    project.ready = True
    picker.refresh()
    toggle = accessible(picker.project_list, "Resume recording for Field notes")
    assert toggle is not None
    assert picker.project_list.child_focus(Gtk.DirectionType.TAB_FORWARD)
    assert picker.get_focus() is toggle
    toggle.clicked()
    assert app.actions[-1] == ("Field notes", "toggle", 0)

    app.active_project = "Field notes"
    app.observing = True
    picker.refresh()
    assert accessible(picker.project_list, "Recording") is not None
    assert accessible(picker.project_list, "Pause recording for Field notes") is toggle
    assert toggle.get_style_context().has_class("recording-stop")
    assert toggle.get_image().get_icon_name()[0] == "media-playback-stop-symbolic"
    assert picker.get_focus() is toggle
    app.active_project = None
    picker.refresh()
    assert not toggle.get_style_context().has_class("recording-stop")
    assert toggle.get_image().get_icon_name()[0] == "media-playback-start-symbolic"
    for name, action, timestamp in (
        ("Open Field notes in Markveil", "open", 1240), ("Close project Field notes", "close", 0),
    ):
        accessible(picker.project_list, name).clicked()
        assert app.actions[-1] == ("Field notes", action, timestamp)


def test_project_controls_distinguish_temporary_recording_from_history(project_picker):
    app, picker, _ = project_picker
    assert picker.enable.get_child().get_text() == "Enable capture…"
    assert picker.notice.get_text() == "Capture is off."
    app.create_project("Field notes")
    app.projects["Field notes"].owner = ":1.10"
    app.projects["Field notes"].ready = True
    app.active_project = "Field notes"
    app.observing = True
    picker.refresh()
    assert picker.notice.get_text() == "Clipboard history capture is off."
    assert picker.enable.get_child().get_text() == "Enable history capture…"
    assert picker.capture.get_child().get_text() == "Capture current for project"
    picker.capture.clicked()
    assert app.actions[-1] == "capture"

    app.preferences.enabled = True
    app.paused = True
    picker.refresh()
    assert picker.notice.get_text() == "Clipboard history capture is paused."
    assert picker.pause.get_child().get_text() == "Resume history capture"
    assert accessible(picker.project_list, "Recording") is not None


def test_mirroring_is_off_by_default_and_reflects_saved_preference(project_picker):
    app, picker, _ = project_picker
    checkbox = accessible(picker.menu, "Also save project clips to clipboard history")
    assert checkbox is not None and not checkbox.get_active()
    checkbox.set_active(True)
    assert app.preferences.mirror_project_clips
    app.preferences.mirror_project_clips = False
    picker.refresh()
    assert not checkbox.get_active()
    assert not app.preferences.mirror_project_clips


def test_keep_only_the_selected_clip_in_inbox(project_picker, tmp_path, monkeypatch):
    app, picker, _ = project_picker
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(app, "report", lambda message: setattr(app, "status", message), raising=False)
    app.history.add("an unrelated clipboard entry")
    app.history.add("\tselected clip\n")
    picker.refresh()
    picker._preview_selected()
    picker._close_preview()
    assert not (tmp_path / "data" / "markveil" / "notes.sqlite3").exists()
    action = accessible(picker.menu, "Keep in Inbox")
    assert action is not None
    action.clicked()
    from mdviewer.notes_store import NoteStore
    assert [note.body for note in NoteStore().list_recent()] == ["\tselected clip\n"]
    app.history.clear()
    picker.refresh()
    assert not action.get_sensitive()
    assert NoteStore().list_recent()[0].body == "\tselected clip\n"


def test_pause_all_shows_active_state_and_blocks_new_recordings(project_picker):
    app, picker, _ = project_picker
    app.create_project("Drafts")
    app.projects["Drafts"].ready = True
    app.active_project = "Drafts"
    app.preferences.enabled = True
    picker.refresh()
    assert picker.pause_all.get_visible()
    picker.pause_all.clicked()
    picker.refresh()
    assert picker.notice.get_text() == "All capture paused."
    assert not picker._project_rows["Drafts"].toggle.get_sensitive()
    assert not picker.add_project.get_sensitive() and not picker.capture.get_sensitive()
    assert picker.pause_all.get_child().get_text() == "Resume all capture"
    picker.pause_all.clicked()
    picker.refresh()
    assert picker.add_project.get_sensitive() and picker.capture.get_sensitive()
    assert picker._project_rows["Drafts"].toggle.get_sensitive()


@pytest.fixture
def batch_picker(project_picker, tmp_path, monkeypatch):
    from mdviewer.notes_store import NoteStore

    app, picker, Gtk = project_picker
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(app, "report", lambda message: setattr(app, "status", message), raising=False)
    assert not picker.select_clips.get_sensitive()
    for text in ("A rare line", "second", "third", "fourth", "fifth", "spare"):
        app.history.add(text)
    picker.refresh()
    accessible(picker.menu, "Select clips").clicked()
    return app, picker, picker._batch, NoteStore()


def test_select_five_filter_reorder_and_keep_the_preview(batch_picker):
    from gi.repository import Gdk

    app, picker, batch, store = batch_picker
    before = list(app.history.entries)
    assert not batch.confirm.get_sensitive()
    for term in ("third", "rare", "fourth", "second", "fifth"):
        batch.search.set_text(term)
        batch.search.emit("activate")
    batch.search.set_text("no matches")
    assert len(batch.selected) == 5 and batch.confirm.get_sensitive()
    batch.search.set_text("rare")
    assert batch.rows[0][2]
    key = SimpleNamespace(keyval=Gdk.KEY_Return, state=Gdk.ModifierType.CONTROL_MASK)
    assert batch._key(batch, key)
    assert batch.markdown == "A rare line\n\nsecond\n\nthird\n\nfourth\n\nfifth"
    assert not batch.up.get_sensitive() and batch.down.get_sensitive()
    batch.order.set_cursor(1)
    key = SimpleNamespace(keyval=Gdk.KEY_Up, state=Gdk.ModifierType.MOD1_MASK)
    assert batch._key(batch, key)
    batch.order.set_cursor(3)
    batch.down.clicked()
    assert not batch.down.get_sensitive()
    batch.back.clicked()
    batch.confirm.clicked()
    batch.style.set_active_id("numbered")
    batch.details["url"].set_text("invalid")
    assert not batch.confirm.get_sensitive()
    batch.details["url"].set_text("https://example.org")
    batch.details["title"].set_text("Survey")
    batch.details["annotation"].set_text("Follow up")
    expected = ("1. second\n2. A rare line\n3. third\n4. fifth\n5. fourth\n\n"
                "Source: [Survey](https://example.org)\n\n**Annotation**\n\nFollow up")
    buffer = batch.preview.get_buffer()
    assert buffer.get_text(*buffer.get_bounds(), True) == expected
    assert not store.path.exists()
    batch.confirm.clicked()
    assert picker._batch is None
    assert [n.body for n in store.list_recent()] == [expected]
    assert app.history.entries == before and not app.preferences.enabled
    assert not app.actions


def test_batch_review_fits_narrow_windows_without_resetting_selection(large_text, batch_picker):
    from gi.repository import Gtk
    from test_gui_smoke import _wait_for

    _, _, batch, store = batch_picker
    note = store.create("pilot", "Pilot survey observations")
    batch.search.emit("activate")
    batch.confirm.clicked()
    batch.destination.set_active_id("append")
    batch.target.set_active_id(note.id)
    markdown = batch.markdown
    focus = batch.get_focus()

    batch.resize(820, 500)
    _wait_for(lambda: batch.review_panes.get_orientation() == Gtk.Orientation.HORIZONTAL, "wide clip review")
    assert batch.destination_controls.get_orientation() == Gtk.Orientation.HORIZONTAL
    assert batch.preview_controls.get_orientation() == Gtk.Orientation.HORIZONTAL
    batch.resize(400, 560)
    _wait_for(
        lambda: batch.get_size()[0] == 400
        and batch.review_panes.get_orientation() == Gtk.Orientation.VERTICAL
        and batch.target.get_allocated_width() > 180,
        "narrow clip review",
    )
    assert batch.destination_controls.get_orientation() == Gtk.Orientation.VERTICAL
    assert batch.preview_controls.get_orientation() == Gtk.Orientation.VERTICAL
    assert batch.target.get_active_id() == note.id
    assert batch.markdown == markdown
    assert batch.get_focus() is focus
    batch.annotation.set_expanded(True)
    adjustment = batch.review_scroll.get_vadjustment()
    _wait_for(lambda: adjustment.get_upper() > adjustment.get_page_size(), "scrollable clip review")
    assert tuple(batch.get_size()) == (400, 560)
    assert batch.confirm.get_mapped() and batch.confirm.get_sensitive()
    batch.target.grab_focus()
    _wait_for(lambda: adjustment.get_value() > 0, "focused destination scrolls into view")


def test_clipboard_confirmation_wraps_inside_narrow_window(large_text, project_picker):
    from test_gui_smoke import _wait_for

    _app, picker, Gtk = project_picker
    detail = "Clipboard history is held in memory. If you disable capture, this session’s entries will be cleared."
    picker.resize(400, 500)
    _wait_for(lambda: picker.get_size()[0] == 400, "narrow clipboard picker")
    picker._confirmation("Disable background capture?", detail, "Disable and Clear", lambda: None)
    dialog = next(window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, Gtk.MessageDialog) and window.get_transient_for() is picker)
    try:
        _wait_for(lambda: dialog.get_mapped() and dialog.get_size()[0] == 400, "narrow confirmation")
        secondary = next(label for label in dialog.get_message_area().get_children()
                         if isinstance(label, Gtk.Label) and label.get_text() == detail)
        assert secondary.get_layout().get_line_count() > 1
        assert not secondary.get_layout().is_ellipsized()
    finally:
        dialog.response(Gtk.ResponseType.CANCEL)


def test_long_clip_previews_wrap_without_widening_the_windows(batch_picker):
    from test_gui_smoke import _wait_for

    app, picker, batch, _ = batch_picker
    text = "unbroken" * 32
    app.history.add(text)
    picker.refresh()
    batch.search.set_text(text)
    batch.search.emit("activate")
    batch.confirm.clicked()
    batch.resize(400, 500)
    _wait_for(lambda: batch.get_size()[0] == 400, "narrow batch preview with a long line")
    assert batch.markdown == text
    batch.destroy()

    picker.results.set_cursor(0)
    picker.preview_action.clicked()
    picker.resize(400, 500)
    _wait_for(lambda: picker.get_size()[0] == 400, "narrow single clip preview with a long line")
    assert picker.preview_text.get_buffer().props.text == text


def test_append_preserves_other_writes_and_requires_reselection(batch_picker):
    app, _, batch, store = batch_picker
    project = store.create_project("Research")
    note = store.create("original", "line", project.id)
    batch.search.emit("activate")
    batch.confirm.clicked()
    batch.destination.set_active_id("append")
    assert not batch.confirm.get_sensitive()
    batch.target.set_active_id(note.id)
    store.update(note.id, note.revision, "newer edits")
    batch.confirm.clicked()
    assert store.get(note.id).body == "newer edits"
    assert not batch.confirm.get_sensitive() and "changed" in batch.status.get_text()
    batch.target.set_active_id(note.id)
    batch.confirm.clicked()
    updated = store.get(note.id)
    assert updated.body == "newer edits\n\nspare"
    assert updated.project_id == project.id and "Appended" in app.status


def test_eviction_or_clear_disallows_preserving_outdated_selection(batch_picker):
    app, picker, batch, store = batch_picker
    batch.search.emit("activate")
    batch.confirm.clicked()
    app.history.clear()
    batch.confirm.clicked()
    assert batch.pages.get_visible_child_name() == "select"
    assert not batch.confirm.get_sensitive() and not batch.selected
    assert not batch.preview.get_buffer().get_char_count()
    assert not store.path.exists()
    picker.destroy()
    assert batch.closed and picker._batch is None


def test_send_to_project_uses_chosen_token_once_and_waits_for_ack(batch_picker, monkeypatch):
    from unittest.mock import Mock

    app, picker, batch, store = batch_picker
    monkeypatch.setattr(app, "project_session", Mock(), raising=False)
    for key in ("staging", "receiver", "active"):
        app.create_project(key)
    app.active_project = "active"
    app.projects["active"].ready = app.projects["receiver"].ready = True
    app.all_paused = True
    batch.search.emit("activate")
    batch.confirm.clicked()
    batch.destination.set_active_id("project")
    assert not batch.target.set_active_id("staging")
    batch.target.set_active_id("receiver")
    app.projects["staging"].ready = True
    picker.refresh()
    assert batch.target.get_active_id() == "receiver"
    batch.target.set_active_id("staging")
    del app.projects["staging"]
    picker.refresh()
    assert not batch.confirm.get_sensitive()
    batch.target.set_active_id("receiver")
    batch.confirm.clicked()
    batch.confirm.clicked()
    send = app.project_session.send_batch
    send.assert_called_once_with("receiver", "spare", batch._sent)
    assert picker._batch is batch
    send.call_args.args[-1](False)
    assert not batch.confirm.get_sensitive() and "unconfirmed" in batch.status.get_text()
    batch.target.set_active_id("receiver")
    batch.confirm.clicked()
    send.call_args.args[-1](True)
    assert app.active_project == "active" and app.all_paused
    assert not store.path.exists() and picker._batch is None


def test_cancel_after_review_restores_single_clip_activation(batch_picker, monkeypatch):
    from gi.repository import Gdk

    app, picker, batch, store = batch_picker
    batch.search.emit("activate")
    batch.confirm.clicked()
    escape = SimpleNamespace(keyval=Gdk.KEY_Escape, state=0)
    assert batch._key(batch, escape) and not batch.closed
    assert batch._key(batch, escape)
    assert picker._batch is None and not store.path.exists()
    restored = []
    monkeypatch.setattr(app, "restore", restored.append, raising=False)
    picker.search.emit("activate")
    assert restored == [app.history.entries[0]]
