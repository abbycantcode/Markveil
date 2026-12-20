"""A single-instance GTK capture window backed by the durable Inbox."""

from __future__ import annotations

import re
from concurrent.futures import CancelledError, ThreadPoolExecutor

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Atk", "1.0")
from gi.repository import Atk, Gdk, GLib, Gtk, Pango  # noqa: E402

from mdviewer import APP_ID  # noqa: E402
from mdviewer.controls import fit_dialog_width, register_icons  # noqa: E402
from mdviewer.desktop import present_window  # noqa: E402
from mdviewer.gtk_styles import CaptureAppearance, install_note_header  # noqa: E402
from mdviewer.note_binding import NoteBinding  # noqa: E402
from mdviewer.notes_store import NoteConflict, NoteStore  # noqa: E402


class QuickNoteWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, store: NoteStore) -> None:
        super().__init__(application=application, title="Quick Note")
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("quick-note")
        self._appearance = CaptureAppearance(self)
        register_icons()
        self.set_icon_name("markveil")
        header = install_note_header(self)
        header.get_style_context().add_class("capture-header")
        header.set_custom_title(Gtk.Box())
        title = Gtk.Box(spacing=8, margin_start=6)
        title.add(Gtk.Image.new_from_icon_name("markveil-edit-symbolic", Gtk.IconSize.MENU))
        title.add(Gtk.Label(label="Quick Note"))
        title.get_style_context().add_class("quick-note-title")
        header.pack_start(title)
        self.set_default_size(500, 304)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.binding = NoteBinding(store, on_status=self._status_changed, preserve_cleared=True)
        self._lookup = ThreadPoolExecutor(max_workers=1, thread_name_prefix="quick-note-suggestions")
        self._lookup_job = None
        self._lookup_key = None
        self._dismissed_key = None
        self._earlier_notes = []
        self._destroyed = False
        self._dismissing = False
        self._updating_project = False

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=12)
        self.add(layout)

        destination = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        destination.get_style_context().add_class("quick-destination")
        destination.add(Gtk.Image.new_from_icon_name("markveil-inbox-symbolic", Gtk.IconSize.MENU))
        self.project = Gtk.ComboBoxText()
        self.project.get_accessible().set_name("Project")
        self.project.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
        self.project.get_cells()[0].set_property("max-width-chars", 16)
        self.project.set_tooltip_text("Choose where to save this note")
        destination.add(self.project)
        header.pack_end(destination)

        self.editor = Gtk.TextView(left_margin=16, right_margin=16, top_margin=13, bottom_margin=16,
                                   pixels_above_lines=3, pixels_inside_wrap=4)
        self._title_tag = self.editor.get_buffer().create_tag(
            "note-title", size_points=16.0, weight=Pango.Weight.SEMIBOLD,
        )
        self.editor.get_style_context().add_class("capture-editor")
        self.editor.get_accessible().set_name("Note text")
        self.editor.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.editor)
        composer = Gtk.Box()
        composer.get_style_context().add_class("capture-composer")
        writing_area = Gtk.Overlay()
        writing_area.add(scroll)
        composer.pack_start(writing_area, True, True, 0)
        self.placeholder = Gtk.Label(label="Write a note…", margin_start=16, margin_top=16,
                                     halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.placeholder.get_style_context().add_class("capture-placeholder")
        self.placeholder.get_accessible().set_role(Atk.Role.REDUNDANT_OBJECT)
        writing_area.add_overlay(self.placeholder)
        writing_area.set_overlay_pass_through(self.placeholder, True)
        self.editor.connect("notify::has-focus", self._editor_focus, composer)
        layout.pack_start(composer, True, True, 0)

        footer = Gtk.Box(spacing=10)
        footer.get_style_context().add_class("capture-footer")
        layout.pack_start(footer, False, False, 0)
        self.status_icon = Gtk.Image.new_from_icon_name("markveil-save-symbolic", Gtk.IconSize.MENU)
        self.status_icon.get_style_context().add_class("capture-state")
        footer.add(self.status_icon)
        self.status = Gtk.Label(label="Autosave on", xalign=0, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=38)
        self.status.get_style_context().add_class("capture-status")
        self.status.get_accessible().set_role(Atk.Role.STATUSBAR)
        footer.pack_start(self.status, True, True, 0)
        self.retry = Gtk.Button(label="Retry", relief=Gtk.ReliefStyle.NONE)
        self.retry.set_no_show_all(True)
        self.retry.connect("clicked", self._retry)
        footer.pack_start(self.retry, False, False, 0)
        self.view_earlier = Gtk.Button(label="View earlier note", relief=Gtk.ReliefStyle.NONE)
        self.view_earlier.set_no_show_all(True)
        self.view_earlier.connect("clicked", self._view_earlier)
        footer.pack_start(self.view_earlier, False, False, 0)
        self.save_hint = Gtk.Label(label="Ctrl + Enter", valign=Gtk.Align.CENTER)
        self.save_hint.get_style_context().add_class("capture-key")
        footer.add(self.save_hint)
        done = Gtk.Button.new_with_label("Done")
        done.get_style_context().add_class("suggested-action")
        done.set_tooltip_text("Save and close (Ctrl+Enter or Escape)")
        done.connect("clicked", lambda _button: self.dismiss())
        footer.pack_start(done, False, False, 0)
        self.editor.get_buffer().connect("changed", self._changed)
        self.connect("delete-event", self._delete_event)
        self.connect("key-press-event", self._key_press)
        self.connect("destroy", self._destroy)
        self.status.connect("notify::label", self._update_status_icon)
        self.view_earlier.connect("notify::visible", self._update_status_icon)
        self._populate_projects()
        self.project.connect("changed", self._change_project)

    def _update_status_icon(self, *_args) -> None:
        status = self.status.get_text()
        if status == "Saved":
            icon = "object-select-symbolic"
        elif status in ("Unsaved", "Autosave on"):
            icon = "markveil-save-symbolic"
        else:
            icon = "dialog-warning-symbolic"
        self.status_icon.set_from_icon_name(icon, Gtk.IconSize.MENU)
        self.save_hint.set_visible(icon != "dialog-warning-symbolic" and not self.view_earlier.get_visible())

    def _editor_focus(self, editor: Gtk.TextView, _property, composer: Gtk.Box) -> None:
        style = composer.get_style_context()
        if editor.has_focus():
            style.add_class("capture-composer-focused")
        else:
            style.remove_class("capture-composer-focused")

    def _populate_projects(self) -> None:
        self._updating_project = True
        try:
            self.project.remove_all()
            self.project.append("inbox", "Inbox")
            for project in self.binding.store.list_projects():
                self.project.append(project.id, project.name)
        except OSError as exc:
            self.status.set_text(f"Could not list projects: {exc}")
        finally:
            self.project.append("new", "New project…")
            self.project.set_active_id(self.binding.project_id or "inbox")
            self._updating_project = False

    def _change_project(self, selector: Gtk.ComboBoxText) -> None:
        if self._updating_project:
            return
        choice = selector.get_active_id()
        if choice == "new":
            dialog = Gtk.Dialog(title="New project", transient_for=self, modal=True)
            dialog.get_style_context().add_class("markveil-window")
            dialog.get_style_context().add_class("capture-dialog")
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            create = dialog.add_button("Create", Gtk.ResponseType.ACCEPT)
            create.get_style_context().add_class("suggested-action")
            form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=16)
            label = Gtk.Label(label="Project name", xalign=0)
            label.get_style_context().add_class("capture-field-name")
            entry = Gtk.Entry(activates_default=True)
            entry.get_accessible().set_name("Project name")
            label.set_mnemonic_widget(entry)
            form.add(label)
            form.add(entry)
            dialog.set_default_response(Gtk.ResponseType.ACCEPT)
            dialog.get_content_area().add(form)
            dialog.show_all()
            response = dialog.run()
            name = entry.get_text()
            dialog.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                try:
                    project = self.binding.store.create_project(name)
                    self.binding.set_project(project.id)
                except (OSError, ValueError) as exc:
                    self.status.set_text(f"Could not create project: {exc}")
            self._populate_projects()
        elif not self.binding.set_project(choice if choice != "inbox" else None):
            self._populate_projects()
        self.editor.grab_focus()

    def _changed(self, buffer: Gtk.TextBuffer) -> None:
        self.placeholder.set_visible(buffer.get_char_count() == 0)
        body = buffer.get_text(*buffer.get_bounds(), True)
        # Notes uses the first nonblank line as the title. Keep a pasted paragraph at body size.
        buffer.remove_tag(self._title_tag, *buffer.get_bounds())
        title = re.search(r"(?m)^[^\S\n]*\S[^\n]*", body)
        if title and len(title[0]) <= 100:
            buffer.apply_tag(self._title_tag, buffer.get_iter_at_offset(title.start()),
                             buffer.get_iter_at_offset(title.end()))
        self.binding.edit(body)

    def _status_changed(self, binding: NoteBinding, text: str) -> None:
        self.status.set_text(text or "Autosave on")
        self.retry.set_visible(binding.error is not None)
        if text == "Saved" and binding.note:
            self._suggest(binding)
        else:
            self._clear_suggestions()

    def _clear_suggestions(self) -> None:
        self.view_earlier.hide()
        self._earlier_notes = []
        self._lookup_key = None
        if self._lookup_job is not None:
            self._lookup_job.cancel()
            self._lookup_job = None

    def _suggest(self, binding: NoteBinding) -> None:
        key = (binding.note_id, binding.revision, binding.generation)
        if self._destroyed or self._dismissing or key in (self._lookup_key, self._dismissed_key):
            return
        self._clear_suggestions()
        self._lookup_key = key
        job = self._lookup.submit(binding.store.suggestions, binding.note_id)
        self._lookup_job = job
        job.add_done_callback(lambda result: GLib.idle_add(self._suggested, key, result))

    def _suggested(self, key, job) -> bool:
        if self._destroyed or self._lookup_key != key or self._lookup_job is not job:
            return False
        try:
            self._earlier_notes = job.result()
        except (OSError, CancelledError):
            return False
        self.view_earlier.set_visible(bool(self._earlier_notes))
        return False

    def _view_earlier(self, _button) -> None:
        if not self._earlier_notes:
            return
        notes = self._earlier_notes
        key = self._lookup_key
        dialog = Gtk.Dialog(title="Earlier note", transient_for=self, modal=True)
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.set_default_size(520, 344)
        dialog.add_button("Close", Gtk.ResponseType.CANCEL)
        dialog.add_button("Keep both", Gtk.ResponseType.REJECT)
        append = dialog.add_button("Append dated observation", Gtk.ResponseType.ACCEPT)
        append.get_style_context().add_class("suggested-action")
        fit_dialog_width(dialog)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14)
        dialog.get_content_area().pack_start(content, True, True, 0)
        selector = Gtk.ComboBoxText()
        selector.get_accessible().set_name("Earlier notes")
        for note in notes:
            selector.append_text(f"{note.title} · {note.created_utc[:10]}")
        content.pack_start(selector, False, False, 0)
        selector.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
        preview = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                               left_margin=12, right_margin=12, top_margin=10, bottom_margin=10)
        preview.get_style_context().add_class("capture-note-preview")
        preview.get_accessible().set_name("Earlier note text")
        selector.connect("changed", lambda combo: preview.get_buffer().set_text(notes[combo.get_active()].body))
        selector.set_active(0)
        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("capture-preview-frame")
        scroll.add(preview)
        content.pack_start(scroll, True, True, 0)
        dialog.show_all()
        choice = dialog.run()
        target = notes[selector.get_active()]
        dialog.destroy()
        if self._destroyed or self._lookup_key != key:
            return
        if choice == Gtk.ResponseType.REJECT:
            self._dismissed_key = key
            self._clear_suggestions()
        elif choice == Gtk.ResponseType.ACCEPT:
            try:
                self.binding.store.append_observation(self.binding.note_id, target.id, self.binding.revision)
            except (OSError, ValueError) as exc:
                self.status.set_text(f"Could not append the observation: {exc}")
                return
            self.destroy()

    def _destroy(self, _window) -> None:
        self._destroyed = True
        self._clear_suggestions()
        self._lookup.shutdown(wait=False, cancel_futures=True)
        self.binding.discard()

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
            message_type=Gtk.MessageType.QUESTION, text="Move this note to Trash?",
        )
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.format_secondary_text("You cleared its text. Recover the saved note from Notes → Trash.")
        dialog.add_button("Keep editing", Gtk.ResponseType.CANCEL)
        dialog.add_button("Restore saved text", Gtk.ResponseType.REJECT)
        trash = dialog.add_button("Move to Trash", Gtk.ResponseType.ACCEPT)
        trash.get_style_context().add_class("destructive-action")
        fit_dialog_width(dialog)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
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
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("capture-dialog")
        dialog.add_button("Keep editing", Gtk.ResponseType.CANCEL)
        if current:
            dialog.add_button("Reload saved note", Gtk.ResponseType.REJECT)
        if old.body.strip():
            save = dialog.add_button("Save as a new note", Gtk.ResponseType.ACCEPT)
            save.get_style_context().add_class("suggested-action")
        fit_dialog_width(dialog)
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
            self._populate_projects()
            self.editor.get_buffer().set_text(current.body)
            self._status_changed(self.binding, "Saved")
        else:
            old.discard()
            self.binding = NoteBinding(old.store, on_status=self._status_changed, preserve_cleared=True)
            self.binding.set_project(old.project_id)
            self.binding.edit(old.body)
            if self.binding.close():
                self.destroy()

    def dismiss(self) -> None:
        self._dismissing = True
        try:
            closed = self.binding.close()
        finally:
            self._dismissing = False
        if closed:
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

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        # The desktop action belongs to Studio. Keep Quick Note's separate
        # application ID for reactivating an unfinished capture.
        GLib.set_prgname(APP_ID)
        Gdk.set_program_class(APP_ID)

    def do_activate(self) -> None:
        windows = self.get_windows()
        if windows:
            present_window(windows[0])
            return
        window = QuickNoteWindow(self, self.store)
        present_window(window, show_all=True)
        window.editor.grab_focus()


def run_quick_note(prog: str) -> int:
    return int(QuickNoteApplication().run([prog]))
