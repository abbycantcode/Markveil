"""Select Studio documents to park or a saved group to resume."""

from __future__ import annotations

from datetime import datetime

import gi

from mdviewer.controls import fit_dialog_width
from mdviewer.gtk_styles import install_note_header

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402


class ParkDocumentsDialog(Gtk.Dialog):
    def __init__(self, parent, tabs, *, unavailable_reason, save_copy):
        super().__init__(title="Park documents", transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        install_note_header(self)
        self.set_default_size(552, 480)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self.confirm = self.add_button("Park", Gtk.ResponseType.ACCEPT)
        self.confirm.get_style_context().add_class("suggested-action")
        fit_dialog_width(self)
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.rows = []
        self._unavailable_reason = unavailable_reason
        self._save_copy = save_copy

        area = self.get_content_area()
        area.set_border_width(14)
        area.set_spacing(10)
        self.group_name = self._entry(area, "Group name")
        self.next_step = self._entry(area, "Next step (optional)")
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        title = Gtk.Label(label="Documents", xalign=0)
        title.get_style_context().add_class("library-heading")
        heading.add(title)
        help_text = Gtk.Label(label="Selected documents will close after parking.", xalign=0, wrap=True,
                              wrap_mode=Pango.WrapMode.WORD_CHAR)
        help_text.get_style_context().add_class("library-meta")
        heading.add(help_text)
        area.pack_start(heading, False, False, 0)
        scroll = Gtk.ScrolledWindow(overlay_scrolling=False)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.get_style_context().add_class("library-fields")
        self.documents = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll.add(self.documents)
        area.pack_start(scroll, True, True, 0)
        for tab in tabs:
            self._add_tab(tab)
        self.group_name.connect("changed", self._update_confirmation)
        self._update_confirmation()
        self.show_all()
        self.group_name.grab_focus()

    def _entry(self, area, label):
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        entry = Gtk.Entry()
        entry.get_accessible().set_name(label)
        entry.set_activates_default(True)
        caption = Gtk.Label(label=label, xalign=0)
        caption.get_style_context().add_class("library-label")
        caption.set_mnemonic_widget(entry)
        field.add(caption)
        field.add(entry)
        area.pack_start(field, False, False, 0)
        return entry

    def _add_tab(self, tab):
        if any(existing is tab for _, existing in self.rows):
            return
        reason = self._unavailable_reason(tab)
        name = tab.display_name
        if reason:
            detail = reason
        else:
            number = len(self.rows) + 1
            if tab.current_file:
                context = tab.current_file
            elif tab.note_binding:
                context = "Inbox"
            else:
                # A short excerpt distinguishes two identically named drafts.
                preview = tab.get_text()[:240]
                context = next((line.strip()[:72] for line in preview.splitlines() if line.strip()), "Draft")
            detail = f"{context} · Tab {number}"
        row = Gtk.Box(spacing=6)
        row.get_style_context().add_class("library-field-row")
        checkbox = Gtk.CheckButton()
        checkbox.get_accessible().set_name(f"Park {name} · {detail}")
        checkbox.set_sensitive(not reason)
        checkbox.set_active(not reason)
        checkbox.set_tooltip_text(f"{name}\n{detail}")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        title = Gtk.Label(label=name, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        text.add(title)
        caption = Gtk.Label(label=detail, xalign=0)
        if reason:
            caption.set_line_wrap(True)
            caption.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        else:
            caption.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        caption.get_style_context().add_class("library-meta")
        text.add(caption)
        checkbox.add(text)
        row.pack_start(checkbox, True, True, 0)
        if reason:
            copy = Gtk.Button(label="Save a copy…", relief=Gtk.ReliefStyle.NONE, valign=Gtk.Align.CENTER)
            copy.get_accessible().set_name(f"Save a copy of {name}")
            copy.connect("clicked", self._copy_tab, tab)
            row.pack_end(copy, False, False, 0)
        self.rows.append((checkbox, tab))
        checkbox.connect("toggled", self._update_confirmation)
        self.documents.pack_start(row, False, False, 0)
        row.show_all()

    def _copy_tab(self, button, original):
        copied = self._save_copy(original, self)
        if copied is not None:
            self._add_tab(copied)
            button.set_sensitive(False)
            self._update_confirmation()

    def _update_confirmation(self, *_):
        tabs, name, _ = self.get_selection()
        count = len(tabs)
        self.confirm.set_label(f"Park {count} {'document' if count == 1 else 'documents'}")
        self.confirm.set_sensitive(bool(count and name))

    def get_selection(self):
        selected = [tab for checkbox, tab in self.rows if checkbox.get_active() and checkbox.get_sensitive()]
        return selected, self.group_name.get_text().strip(), self.next_step.get_text().strip()


class ResumeWorkDialog(Gtk.Dialog):
    def __init__(self, parent, groups):
        super().__init__(title="Resume work", transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        install_note_header(self)
        self.set_default_size(594, 344)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        confirm = self.add_button("Resume", Gtk.ResponseType.ACCEPT)
        confirm.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        area = self.get_content_area()
        area.set_border_width(14)

        self.model = Gtk.ListStore(str, str, str, str, int, str, str, str)
        for group in groups:
            parked = datetime.fromisoformat(group.parked_utc).astimezone().strftime("%Y-%m-%d %H:%M")
            name = GLib.markup_escape_text(group.name)
            next_step = GLib.markup_escape_text(group.next_step)
            documents = f"{group.member_count} {'document' if group.member_count == 1 else 'documents'}"
            main = f"<b>{name}</b>"
            if next_step:
                main += f"\n{next_step}"
            when = f'<span font="9">{parked}\n{documents}</span>'
            tooltip = "\n".join(filter(None, (name, next_step, parked, documents)))
            self.model.append((group.id, group.name, group.next_step, parked, group.member_count,
                               main, when, tooltip))
        self.list = Gtk.TreeView(model=self.model, tooltip_column=7, search_column=1)
        self.list.get_style_context().add_class("library-table")
        self.list.get_accessible().set_name("Parked groups")
        group_renderer = Gtk.CellRendererText(xpad=9, ypad=8, ellipsize=Pango.EllipsizeMode.END)
        group_column = Gtk.TreeViewColumn("Group", group_renderer, markup=5)
        group_column.set_expand(True)
        group_column.set_resizable(True)
        self.list.append_column(group_column)
        meta_renderer = Gtk.CellRendererText(xpad=9, ypad=8)
        meta_column = Gtk.TreeViewColumn("Last parked", meta_renderer, markup=6)
        meta_column.set_resizable(True)
        self.list.append_column(meta_column)
        if len(self.model):
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            scroll.get_style_context().add_class("library-table-frame")
            scroll.add(self.list)
            area.pack_start(scroll, True, True, 0)
            selection = self.list.get_selection()
            selection.set_mode(Gtk.SelectionMode.BROWSE)
            selection.select_path(0)
            self.list.connect("row-activated", lambda *_: self.response(Gtk.ResponseType.ACCEPT))
        else:
            empty = Gtk.Label(label="No parked work yet.")
            empty.get_style_context().add_class("library-meta")
            area.pack_start(empty, True, True, 0)
            confirm.set_sensitive(False)
        self.show_all()
        if len(self.model):
            self.list.grab_focus()

    def get_selected_id(self):
        model, row = self.list.get_selection().get_selected()
        return model[row][0] if row else None


def choose_park_documents(parent, tabs, *, unavailable_reason, save_copy):
    dialog = ParkDocumentsDialog(parent, tabs, unavailable_reason=unavailable_reason, save_copy=save_copy)
    try:
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            return dialog.get_selection()
    finally:
        dialog.destroy()
    return None


def choose_resume_work(parent, groups):
    dialog = ResumeWorkDialog(parent, groups)
    try:
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            return dialog.get_selected_id()
    finally:
        dialog.destroy()
    return None
