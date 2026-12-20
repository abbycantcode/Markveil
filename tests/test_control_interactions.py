"""Exercise GTK grabs and indicator painting on a disposable X11 display."""

import os
from pathlib import Path

import pytest
from test_gui_smoke import _GTK_AVAILABLE, _pump_events, _run_app_scenario, _wait_for

pytestmark = pytest.mark.skipif(
    not _GTK_AVAILABLE or os.environ.get("MARKVEIL_TEST_X11") != "1", reason="requires a disposable X11 display",
)


def test_installed_launcher_does_not_replace_row_icons(tmp_path):
    from gi.repository import Gtk

    from mdviewer.clip_views import ClipFilter, clip_column
    from mdviewer.controls import register_icons
    from mdviewer.sidebar import DocumentSidebar

    icons = register_icons()
    apps = tmp_path / "hicolor/scalable/apps"
    apps.mkdir(parents=True)
    (apps / "markveil.svg").write_bytes((icons / "markveil.svg").read_bytes())
    theme = Gtk.IconTheme.new()
    theme.set_search_path([str(tmp_path), *Gtk.IconTheme.get_default().get_search_path()])
    theme.set_custom_theme("hicolor")
    assert theme.has_icon("markveil")

    def check(cell, name):
        assert cell.props.gicon is not None, name
        resolved = theme.lookup_by_gicon(cell.props.gicon, 16, 0)
        assert Path(resolved.get_filename()).name == name + ".svg"

    sidebar = DocumentSidebar(project_root=tmp_path)
    try:
        check(sidebar._copy_column.get_cells()[0], "markveil-link-symbolic")
    finally:
        sidebar.destroy()
    rows = Gtk.ListStore(str, str)
    column = clip_column(1, lambda: "")
    for kind in filter(None, ClipFilter.TYPES):
        name = f"markveil-clip-{kind.lower()}-symbolic"
        item = rows.append((kind, name))
        column.cell_set_cell_data(rows, item, False, False)
        check(column.get_cells()[0], name)


def _point(widget):
    _pump_events(.04)
    assert widget.get_mapped() and widget.is_sensitive()
    top = widget.get_toplevel()
    device = top.get_display().get_default_seat().get_pointer()
    ox, oy = top.get_window().get_origin()[-2:]
    x, y = widget.translate_coordinates(top, widget.get_allocated_width() // 2, widget.get_allocated_height() // 2)
    device.warp(top.get_screen(), ox + x, oy + y)
    _pump_events(.04)
    return device, ox + x, oy + y


def _click(widget):
    """Go through GDK, including its input-only windows and active modal grab."""
    from gi.repository import Gdk

    device, root_x, root_y = _point(widget)
    window, local_x, local_y = device.get_window_at_position()
    for kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
        event = Gdk.Event.new(kind)
        event.set_device(device)
        event.window = window
        event.button.button = 1
        event.button.x, event.button.y = local_x, local_y
        event.button.x_root, event.button.y_root = root_x, root_y
        event.button.state = 0 if kind == Gdk.EventType.BUTTON_PRESS else Gdk.ModifierType.BUTTON1_MASK
        event.put()
        _pump_events(.03)
    _pump_events(.2)


def _toggle_twice(trigger, panel=None):
    panel = panel or trigger.get_popover()
    hint = trigger.get_tooltip_markup()
    _click(trigger)
    assert panel.get_mapped() and trigger.get_active()
    assert not trigger.get_has_tooltip()
    _click(trigger)
    assert not panel.get_mapped() and not trigger.get_active()
    assert trigger.get_tooltip_markup() == hint


def _assert_checked(toggle, picker, theme):
    from gi.repository import Gdk

    # Measure actual rendered pixels, including the contrasting mark.
    x, y = toggle.translate_coordinates(picker, 0, 0)
    label_x = toggle.get_child().translate_coordinates(picker, 0, 0)[0]
    image = Gdk.pixbuf_get_from_window(picker.get_window(), x, y, label_x - x, toggle.get_allocated_height())
    pixels = image.get_pixels()
    accent = bytes.fromhex(theme.accent[1:])
    check = bytes.fromhex(theme.accent_contrast[1:])
    box = set()
    mark = set()
    for col in range(image.get_width()):
        for row in range(image.get_height()):
            i = image.get_rowstride() * row + col * image.get_n_channels()
            if pixels[i:i+3] == accent:
                box.add((col, row))
            elif pixels[i:i+3] == check:
                mark.add((col, row))
    assert box
    left, right = min(x for x, _ in box), max(x for x, _ in box)
    top, bottom = min(y for _, y in box), max(y for _, y in box)
    scale = toggle.get_scale_factor()
    assert 14 <= (right - left + 1) / scale <= 18
    assert 14 <= (bottom - top + 1) / scale <= 18
    assert image.get_width() - right > 4 * scale
    inset = 3 * scale
    assert sum((x, y) in mark for x in range(left + inset, right + 1 - inset)
               for y in range(top + inset, bottom + 1 - inset)) >= 4 * scale ** 2


def test_find_notes_paints_ticks_and_switches_between_open_menus():
    from gi.repository import Gtk
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.notes_picker import NotesPicker
    from mdviewer.themes import THEMES

    def verify(studio):
        hostile = Gtk.CssProvider()
        hostile.load_from_data(
            b"@define-color placeholder_text_color silver;"
            b"check, radio { padding: 8px; margin: -8px; min-width: 24px; min-height: 24px; }"
        )
        screen = studio.window.get_screen()
        Gtk.StyleContext.add_provider_for_screen(screen, hostile, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        picker = NotesPicker(studio)
        try:
            picker.show_all()
            picker.present()
            _wait_for(lambda: not picker._scanning and picker.get_mapped(), "note search did not open")
            _pump_events(.2)
            toggle = picker.scopes["Inbox"]
            for key, theme in THEMES.items():
                studio.set_theme(key)
                _pump_events(.2)
                _assert_checked(toggle, picker, theme)
                found, color = picker.search.get_style_context().lookup_color("placeholder_text_color")
                assert found
                assert bytes(round(c * 255) for c in (color.red, color.green, color.blue)) == bytes.fromhex(theme.muted[1:])
            studio.set_theme("monokai")
            _click(toggle)
            assert not toggle.get_active()
            _toggle_twice(picker.folder_menu)
            _click(picker.menu)
            _click(picker.folder_menu)
            assert not picker.menu.panel.get_mapped() and picker.folder_menu.panel.get_mapped()
            _click(picker.menu)
            assert picker.menu.panel.get_mapped() and not picker.folder_menu.panel.get_mapped()
            _click(picker.search)
            assert not picker.menu.panel.get_mapped()
            picker.resize(320, 590)
            _wait_for(lambda: picker.get_size()[0] == 320, "search controls prevent compact layout")
            for scope in picker.scopes.values():
                x, y = scope.translate_coordinates(picker, 0, 0)
                assert 0 <= x <= x + scope.get_allocated_width() <= 320
            picker.search.set_text("no such title")
            _wait_for(lambda: picker.reset_filters.get_mapped(), "no reset action for empty results")
            picker.reset_filters.clicked()
            assert not picker.search.get_text() and all(item.get_active() for item in picker.scopes.values())
        finally:
            picker.destroy()
            Gtk.StyleContext.remove_provider_for_screen(screen, hostile)

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[], theme="monokai")), verify)


