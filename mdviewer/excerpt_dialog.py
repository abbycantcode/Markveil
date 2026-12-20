"""Review an exact quotation, its source, and the note that will receive it."""

from __future__ import annotations

import gi

from mdviewer.gtk_styles import install_note_header

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402


class ExcerptDialog(Gtk.Dialog):
    def __init__(self, parent, excerpt, notes):
        super().__init__(title="Add selection to note", transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self.set_default_size(544, 440)
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        install_note_header(self)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        accept = self.add_button("Add to note", Gtk.ResponseType.ACCEPT)
        accept.get_style_context().add_class("suggested-action")
        content = self.get_content_area()
        content.set_border_width(14)
        content.set_spacing(12)

        source = excerpt.source_path or excerpt.source_label
        if excerpt.start_line is not None:
            source += f" · Line {excerpt.start_line}"
            if excerpt.end_line and excerpt.end_line != excerpt.start_line:
                source += f"–{excerpt.end_line}"
        elif excerpt.heading:
            source += f" · {excerpt.heading}"
        source_label = Gtk.Label(label=source, xalign=0, selectable=True,
                                 ellipsize=Pango.EllipsizeMode.MIDDLE)
        source_label.get_style_context().add_class("library-meta")
        source_label.set_tooltip_text(source)
        content.pack_start(source_label, False, False, 0)
        quotation, quote = self._text_area("Quotation", editable=False, minimum_height=66)
        content.pack_start(quotation, True, True, 0)
        quote.get_buffer().set_text(excerpt.quote)
        observation, self.observation = self._text_area(
            "Your observation (optional)", editable=True, minimum_height=92,
        )
        content.pack_start(observation, True, True, 0)

        destination_row = Gtk.Box(spacing=10)
        destination_label = Gtk.Label(label="Destination", xalign=0)
        destination_label.get_style_context().add_class("library-label")
        destination_row.add(destination_label)
        self.destination = Gtk.ComboBoxText()
        self.destination.get_cells()[0].props.ellipsize = Pango.EllipsizeMode.END
        self.destination.get_accessible().set_name("Destination note")
        destination_label.set_mnemonic_widget(self.destination)
        destination_row.pack_start(self.destination, True, True, 0)
        content.pack_start(destination_row, False, False, 0)
        self.destination_preview, self.destination_text = self._text_area(
            "Current destination text", editable=False, minimum_height=66,
        )
        self.destination_preview.show_all()
        self.destination_preview.set_no_show_all(True)
        content.pack_start(self.destination_preview, True, True, 0)
        self.destination.connect("changed", self._destination_changed)
        self.message = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.message.get_style_context().add_class("library-error")
        self.message.get_accessible().set_name("Excerpt status")
        self.message.set_no_show_all(True)
        self.message.connect("notify::label", lambda label, _: label.set_visible(bool(label.get_text())))
        content.pack_start(self.message, False, False, 0)
        self.set_notes(notes)
        self.show_all()
        self._destination_changed(self.destination)
        self.observation.grab_focus()

    def _text_area(self, label, *, editable, minimum_height):
        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        text = Gtk.TextView(editable=editable, cursor_visible=editable,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                            top_margin=8, bottom_margin=8, pixels_above_lines=2)
        text.get_style_context().add_class("library-text")
        text.get_accessible().set_name(label)
        scroll = Gtk.ScrolledWindow(min_content_height=minimum_height)
        scroll.get_style_context().add_class("library-text-frame")
        scroll.add(text)
        heading = Gtk.Label(label=label, xalign=0)
        heading.get_style_context().add_class("library-label")
        heading.set_mnemonic_widget(text)
        group.add(heading)
        group.pack_start(scroll, True, True, 0)
        return group, text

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
        self.destination_preview.set_visible(note is not None)
        combo.set_tooltip_text(combo.get_active_text())

    def get_observation(self):
        buffer = self.observation.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), True)
