"""Opt-in Normal and Insert key handling for the source editor."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, Gtk  # noqa: E402

if TYPE_CHECKING:
    from gi.repository import GtkSource


def _line_end(cursor: Gtk.TextIter) -> Gtk.TextIter:
    end = cursor.copy()
    if not end.ends_line():
        end.forward_to_line_end()
    return end


def _last_character(cursor: Gtk.TextIter) -> Gtk.TextIter:
    end = _line_end(cursor)
    if not end.starts_line():
        end.backward_cursor_position()
    return end


def _last_line(buffer: Gtk.TextBuffer) -> Gtk.TextIter:
    end = buffer.get_end_iter()
    # GTK exposes an extra empty line after a trailing newline. Vim treats
    # that newline as the terminator of the preceding logical line.
    if end.starts_line() and not end.is_start():
        end.backward_line()
    else:
        end.set_line_offset(0)
    return end


def _first_nonblank(cursor: Gtk.TextIter) -> None:
    cursor.set_line_offset(0)
    while not cursor.ends_line() and cursor.get_char() in (" ", "\t"):
        cursor.forward_cursor_position()
    if cursor.ends_line() and not cursor.starts_line():
        cursor.backward_cursor_position()


def _word_kind(cursor: Gtk.TextIter) -> str:
    if cursor.ends_line() or cursor.is_end():
        return "space"
    char = cursor.get_char()
    if char.isspace():
        return "space"
    return "word" if char.isalnum() or char == "_" else "punctuation"


def _word_start(cursor: Gtk.TextIter) -> Gtk.TextIter:
    kind = _word_kind(cursor)
    while not cursor.starts_line():
        previous = cursor.copy()
        previous.backward_cursor_position()
        if _word_kind(previous) != kind:
            break
        cursor = previous
    return cursor


def _next_word(cursor: Gtk.TextIter) -> Gtk.TextIter:
    kind = _word_kind(cursor)
    if kind != "space":
        while not cursor.is_end() and _word_kind(cursor) == kind:
            cursor.forward_cursor_position()
    elif cursor.ends_line():
        cursor.forward_cursor_position()
    while not cursor.is_end() and _word_kind(cursor) == "space":
        if cursor.starts_line() and cursor.ends_line():
            break
        cursor.forward_cursor_position()
    return _last_character(_last_line(cursor.get_buffer())) if cursor.is_end() else cursor


def _previous_word(cursor: Gtk.TextIter) -> Gtk.TextIter:
    cursor.backward_cursor_position()
    while not cursor.is_start() and _word_kind(cursor) == "space":
        if cursor.starts_line() and cursor.ends_line():
            return cursor
        cursor.backward_cursor_position()
    return _word_start(cursor)


class VimEditor:
    """Run modal commands in one view, with native GTK input in Insert mode."""

    def __init__(self, view: GtkSource.View, on_mode_changed: Callable[[], None]):
        self._view = view
        self._on_mode_changed = on_mode_changed
        self.mode: str | None = None
        self._pending = ""
        self._vertical_column: int | None = None
        self._undo_buffer: GtkSource.Buffer | None = None
        view.connect("key-press-event", self._on_key_press)
        view.connect("focus-out-event", self._on_view_interruption)
        view.connect("button-press-event", self._on_view_interruption)
        view.connect("destroy", self._on_view_interruption)

    def set_enabled(self, enabled: bool) -> None:
        if enabled and self.mode is None and self._view.get_editable():
            self._set_mode("normal")
        elif not enabled and self.mode is not None:
            self._set_mode(None)

    def reset(self) -> None:
        if self.mode is not None:
            self._set_mode("normal")

    def interrupt(self) -> None:
        """Finish the current undo group and cancel pending keys without switching modes."""
        self._cancel_pending()
        if self._undo_buffer is not None:
            buffer = self._undo_buffer
            self._undo_buffer = None
            buffer.end_user_action()

    def _on_view_interruption(self, *_args: object) -> bool:
        self.interrupt()
        return False

    def _cancel_pending(self) -> None:
        self._pending = ""
        self._vertical_column = None

    def _begin_undo_group(self) -> None:
        if self._undo_buffer is None:
            self._undo_buffer = self._view.get_buffer()
            self._undo_buffer.begin_user_action()

    def _set_mode(self, mode: str | None) -> None:
        if mode != "insert":
            self.interrupt()
        else:
            self._cancel_pending()
        if self.mode == mode:
            return
        if self.mode == "normal":
            self._view.reset_im_context()
        self.mode = mode
        # Block native and input-method edits in Normal, including non-keyboard input.
        self._view.set_editable(mode != "normal")
        if mode == "normal":
            self._view.reset_im_context()
        self._on_mode_changed()

    def _on_key_press(self, _view: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if self.mode is None:
            return False
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers & ~Gdk.ModifierType.SHIFT_MASK:
            self.interrupt()
            return False
        if event.keyval == Gdk.KEY_Escape:
            if self.mode == "insert":
                self._set_mode("normal")
                cursor = self._cursor()
                if not cursor.starts_line():
                    cursor.backward_cursor_position()
                self._place_cursor(cursor)
            else:
                self._cancel_pending()
            return True
        if self.mode == "insert":
            self._begin_undo_group()
            return False

        char = chr(Gdk.keyval_to_unicode(event.keyval))
        if char not in ("j", "k") or self._pending:
            self._vertical_column = None
        if not char.isprintable():
            self._cancel_pending()
            # GTK's Insert binding toggles overwrite even when the view is non-editable.
            return event.keyval in (Gdk.KEY_Insert, Gdk.KEY_KP_Insert)

        command = self._pending + char
        self._pending = ""
        if command in ("g", "d", "c", "ci"):
            self._pending = command
        else:
            self._run_command(command)
        return True

    def _cursor(self) -> Gtk.TextIter:
        buffer = self._view.get_buffer()
        return buffer.get_iter_at_mark(buffer.get_insert())

    def _place_cursor(self, cursor: Gtk.TextIter) -> None:
        buffer = self._view.get_buffer()
        buffer.place_cursor(cursor)
        self._view.scroll_mark_onscreen(buffer.get_insert())

    def _run_command(self, command: str) -> None:
        cursor = self._cursor()
        buffer = self._view.get_buffer()
        if command in ("x", "ciw") and cursor.ends_line():
            cursor = _last_character(cursor)
        match command:
            case "h":
                if not cursor.starts_line():
                    cursor.backward_cursor_position()
            case "l":
                if cursor.compare(_last_character(cursor)) < 0:
                    cursor.forward_cursor_position()
            case "j" | "k":
                cursor = self._vertical_motion(cursor, 1 if command == "j" else -1)
            case "0":
                cursor.set_line_offset(0)
            case "$":
                cursor = _last_character(cursor)
            case "gg" | "G":
                cursor = buffer.get_start_iter() if command == "gg" else _last_line(buffer)
                _first_nonblank(cursor)
            case "w":
                cursor = _next_word(cursor)
            case "b":
                cursor = _previous_word(cursor)
            case "i" | "a" | "I" | "A" | "o" | "O" | "ciw":
                self._insert(command, cursor)
                return
            case "x":
                if not cursor.ends_line():
                    end = cursor.copy()
                    end.forward_cursor_position()
                    self._delete(cursor, end)
                    if cursor.ends_line():
                        cursor = _last_character(cursor)
            case "dd":
                cursor = self._delete_line(cursor)
            case "u":
                if buffer.can_undo():
                    buffer.undo()
                    cursor = self._cursor()
            case _:
                return
        self._place_cursor(cursor)

    def _vertical_motion(self, cursor: Gtk.TextIter, step: int) -> Gtk.TextIter:
        buffer = self._view.get_buffer()
        line = cursor.get_line() + step
        if not 0 <= line <= _last_line(buffer).get_line():
            return cursor
        if self._vertical_column is None:
            self._vertical_column = cursor.get_line_offset()
        start = buffer.get_iter_at_line(line)
        column = min(self._vertical_column, _last_character(start).get_line_offset())
        start.set_line_offset(column)
        if not start.is_cursor_position():
            start.backward_cursor_position()
        return start

    def _insert(self, command: str, cursor: Gtk.TextIter) -> None:
        # Include the initiating edit and GTK's native typing in the same undo group.
        self._begin_undo_group()
        match command:
            case "a":
                if not cursor.ends_line():
                    cursor.forward_cursor_position()
            case "I":
                _first_nonblank(cursor)
            case "A":
                cursor = _line_end(cursor)
            case "o" | "O":
                cursor = self._open_line(cursor, command == "o")
            case "ciw":
                if not cursor.ends_line():
                    cursor = _word_start(cursor)
                    end = cursor.copy()
                    kind = _word_kind(cursor)
                    while not end.ends_line() and _word_kind(end) == kind:
                        end.forward_cursor_position()
                    self._view.get_buffer().delete(cursor, end)
        self._place_cursor(cursor)
        self._set_mode("insert")

    def _open_line(self, cursor: Gtk.TextIter, below: bool) -> Gtk.TextIter:
        buffer = self._view.get_buffer()
        if below:
            cursor = _line_end(cursor)
        else:
            cursor.set_line_offset(0)
        buffer.insert(cursor, "\n")
        if not below:
            cursor.backward_cursor_position()
        return cursor

    def _delete(self, start: Gtk.TextIter, end: Gtk.TextIter) -> None:
        buffer = self._view.get_buffer()
        buffer.begin_user_action()
        try:
            buffer.delete(start, end)
        finally:
            buffer.end_user_action()

    def _delete_line(self, cursor: Gtk.TextIter) -> Gtk.TextIter:
        buffer = self._view.get_buffer()
        line = cursor.get_line()
        cursor.set_line_offset(0)
        if line + 1 < buffer.get_line_count():
            end = buffer.get_iter_at_line(line + 1)
        else:
            end = buffer.get_end_iter()
            cursor.backward_cursor_position()
        if not cursor.equal(end):
            self._delete(cursor, end)
        cursor = buffer.get_iter_at_line(min(line, _last_line(buffer).get_line()))
        _first_nonblank(cursor)
        return cursor
