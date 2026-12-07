"""Vim editing behavior through a real GTK source view."""

from types import SimpleNamespace

import pytest

try:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    for _version in ("300", "3.0", "4"):
        try:
            gi.require_version("GtkSource", _version)
            break
        except ValueError:
            continue
    else:
        gi.require_version("GtkSource", "3.0")
    from gi.repository import Gdk, Gtk, GtkSource

    _GTK_AVAILABLE = Gtk.init_check([])[0]
except (ImportError, ValueError):
    _GTK_AVAILABLE = False

pytestmark = pytest.mark.skipif(not _GTK_AVAILABLE, reason="GTK3 display unavailable")


@pytest.fixture
def editor():
    window = Gtk.Window()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    window.add(box)
    buffer = GtkSource.Buffer()
    view = GtkSource.View.new_with_buffer(buffer)
    entry = Gtk.Entry()
    box.pack_start(view, True, True, 0)
    box.pack_start(entry, False, False, 0)
    window.show_all()
    view.grab_focus()
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)

    def load(text, offset=0):
        buffer.begin_not_undoable_action()
        buffer.set_text(text)
        buffer.end_not_undoable_action()
        buffer.place_cursor(buffer.get_iter_at_offset(offset))

    def cursor():
        return buffer.get_iter_at_mark(buffer.get_insert()).get_offset()

    def text():
        return buffer.get_text(*buffer.get_bounds(), True)

    def press(*keys, state=0, widget=view):
        for key in keys:
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.window = Gtk.Widget.get_window(widget)
            event.send_event = True
            event.keyval = (
                Gdk.unicode_to_keyval(ord(key))
                if len(key) == 1
                else Gdk.keyval_from_name(key)
            )
            event.state = state
            event.set_device(window.get_display().get_default_seat().get_keyboard())
            widget.event(event)

    try:
        yield SimpleNamespace(
            buffer=buffer,
            view=view,
            entry=entry,
            window=window,
            load=load,
            cursor=cursor,
            text=text,
            press=press,
        )
    finally:
        window.destroy()


def test_mode_is_opt_in_and_insert_uses_native_text(editor):
    from mdviewer.vim_editor import VimEditor

    changes = []
    vim = VimEditor(editor.view, lambda: changes.append(vim.mode))
    assert vim.mode is None
    editor.press("q")
    assert editor.text() == "q"

    editor.load("héllo", 1)
    vim.set_enabled(True)
    assert editor.cursor() == 1
    editor.press("q", "Return", "Tab", "BackSpace", "Delete", "dead_acute", "é")
    assert editor.text() == "héllo"
    assert vim.mode == "normal"

    editor.press("i", "é", "Escape")
    assert editor.text() == "hééllo"
    assert editor.cursor() == 1
    assert vim.mode == "normal"

    editor.press("i")
    vim.set_enabled(False)
    editor.press("q")
    assert editor.text() == "hqééllo"
    assert changes == ["normal", "insert", "normal", "insert", None]


@pytest.fixture
def vim(editor):
    from mdviewer.vim_editor import VimEditor

    controller = VimEditor(editor.view, lambda: None)
    controller.set_enabled(True)
    return controller


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("i", "  c!afé\nnext"),
        ("a", "  ca!fé\nnext"),
        ("I", "  !café\nnext"),
        ("A", "  café!\nnext"),
        ("o", "  café\n!\nnext"),
        ("O", "!\n  café\nnext"),
    ],
)
def test_insert_entry_commands(editor, vim, command, expected):
    editor.load("  café\nnext", 3)
    editor.press(command, "!", "Escape")
    assert editor.text() == expected
    assert vim.mode == "normal"


def test_motions_respect_lines_and_keep_the_vertical_column(editor, vim):
    editor.load("  café\nx\n  end", 5)
    editor.press("l")
    assert editor.cursor() == 5  # The last character includes a combining mark.
    editor.press("h", "j")
    assert editor.cursor() == 8  # Clamp to the single character, not its newline.
    editor.press("j")
    assert editor.cursor() == 14
    editor.press("k", "k")
    assert editor.cursor() == 4

    editor.press("0", "h")
    assert editor.cursor() == 0
    editor.press("$")
    assert editor.cursor() == 5
    editor.press("G")
    assert editor.cursor() == 12
    editor.press("g", "g")
    assert editor.cursor() == 2


def test_word_motions_include_punctuation_and_unicode_words(editor, vim):
    editor.load("café noir, café\nnext")
    for expected in (6, 10, 12, 17):
        editor.press("w")
        assert editor.cursor() == expected
    for expected in (12, 10, 6, 0):
        editor.press("b")
        assert editor.cursor() == expected


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_normal_motions_treat_final_line_break_as_a_terminator(editor, vim, eol):
    editor.load(f"one{eol}two{eol}")
    editor.press("G", "j")
    assert editor.cursor() == len("one" + eol)
    editor.press("w")
    assert editor.cursor() == len("one" + eol + "tw")
    editor.press("d", "d")
    assert editor.text() == "one" + eol and editor.cursor() == 0
    editor.press("u")
    assert editor.text() == f"one{eol}two{eol}"

    editor.load(f"one{eol}{eol}")
    editor.press("G", "d", "d")
    assert editor.text() == "one" + eol


