"""Review a deleted Inbox note before restoring or removing it permanently."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from mdviewer.controls import ActionMenu, fit_dialog_width, search_field  # noqa: E402
from mdviewer.gtk_styles import install_note_header  # noqa: E402
from mdviewer.notes_store import Note, NoteStore  # noqa: E402


class TrashDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, store: NoteStore) -> None:
        super().__init__(transient_for=parent, title="Trash", modal=True, destroy_with_parent=True)
        self.store = store
        self.restored: Note | None = None
        self._fit_source = 0
        self._wide = False
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        self.set_default_size(514, 446)
        bar = install_note_header(self)
        self.restore = Gtk.Button(label="Restore", valign=Gtk.Align.CENTER)
        self.restore.get_style_context().add_class("suggested-action")
        self.restore.set_tooltip_text("Restore the selected note")
        self.restore.connect("clicked", lambda *_: self._restore())
        self.menu = ActionMenu("Trash actions")
        self.menu.action("Delete permanently…", self._purge)
        bar.pack_start(self.restore)
        bar.pack_end(self.menu)

        area = self.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)
        self.panes = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        area.pack_start(self.panes, True, True, 0)
        notes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.panes.pack1(notes, resize=False, shrink=False)
        self.search = Gtk.SearchEntry(placeholder_text="Search deleted notes")
        self.search.get_style_context().add_class("library-search")
        self.search.get_accessible().set_name("Search deleted notes")
        self.search.connect("search-changed", self._filter)
        notes.pack_start(search_field(self.search), False, False, 0)
        self.model = Gtk.ListStore(str, object, str)
        self.list = Gtk.TreeView(model=self.model, headers_visible=False, enable_search=False, tooltip_column=2)
        self.list.get_style_context().add_class("library-table")
        self.list.get_accessible().set_name("Deleted notes")
        cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, xpad=8, ypad=8)
        self.list.append_column(Gtk.TreeViewColumn("Note", cell, text=0))
        self.list.get_selection().connect("changed", self._preview)
        self.list.connect("row-activated", lambda *_: self._restore())
        list_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=92)
        list_scroll.get_style_context().add_class("library-table-frame")
        list_scroll.add(self.list)
        notes.pack_start(list_scroll, True, True, 0)

        reading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.panes.pack2(reading, resize=True, shrink=False)
        heading = Gtk.Label(label="Note preview", xalign=0)
        heading.get_style_context().add_class("library-heading")
        reading.add(heading)
        self.preview = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                    left_margin=12, right_margin=12, top_margin=10, bottom_margin=10,
                                    pixels_above_lines=2)
        self.preview.get_style_context().add_class("library-text")
        self.preview.get_accessible().set_name("Deleted note preview")
        preview_scroll = Gtk.ScrolledWindow(min_content_height=80)
        preview_scroll.get_style_context().add_class("library-text-frame")
        preview_scroll.add(self.preview)
        reading.pack_start(preview_scroll, True, True, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=46)
        self.status.get_style_context().add_class("library-meta")
        self.status.get_style_context().add_class("library-footer")
        area.pack_start(self.status, False, False, 0)
        self.connect("size-allocate", self._queue_fit)
        self.connect("destroy", self._cancel_fit)
        self.panes.set_position(160)
        self._reload()
        self.show_all()
        self.search.grab_focus()

    def _queue_fit(self, *_):
        if not self._fit_source:
            self._fit_source = GLib.idle_add(self._fit_panes)

    def _fit_panes(self):
        self._fit_source = 0
        wide = self.get_size()[0] >= 630
        if wide != self._wide:
            self._wide = wide
            self.panes.set_orientation(Gtk.Orientation.HORIZONTAL if wide else Gtk.Orientation.VERTICAL)
            self.panes.set_position(250 if wide else 160)
        return GLib.SOURCE_REMOVE

    def _cancel_fit(self, *_):
        if self._fit_source:
            GLib.source_remove(self._fit_source)
            self._fit_source = 0

    def _reload(self, error: str = "") -> None:
        try:
            self.notes = self.store.list_trash()
        except OSError as exc:
            self.notes = []
            error = f"Could not read Trash. {exc}"
        self._filter()
        if error:
            self.status.set_text(error)

    def _filter(self, *_args) -> None:
        self.model.clear()
        needle = self.search.get_text().strip().casefold()
        for note in self.notes:
            if not needle or needle in note.body.casefold():
                self.model.append([note.title, note, GLib.markup_escape_text(note.title)])
        if len(self.model):
            self.list.get_selection().select_path(0)
        self._preview()
        self.status.set_text("Notes stay here until you delete them permanently." if len(self.model)
                             else "No matching notes." if self.notes else "Trash is empty.")

    def _selected(self) -> Note | None:
        model, row = self.list.get_selection().get_selected()
        return model[row][1] if row is not None else None

    def _preview(self, *_args) -> None:
        note = self._selected()
        self.restore.set_sensitive(note is not None)
        self.menu.set_sensitive(note is not None)
        self.preview.get_buffer().set_text(note.body if note else "")

    def _restore(self) -> None:
        note = self._selected()
        if note:
            try:
                self.restored = self.store.restore(note.id, note.revision)
            except OSError as exc:
                self._reload(str(exc))
            else:
                self.response(Gtk.ResponseType.ACCEPT)

    def _purge(self) -> None:
        note = self._selected()
        if not note:
            return
        confirm = Gtk.MessageDialog(transient_for=self, modal=True, destroy_with_parent=True,
                                    message_type=Gtk.MessageType.WARNING,
                                    text="Delete this note permanently?")
        confirm.get_style_context().add_class("markveil-window")
        confirm.get_style_context().add_class("library-window")
        confirm.format_secondary_text(
            f"“{note.title}” and its saved source details will be removed. You cannot undo this.",
        )
        confirm.add_button("Cancel", Gtk.ResponseType.CANCEL)
        remove = confirm.add_button("Delete permanently", Gtk.ResponseType.ACCEPT)
        remove.get_style_context().add_class("destructive-action")
        fit_dialog_width(confirm)
        confirm.set_default_response(Gtk.ResponseType.CANCEL)
        response = confirm.run()
        confirm.destroy()
        if response == Gtk.ResponseType.ACCEPT:
            try:
                self.store.purge(note.id, note.revision)
            except OSError as exc:
                self._reload(str(exc))
            else:
                self._reload()
