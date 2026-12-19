"""Check navigation through a running window, including GTK focus and selection."""

from types import SimpleNamespace

import pytest
from test_gui_smoke import _GTK_AVAILABLE, _pump_events, _run_app_scenario, _wait_for

pytestmark = pytest.mark.skipif(not _GTK_AVAILABLE, reason="GTK display unavailable")


@pytest.fixture
def studio(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    return MarkdownViewerApp()


def _key(app, keyval, state=0):
    assert app._on_key_press(app.window, SimpleNamespace(keyval=keyval, state=state))
    _pump_events(.03)


def _choose(app, query, expected):
    palette = app._navigator
    palette.entry.set_text(query)
    assert palette.rows.get_selected_row().target.title == expected
    palette.entry.emit("activate")
    _pump_events()
    assert app._navigator is None


def test_focus_commands_and_section_jump(studio, tmp_path):
    from gi.repository import Gdk, Gtk

    path = tmp_path / "Release plan.md"
    path.write_text("# Changes\n\nFirst line.\n\n## Café & notes\n\nLast line.")

    def verify(app):
        tab = app.open_file(str(path), mode="edit")
        tab.source_view.grab_focus()
        buffer = tab.source_buffer
        buffer.select_range(buffer.get_iter_at_offset(2), buffer.get_iter_at_offset(9))
        _pump_events()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        _key(app, Gdk.KEY_k, ctrl)
        palette = app._navigator
        assert app.window.get_focus() == palette.entry
        assert Gtk.grab_get_current() is palette
        assert len([t for t in palette.targets if t.title == path.name]) == 1
        _key(app, Gdk.KEY_Up)
        assert palette.rows.get_selected_row().target.title == "Follow system"
        assert palette.scroll.get_vadjustment().get_value() > 0
        _key(app, Gdk.KEY_Tab)
        assert palette.rows.get_selected_row().target.title == path.name
        _key(app, Gdk.KEY_Escape)
        assert not Gtk.grab_get_current() and app.window.get_focus() == tab.source_view
        assert [i.get_offset() for i in buffer.get_selection_bounds()] == [2, 9]
        app._address.clicked()
        assert app._navigator._matches("rpln")[0].title == path.name
        assert not app._navigator._matches("Last line.")
        _choose(app, "#cafe", "Café & notes")
        assert tab.cursor_line == 5 and app._section_label.get_text() == "Café & notes"
        app._position_btn.clicked()
        palette = app._navigator
        for invalid in (":", ":0", ":8", ":-4", ":4.1", ":123456789123456789"):
            palette.entry.set_text(invalid)
            assert palette.rows.get_selected_row() is None
            palette.entry.emit("activate")
            assert app._navigator is palette
        _choose(app, ":3", "Go to line 3")
        assert tab.cursor_line == 3
        _key(app, Gdk.KEY_P, ctrl | Gdk.ModifierType.SHIFT_MASK)
        assert app._navigator.entry.get_text() == ">"
        assert all(row.target.group == "Commands" for row in app._navigator.rows)
        _choose(app, ">show context", "Show Context")
        assert app.sidebar.get_visible() and app.sidebar.get_active_tab() == "context"
        app.action_navigate()
        _choose(app, "rose pine", "Rosé Pine")
        assert app.resolved_theme == "rose-pine"
        assert not tab.dirty and tab.get_text() == path.read_text()

    _run_app_scenario(studio, verify)


def test_navigator_in_a_narrow_window_and_readonly_mode(studio, tmp_path):
    path = tmp_path / "Team.md"
    path.write_text("# Team")
    studio.config.recent_files = [str(path), str(tmp_path / "deleted.md")]

    def verify(app):
        app._navigate_btn.clicked()
        assert not app._navigator._matches(">save")
        assert not app._navigator._matches("deleted.md")
        _choose(app, "team.md", "Team.md")
        first = app.get_active_tab()
        other = app.open_text_tab(text="private", display_name="Notes.md", readonly=True)
        app.window.resize(330, 480)
        _pump_events(.25)
        app.action_navigate()
        _pump_events()
        nav = app._navigator
        assert 0 < nav.panel.get_allocated_width() <= app.window.get_size()[0] - 16
        assert 0 < nav.panel.get_allocated_height() <= app._overlay.get_allocated_height()
        assert not any(t.title in ("Save", "Save As…", "Edit view") for t in nav.targets)
        assert any(t.title == "Find…" for t in nav.targets)
        _choose(app, "home", "Home")
        assert app._workspace == "home"
        app.action_navigate()
        _choose(app, "team.md", "Team.md")
        assert app._workspace == "documents"
        assert app.get_active_tab() is first and app.get_all_tabs() == [first, other]
        app.action_navigate()
        app.open_text_tab(text="Opened externally", display_name="New.md")
        assert app._navigator is None

    _run_app_scenario(studio, verify)


def test_search_loaded_boards_retains_drafts(studio):
    from mdviewer.boards import BoardStore

    store = BoardStore()
    pilot = store.create("Team", "Pilot group")
    release = store.create("Team", "Release notes")

    def verify(app):
        app.action_navigate()
        assert "boards" not in app._tools
        _choose(app, "boards", "Message Boards")
        page = app._tools["boards"]
        _wait_for(lambda: len(page.boards) == 2, "Board list not loaded")
        page.select(pilot)
        page.buffer.set_text("Unsent private message")
        page.editor.grab_focus()
        app.action_navigate()
        assert not app._navigator._matches("Unsent")
        _choose(app, "release notes", "Release notes")
        assert page.active == release
        app.action_navigate()
        _choose(app, "pilot group", "Pilot group")
        assert page.active == pilot and page._text() == "Unsent private message"

    _run_app_scenario(studio, verify)


def test_pin_files_on_home_without_losing_recents_or_missing_files(studio, tmp_path):
    from mdviewer.config import load_config

    first = tmp_path / "First.md"
    second = tmp_path / "Other.json"
    first.write_text("# First")
    second.write_text('{"key": 1}')
    studio.config.recent_files = [str(first), str(second)]

    def verify(app):
        home = app.welcome_view
        rows = home._recent_list
        other = rows.get_row_at_index(1)
        other.pin.grab_focus()
        other.pin.clicked()
        _pump_events()
        pinned = rows.get_row_at_index(0)
        assert pinned.file_path == str(second) and app.window.get_focus() is pinned.pin
        assert len(rows.get_children()) == 2
        assert app.config.recent_files == [str(first), str(second)]
        assert app.get_active_tab() is None
        app._save_config_safe()
        assert load_config().pinned_files == [str(second)]
        app.config.recent_files = [str(first)]
        app._navigate_btn.clicked()
        _choose(app, "other.json", "Other.json")
        tab = app.get_active_tab()
        assert tab.current_file == str(second)
        assert all(label.glyph.kind == "data" for label, _ in app._tab_labels[tab])
        app.close_tab(tab, force=True)
        second.unlink()
        app._show_welcome()
        unavailable = rows.get_row_at_index(0)
        assert not unavailable.get_activatable() and unavailable.pin.is_sensitive()
        unavailable.pin.clicked()
        app._save_config_safe()
        assert not app.config.pinned_files and not load_config().pinned_files
        assert [row.file_path for row in rows] == [str(first)]

    _run_app_scenario(studio, verify)