def test_delete_characters_uses_graphemes_and_keeps_line_breaks(editor, vim):
    editor.load("a é\nlast", 2)
    editor.press("x")
    assert editor.text() == "a \nlast"
    assert editor.cursor() == 1
    editor.load("\nlast")
    editor.press("x")
    assert editor.text() == "\nlast"


def test_edits_reach_the_last_character_from_gtk_line_end(editor, vim):
    editor.load("café\nnext", 5)
    editor.press("x")
    assert editor.text() == "caf\nnext"
    editor.load("café\nnext", 5)
    editor.press("c", "i", "w")
    assert editor.text() == "\nnext"
    assert vim.mode == "insert"


@pytest.mark.parametrize(
    ("text", "offset", "expected"),
    [
        ("one\ntwo\nthree", 5, "one\nthree"),
        ("one\ntwo\nthree", 10, "one\ntwo"),
        ("one\r\ntwo\r\n", 0, "two\r\n"),
        ("one", 0, ""),
    ],
)
def test_delete_line_is_one_undoable_edit(editor, vim, text, offset, expected):
    editor.load(text, offset)
    editor.press("d", "d")
    assert editor.text() == expected
    editor.press("u")
    assert editor.text() == text


def test_change_inside_word_leaves_surrounding_text(editor, vim):
    editor.load("a café_noir, b", 6)
    editor.press("c", "i", "w")
    assert editor.text() == "a , b"
    assert vim.mode == "insert"
    editor.press("é", "Escape")
    assert editor.text() == "a é, b"
    editor.press("u")
    assert editor.text() == "a café_noir, b"


@pytest.mark.parametrize("command", ["o", "O", "A"])
def test_insert_session_undo_includes_opening_the_line_and_all_typing(
    editor, vim, command
):
    editor.load("original")
    editor.press(command, "x", " ", "y", "Escape", "u")
    assert editor.text() == "original"


def test_interrupt_keeps_external_edit_independently_undoable(editor, vim):
    editor.load("original")
    editor.press("A", "x")
    vim.interrupt()
    assert vim.mode == "insert"
    assert editor.cursor() == 9
    editor.buffer.begin_user_action()
    editor.buffer.insert(editor.buffer.get_end_iter(), "\nclip")
    editor.buffer.end_user_action()
    editor.press("y", "Escape", "u")
    assert editor.text() == "originalx\nclip"
    editor.press("u")
    assert editor.text() == "originalx"
    editor.press("u")
    assert editor.text() == "original"


@pytest.mark.parametrize("interrupt", ["focus", "destroy", "reset", "disable", "ctrl"])
def test_interruption_finishes_insert_undo_group(editor, vim, interrupt):
    editor.load("original")
    editor.press("A", "x", " ", "y")
    if interrupt == "focus":
        editor.view.emit("focus-out-event", Gdk.Event.new(Gdk.EventType.FOCUS_CHANGE))
    elif interrupt == "destroy":
        editor.view.destroy()
    elif interrupt == "reset":
        vim.reset()
    elif interrupt == "disable":
        vim.set_enabled(False)
    else:
        editor.press("r", state=Gdk.ModifierType.CONTROL_MASK)

    editor.buffer.undo()
    assert editor.text() == "original"


def test_normal_commands_work_on_an_empty_buffer(editor, vim):
    editor.load("")
    editor.press(
        "h", "j", "k", "l", "w", "b", "0", "$", "g", "g", "G", "x", "d", "d", "u"
    )
    assert editor.cursor() == 0
    assert editor.text() == ""
    editor.press("c", "i", "w", "x", "Escape")
    assert editor.text() == "x"


def test_pending_commands_cancel_on_escape_focus_and_reset(editor, vim):
    editor.load("one\ntwo", 5)
    editor.press("g", "Escape", "g")
    assert editor.cursor() == 5
    vim.reset()
    editor.press("g")
    assert editor.cursor() == 5

    editor.view.emit("focus-out-event", Gdk.Event.new(Gdk.EventType.FOCUS_CHANGE))
    editor.press("g")
    assert editor.cursor() == 5
    editor.press("g")
    assert editor.cursor() == 0

    editor.press("A")
    assert editor.cursor() == 3
    vim.reset()
    assert vim.mode == "normal"
    assert editor.cursor() == 3


def test_view_leaves_control_shortcuts_and_other_widgets_alone(editor, vim):
    editor.load("hello")
    events = []
    editor.view.connect(
        "key-press-event", lambda _view, event: events.append(event.keyval) or True
    )
    editor.press("r", state=Gdk.ModifierType.CONTROL_MASK)
    assert events == [Gdk.KEY_r]

    editor.entry.grab_focus()
    editor.press("i", "d", "d", widget=editor.entry)
    assert editor.entry.get_text() == "idd"
    assert editor.text() == "hello"


def test_changes_cancel_pending_prefixes_without_running_unrelated_edits(editor, vim):
    editor.load("one\ntwo")
    editor.press("d", "x")
    assert editor.text() == "one\ntwo"
    editor.press("d", "d", "d", "d")
    assert editor.text() == ""
