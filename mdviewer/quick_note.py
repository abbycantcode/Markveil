"""A single-instance GTK capture window backed by the durable Inbox."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Atk", "1.0")
from gi.repository import Atk, Gdk, Gtk  # noqa: E402

from mdviewer.note_binding import NoteBinding  # noqa: E402
from mdviewer.notes_store import NoteConflict, NoteStore  # noqa: E402


class QuickNoteWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, store: NoteStore) -> None:
        super().__init__(application=application, title="Quick Note")
        self.set_default_size(460, 240)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.binding = NoteBinding(store, on_status=self._status_changed, preserve_cleared=True)

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        layout.set_border_width(12)
        self.add(layout)
        self.editor = Gtk.TextView()
        self.editor.get_accessible().set_name("Note text")
        self.editor.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.editor)
        layout.pack_start(scroll, True, True, 0)
        footer = Gtk.Box(spacing=8)
        layout.pack_start(footer, False, False, 0)
        self.status = Gtk.Label(label="Inbox", xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_accessible().set_role(Atk.Role.STATUSBAR)
        footer.pack_start(self.status, True, True, 0)
        self.retry = Gtk.Button.new_with_label("Retry")
        self.retry.set_no_show_all(True)
        self.retry.connect("clicked", self._retry)
        footer.pack_start(self.retry, False, False, 0)
        done = Gtk.Button.new_with_label("Done")
        done.set_tooltip_text("Save and close (Ctrl+Enter or Escape)")
        done.connect("clicked", lambda _button: self.dismiss())
        footer.pack_start(done, False, False, 0)
        self.editor.get_buffer().connect("changed", self._changed)
        self.connect("delete-event", self._delete_event)
        self.connect("key-press-event", self._key_press)
        self.connect("destroy", lambda _window: self.binding.discard())

    def _changed(self, buffer: Gtk.TextBuffer) -> None:
        self.binding.edit(buffer.get_text(*buffer.get_bounds(), True))

    def _status_changed(self, binding: NoteBinding, text: str) -> None:
        self.status.set_text(text or "Inbox")
        self.retry.set_visible(binding.error is not None)

    def _retry(self, _button) -> None:
        if isinstance(self.binding.error, NoteConflict):
            self._resolve_conflict()
        else:
            self.binding.flush()

    def _key_press(self, _widget, event) -> bool:
        if event.keyval == Gdk.KEY_Escape or (
            event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and event.state & Gdk.ModifierType.CONTROL_MASK
        ):
            self.dismiss()
            return True
        return False

    def _delete_event(self, _widget, _event) -> bool:
        self.dismiss()
        return True

    def _cleared_choice(self) -> str:
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, destroy_with_parent=True,
            message_type=Gtk.MessageType.QUESTION, text="Delete this note from the Inbox?",
        )
        dialog.format_secondary_text("You cleared its text. Its last saved version is still available.")
        dialog.add_button("Keep editing", Gtk.ResponseType.CANCEL)
        dialog.add_button("Restore saved text", Gtk.ResponseType.REJECT)
        dialog.add_button("Delete note", Gtk.ResponseType.ACCEPT)
        try:
            choice = dialog.run()
        finally:
            dialog.destroy()
        return {Gtk.ResponseType.REJECT: "restore", Gtk.ResponseType.ACCEPT: "delete"}.get(choice, "")

    def _resolve_conflict(self) -> None:
        old = self.binding
        try:
            current = old.store.get(old.note_id)
        except OSError as exc:
            self.status.set_text(f"Could not read Inbox: {exc}")
            return
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, destroy_with_parent=True,
            message_type=Gtk.MessageType.WARNING, text=str(old.error),
        )
        dialog.add_button("Keep editing", Gtk.ResponseType.CANCEL)
        if current:
            dialog.add_button("Reload saved note", Gtk.ResponseType.REJECT)
        if old.body.strip():
            dialog.add_button("Save as a new note", Gtk.ResponseType.ACCEPT)
        try:
            choice = dialog.run()
        finally:
            dialog.destroy()
        if choice not in (Gtk.ResponseType.REJECT, Gtk.ResponseType.ACCEPT):
            return
        if choice == Gtk.ResponseType.REJECT:
            # The dialog ran a nested event loop while the writer was deciding.
            try:
                current = old.store.get(old.note_id)
            except OSError as exc:
                self.status.set_text(f"Could not reload: {exc}")
                return
            if current is None:
                self.status.set_text("This note was deleted. Your text is still open.")
                return
            old.discard()
            self.binding = NoteBinding(old.store, current, self._status_changed, preserve_cleared=True)
            self.editor.get_buffer().set_text(current.body)
            self._status_changed(self.binding, "Saved")
        else:
            old.discard()
            self.binding = NoteBinding(old.store, on_status=self._status_changed, preserve_cleared=True)
            self.binding.edit(old.body)
            if self.binding.close():
                self.destroy()

    def dismiss(self) -> None:
        if self.binding.close():
            self.destroy()
        elif isinstance(self.binding.error, NoteConflict):
            self._resolve_conflict()
        elif self.binding.error is None and self.binding.note and not self.binding.body.strip():
            choice = self._cleared_choice()
            if choice == "restore":
                self.editor.get_buffer().set_text(self.binding.note.body)
            elif choice == "delete":
                if self.binding.delete():
                    self.destroy()
                elif isinstance(self.binding.error, NoteConflict):
                    self._resolve_conflict()


class QuickNoteApplication(Gtk.Application):
    def __init__(
        self, store: NoteStore | None = None,
        application_id: str = "dev.abby.markveil.QuickNote",
    ) -> None:
        super().__init__(application_id=application_id)
        self.store = store if store is not None else NoteStore()

    def do_activate(self) -> None:
        windows = self.get_windows()
        if windows:
            windows[0].present()
            return
        window = QuickNoteWindow(self, self.store)
        window.show_all()
        window.present()
        window.editor.grab_focus()


def run_quick_note(prog: str) -> int:
    return int(QuickNoteApplication().run([prog]))
