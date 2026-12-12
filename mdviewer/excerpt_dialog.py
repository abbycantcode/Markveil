"""Review an exact quotation, its source, and the note that will receive it."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402


class ExcerptDialog(Gtk.Dialog):
    def __init__(self, parent, excerpt, notes):
        super().__init__(title="Add selection to note", transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self.set_default_size(560, 480)
        self.get_style_context().add_class("markveil-window")
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        accept = self.add_button("Add to note", Gtk.ResponseType.ACCEPT)
        accept.get_style_context().add_class("suggested-action")
        content = self.get_content_area()
        content.set_border_width(16)
        content.set_spacing(8)

        source = excerpt.source_path or excerpt.source_label
        if excerpt.start_line is not None:
            source += f" · Line {excerpt.start_line}"
            if excerpt.end_line and excerpt.end_line != excerpt.start_line:
                source += f"–{excerpt.end_line}"
        elif excerpt.heading:
            source += f" · {excerpt.heading}"
        content.add(Gtk.Label(label=source, xalign=0, selectable=True, wrap=True))
        quote = self._text_area(content, "Quotation", editable=False)
        quote.get_buffer().set_text(excerpt.quote)
        self.observation = self._text_area(content, "Your observation (optional)", editable=True)

        self.destination = Gtk.ComboBoxText()
        self.destination.get_accessible().set_name("Destination note")
        content.add(self.destination)
        self.destination_text = self._text_area(content, "Current destination text", editable=False)
        self.destination.connect("changed", self._destination_changed)
        self.message = Gtk.Label(xalign=0, wrap=True)
        self.message.get_accessible().set_name("Excerpt status")
        content.add(self.message)
        self.set_notes(notes)
        self.show_all()
        self._destination_changed(self.destination)
        self.observation.grab_focus()

    def _text_area(self, content, label, *, editable):
        text = Gtk.TextView(editable=editable, cursor_visible=editable,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                            top_margin=8, bottom_margin=8)
        text.get_accessible().set_name(label)
        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("results-frame")
        scroll.set_min_content_height(52)
        scroll.add(text)
        heading = Gtk.Label(label=label, xalign=0)
        heading.get_style_context().add_class("sidebar-section-title")
        heading.set_mnemonic_widget(text)
        content.pack_start(heading, False, False, 0)
        content.pack_start(scroll, True, True, 0)
        return text

    def set_notes(self, notes):
        selected = self.destination.get_active_id()
        self.notes = {note.id: note for note in notes}
        self.destination.remove_all()
        self.destination.append("new", "Create new Inbox note")
        for note in self.notes.values():
            self.destination.append(note.id, f"{note.title} · {note.updated_utc[:10]}")
        self.destination.set_active_id(selected if selected in self.notes else "new")

    def _destination_changed(self, combo):
        note = self.notes.get(combo.get_active_id())
        self.destination_text.get_buffer().set_text(note.body if note else "")

    def get_observation(self):
        buffer = self.observation.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), True)
