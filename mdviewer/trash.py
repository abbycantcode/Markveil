"""Review a deleted Inbox note before restoring or removing it permanently."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402

from mdviewer.controls import ActionMenu  # noqa: E402
from mdviewer.gtk_styles import install_note_header  # noqa: E402
from mdviewer.notes_store import Note, NoteStore  # noqa: E402


class TrashDialog(Gtk.Dialog):
    def __init__(self, parent: Gtk.Window, store: NoteStore) -> None:
        super().__init__(transient_for=parent, title="Trash", modal=True, destroy_with_parent=True)
        self.store = store
        self.restored: Note | None = None
        self.get_style_context().add_class("markveil-window")
        self.set_default_size(490, 445)
        bar = install_note_header(self)
        self.restore = Gtk.Button(label="Restore", relief=Gtk.ReliefStyle.NONE)
        self.restore.connect("clicked", lambda *_: self._restore())
        self.menu = ActionMenu("Trash actions")
        self.menu.action("Delete permanently…", self._purge)
        bar.pack_start(self.restore)
        bar.pack_end(self.menu)

        area = self.get_content_area()
        area.set_border_width(12)
        area.set_spacing(8)
        self.search = Gtk.SearchEntry(placeholder_text="Search deleted notes")
        self.search.get_accessible().set_name("Search deleted notes")
        self.search.connect("search-changed", self._filter)
        area.pack_start(self.search, False, False, 0)
        self.model = Gtk.ListStore(str, object)
        self.list = Gtk.TreeView(model=self.model, headers_visible=False)
        self.list.get_accessible().set_name("Deleted notes")
        cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=6)
        self.list.append_column(Gtk.TreeViewColumn("Note", cell, text=0))
        self.list.get_selection().connect("changed", self._preview)
        self.list.connect("row-activated", lambda *_: self._restore())
        self.preview = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                    left_margin=8, right_margin=8, top_margin=8, bottom_margin=8)
        self.preview.get_accessible().set_name("Deleted note preview")
        for child in (self.list, self.preview):
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.get_style_context().add_class("results-frame")
            scroll.add(child)
            area.pack_start(scroll, True, True, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, max_width_chars=46)
        self.status.get_style_context().add_class("muted-label")
        area.pack_start(self.status, False, False, 0)
        self._reload()
        self.show_all()
        self.search.grab_focus()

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
                self.model.append([note.title, note])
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
                                    text=f"Delete “{note.title}” permanently?")
        confirm.format_secondary_text("This removes the note and its saved source details. You cannot undo it.")
        confirm.add_button("Cancel", Gtk.ResponseType.CANCEL)
        remove = confirm.add_button("Delete permanently", Gtk.ResponseType.ACCEPT)
        remove.get_style_context().add_class("destructive-action")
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
