"""Select Studio documents to park or a saved group to resume."""

from __future__ import annotations

from datetime import datetime

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402


class ParkDocumentsDialog(Gtk.Dialog):
    def __init__(self, parent, tabs, *, unavailable_reason, save_copy):
        super().__init__(title="Park documents", transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self.get_style_context().add_class("markveil-window")
        self.set_default_size(570, 430)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self.confirm = self.add_button("Park", Gtk.ResponseType.ACCEPT)
        self.confirm.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        self.rows = []
        self._unavailable_reason = unavailable_reason
        self._save_copy = save_copy

        area = self.get_content_area()
        area.set_border_width(12)
        area.set_spacing(8)
        self.group_name = self._entry(area, "Group name")
        self.next_step = self._entry(area, "Next step (optional)")
        area.pack_start(Gtk.Label(label="Selected documents will close after parking.", xalign=0),
                        False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.documents = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroll.add(self.documents)
        area.pack_start(scroll, True, True, 0)
        for tab in tabs:
            self._add_tab(tab)
        self.group_name.connect("changed", self._update_confirmation)
        self._update_confirmation()
        self.show_all()
        self.group_name.grab_focus()

    def _entry(self, area, label):
        entry = Gtk.Entry()
        entry.get_accessible().set_name(label)
        entry.set_activates_default(True)
        caption = Gtk.Label(label=label, xalign=0)
        caption.set_mnemonic_widget(entry)
        area.pack_start(caption, False, False, 0)
        area.pack_start(entry, False, False, 0)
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
        checkbox = Gtk.CheckButton()
        checkbox.get_accessible().set_name(f"Park {name} · {detail}")
        checkbox.set_sensitive(not reason)
        checkbox.set_active(not reason)
        checkbox.set_tooltip_text(f"{name}\n{detail}")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for value in (name, detail):
            label = Gtk.Label(label=value, xalign=0)
            label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            if value == detail:
                label.get_style_context().add_class("dim-label")
            text.add(label)
        checkbox.add(text)
        row.pack_start(checkbox, True, True, 0)
        if reason:
            copy = Gtk.Button.new_with_label("Save a copy…")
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
        self.set_default_size(670, 310)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        confirm = self.add_button("Resume", Gtk.ResponseType.ACCEPT)
        confirm.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        area = self.get_content_area()
        area.set_border_width(12)

        self.model = Gtk.ListStore(str, str, str, str, int)
        for group in groups:
            parked = datetime.fromisoformat(group.parked_utc).astimezone().strftime("%Y-%m-%d %H:%M")
            self.model.append((group.id, group.name, group.next_step, parked, group.member_count))
        self.list = Gtk.TreeView(model=self.model)
        self.list.get_accessible().set_name("Parked groups")
        for index, (label, width) in enumerate((("Group", 120), ("Next step", 180),
                                               ("Last parked", 135), ("Documents", 88)), 1):
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(label, renderer, text=index)
            column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            column.set_fixed_width(width)
            column.set_resizable(True)
            column.set_expand(index in (1, 2))
            self.list.append_column(column)
        if len(self.model):
            scroll = Gtk.ScrolledWindow()
            scroll.add(self.list)
            area.pack_start(scroll, True, True, 0)
            selection = self.list.get_selection()
            selection.set_mode(Gtk.SelectionMode.BROWSE)
            selection.select_path(0)
            self.list.connect("row-activated", lambda *_: self.response(Gtk.ResponseType.ACCEPT))
        else:
            area.pack_start(Gtk.Label(label="No parked work yet."), True, True, 0)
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