def test_header_theme_watch_and_board_menus_toggle_with_pointer(tmp_path):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.boards import BoardStore, Sender
    from mdviewer.cli import LaunchOptions

    path = tmp_path / "Example.md"
    path.write_text("# Example\n\nA synthetic draft.\n")
    store = BoardStore()
    board = store.create("Project", "Review")
    parent = store.post(board, Sender("Reader", "one"), "Check the draft.")
    store.post(board, Sender("Writer", "two"), "Done.", reply_to=parent["id"])

    def verify(studio):
        studio.window.move(20, 20)
        studio.window.resize(1040, 675)
        _pump_events(.2)
        _toggle_twice(studio._menu_btn)
        studio.set_theme("monokai")
        chooser = studio._theme_btn
        _click(chooser)
        assert chooser._preview.get_mapped() and chooser._preview.theme.id == "monokai"
        assert studio.window.get_focus() is chooser._options["monokai"][0]
        _point(chooser._options["kanagawa"][0])
        assert chooser._preview.theme.id == "kanagawa"
        assert studio.window.get_focus() is chooser._options["kanagawa"][0]
        assert studio.resolved_theme == "monokai"
        _click(chooser)
        assert not chooser.get_active() and not chooser.get_popover().get_mapped()
        _click(chooser)
        assert chooser._preview.theme.id == "monokai"
        _click(chooser._options["folio"][0])
        assert studio.resolved_theme == "folio" and not chooser.get_active()
        studio.action_toggle_watch()
        tab = studio.get_active_tab()
        _wait_for(tab._watch_menu.get_mapped, "watch menu missing")
        _toggle_twice(tab._watch_menu)
        studio._show_workspace("boards")
        page = studio._tools["boards"]
        _wait_for(lambda: len(page.rows) == 2 and page.chat.get_mapped(), "board not ready")
        _toggle_twice(page.menu)
        _toggle_twice(page.work)
        first, last = page.feed.get_children()
        reply_list = first.byline.replies
        _click(reply_list)
        assert page.replies.get_mapped()
        _click(reply_list)
        assert not page.replies.get_mapped()
        initial, next_button = first.get_children()[-1], last.get_children()[-1]
        hints = initial.get_tooltip_text(), next_button.get_tooltip_text()
        assert all(hints)
        _click(initial)
        assert page.message_actions.get_mapped()
        assert not initial.get_has_tooltip()
        _click(next_button)
        assert page.message_actions.get_mapped() and page._message_target == page.rows[-1]
        assert initial.get_tooltip_text() == hints[0] and not next_button.get_has_tooltip()
        _click(next_button)
        assert not page.message_actions.get_mapped()
        assert next_button.get_tooltip_text() == hints[1]

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(path)])), verify)
