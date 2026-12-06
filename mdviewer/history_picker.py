"""Searchable native clipboard history picker."""

from __future__ import annotations

from typing import TYPE_CHECKING

from gi.repository import Atk, Gdk, GLib, Gtk, Pango

from mdviewer.history import HistoryEntry, HistoryLimits
from mdviewer.history_shortcut import is_gnome, set_gnome_shortcut

if TYPE_CHECKING:
    from mdviewer.history_app import HistoryApplication


class Picker(Gtk.ApplicationWindow):
    def __init__(self, app: HistoryApplication) -> None:
        super().__init__(application=app, title="Markveil Clipboard History", icon_name="markveil")
        self.app = app
        self.set_default_size(580, 460)
        self.connect("key-press-event", self._window_key)
        self.connect("destroy", self._cancel_refresh)
        self._refresh_source = 0
        self._preview_entry: HistoryEntry | None = None

        self.pages = Gtk.Stack()
        self.add(self.pages)
        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        self.pages.add_named(layout, "history")
        self.mode = Gtk.Label(xalign=0, wrap=True)
        layout.pack_start(self.mode, False, False, 0)

        controls = Gtk.Box(spacing=6)
        layout.pack_start(controls, False, False, 0)
        self.enable = self._button(controls, "Enable Capture", self._toggle_capture)
        self.pause = self._button(controls, "Pause", self.app.toggle_pause)
        self.pause.set_no_show_all(True)
        self.capture = self._button(controls, "Capture Current", self.app.capture_current)
        self.retry = self._button(controls, "Retry Observation", self.app.retry)
        self.retry.set_no_show_all(True)
        self._button(controls, "Limits…", self._show_limits)

        current_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        layout.pack_start(current_box, False, False, 0)
        title = Gtk.Label(label="Current clipboard", xalign=0)
        title.get_style_context().add_class("heading")
        current_box.pack_start(title, False, False, 0)
        self.current = Gtk.Label(xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END)
        current_box.pack_start(self.current, False, False, 0)

        self.search = Gtk.SearchEntry(placeholder_text="Search clipboard history")
        self.search.get_accessible().set_name("Search clipboard history")
        self.search.set_max_length(1024)
        self.search.connect("changed", lambda _entry: self.schedule_refresh())
        self.search.connect("key-press-event", self._search_key)
        self.search.connect("activate", self._activate_search)
        layout.pack_start(self.search, False, False, 0)

        self.rows = Gtk.ListStore(str, str, object)
        self.results = Gtk.TreeView(
            model=self.rows, headers_visible=True, activate_on_single_click=True,
        )
        accessible = self.results.get_accessible()
        accessible.set_name("Clipboard entries")
        accessible.set_description("Click an entry or press Enter to copy it. Press Space to preview the selected entry.")
        self.results.connect("row-activated", self._activate_row)
        self.results.connect("key-press-event", self._results_key)
        self.results.get_selection().connect("changed", self._selection_changed)
        preview = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=6)
        preview_column = Gtk.TreeViewColumn("Click text to copy", preview, text=0)
        preview_column.set_expand(True)
        self.results.append_column(preview_column)
        self.results.append_column(Gtk.TreeViewColumn("Source", Gtk.CellRendererText(), text=1))
        preview_link = Gtk.CellRendererText(text="Preview", underline=Pango.Underline.SINGLE, xpad=9)
        self.preview_column = Gtk.TreeViewColumn("", preview_link)
        self.results.append_column(self.preview_column)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, shadow_type=Gtk.ShadowType.IN)
        scroll.add(self.results)
        layout.pack_start(scroll, True, True, 0)

        self.state = Gtk.Label(xalign=0, wrap=True)
        self.state.get_accessible().set_role(Atk.Role.STATUSBAR)
        layout.pack_start(self.state, False, False, 0)
        actions = Gtk.Box(spacing=6)
        layout.pack_start(actions, False, False, 0)
        self.restore = self._button(actions, "Copy to Clipboard", self._restore_selected)
        self.restore.get_style_context().add_class("suggested-action")
        self.studio = self._button(actions, "Open in Markveil", self._open_selected)
        self.remove = self._button(actions, "Remove", self._remove_selected)
        self.clear = self._button(actions, "Clear History…", self._confirm_clear)
        shortcut = Gtk.Label(label="Shortcut command: mdv --clipboard-history", xalign=0, selectable=True)
        shortcut.get_style_context().add_class("dim-label")
        shortcut_row = Gtk.Box(spacing=8)
        layout.pack_start(shortcut_row, False, False, 0)
        shortcut_row.pack_start(shortcut, True, True, 0)
        if is_gnome():
            self._button(shortcut_row, "Set Super+V…", self._set_shortcut)
        self._build_preview()

    def _build_preview(self) -> None:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        self.pages.add_named(page, "preview")
        controls = Gtk.Box(spacing=8)
        page.pack_start(controls, False, False, 0)
        self.preview_back = self._button(controls, "Back to History", self._close_preview)
        copy = self._button(controls, "Copy to Clipboard", self._copy_preview)
        copy.get_style_context().add_class("suggested-action")

        self.preview_text = Gtk.TextView(
            editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=10, right_margin=10, top_margin=8, bottom_margin=8,
        )
        self.preview_text.get_accessible().set_name("Full clipboard text")
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.add(self.preview_text)
        page.pack_start(scroll, True, True, 0)

        self.preview_status = Gtk.Label(xalign=0, wrap=True)
        self.preview_status.set_no_show_all(True)
        self.preview_status.get_accessible().set_role(Atk.Role.STATUSBAR)
        page.pack_start(self.preview_status, False, False, 0)

    def focus_search(self) -> None:
        if self._preview_entry is not None:
            self._close_preview()
        self.search.grab_focus()

    @staticmethod
    def _button(box: Gtk.Box, label: str, action) -> Gtk.Button:
        button = Gtk.Button(label=label)
        button.connect("clicked", lambda _button: action())
        box.pack_start(button, False, False, 0)
        return button

    def schedule_refresh(self) -> None:
        if not self._refresh_source:
            self._refresh_source = GLib.timeout_add(75, self._refresh_on_timeout)

    def _refresh_on_timeout(self) -> bool:
        self._refresh_source = 0
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _cancel_refresh(self, *_args) -> None:
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0

    def refresh(self) -> None:
        self._cancel_refresh()
        if self._preview_entry is not None and self.app.history.find(self._preview_entry.text) is None:
            self._close_preview()
        prior = self._selected()
        matches = self.app.history.search(self.search.get_text())
        displayed = [row[2] for row in self.rows]
        if displayed != matches:
            self.rows.clear()
            selected_path = None
            for entry in matches:
                item = self.rows.append((entry.preview, entry.source, entry))
                if prior is not None and prior.text == entry.text:
                    selected_path = self.rows.get_path(item)
            if matches:
                selection = selected_path or Gtk.TreePath.new_from_indices([0])
                self.results.set_cursor(selection, None, False)
        enabled = self.app.preferences.enabled
        if self.app.observing:
            label = f"Capturing plain text in this {self.app.capture_platform} session."
        elif enabled and self.app.paused:
            label = "Capture paused. Existing items are available."
        elif self.app.capture_error:
            label = self.app.capture_error + " Use Clipboard Studio for manual capture."
        else:
            label = "Capture is off. Explicit Studio captures appear here as manual entries."
        if enabled and self.app.capture_available and not self.app.lock_known:
            label += " Screen lock detection is unavailable."
        self.mode.set_text(label)
        self.enable.set_label("Disable Capture…" if enabled else "Enable Capture…")
        self.pause.set_visible(enabled and self.app.capture_available)
        self.pause.set_label("Resume" if self.app.paused else "Pause")
        self.retry.set_visible(bool(self.app.capture_error) or self.app.disable_pending)
        self.retry.set_label("Retry Saving Opt-Out" if self.app.disable_pending else "Retry Observation")
        self.capture.set_label(
            "Capture Current" if enabled and self.app.capture_available else "Capture in Studio"
        )
        if self.app.current:
            self.current.set_text(self.app.current.preview)
        else:
            self.current.set_text("No current text in History.")
        total = len(self.app.history.entries)
        self.clear.set_sensitive(bool(total) or self.app.capture is not None)
        if self.search.get_text():
            summary = f"{len(matches)} of {total} entries" if matches else f"No search matches · {total} entries"
        else:
            summary = f"{total} entries" if total else "History is empty."
        self.state.set_text("  ".join(filter(None, (summary, self.app.status))))
        self._selection_changed(self.results.get_selection())

    def _selected(self) -> HistoryEntry | None:
        model, row = self.results.get_selection().get_selected()
        return model.get_value(row, 2) if row is not None else None

    def _selection_changed(self, _selection) -> None:
        selected = self._selected() is not None
        for button in (self.restore, self.studio, self.remove):
            button.set_sensitive(selected)

    def _activate_row(self, _view, path, column) -> None:
        entry = self.rows[path][2]
        if column == self.preview_column:
            self.results.set_cursor(path, self.results.get_column(0), False)
            self._show_preview(entry)
        else:
            self.app.restore(entry)

    def _results_key(self, _widget, event) -> bool:
        if event.keyval != Gdk.KEY_space or event.state & Gtk.accelerator_get_default_mod_mask():
            return False
        entry = self._selected()
        if entry is not None:
            self._show_preview(entry)
        return True

    def _show_preview(self, entry: HistoryEntry) -> None:
        entry = self.app.history.find(entry.text)
        if entry is None:
            self.app.report("This entry is no longer in history.")
            return
        self._preview_entry = entry
        self.preview_text.get_buffer().set_text(entry.text)
        self.preview_status.hide()
        self.pages.set_visible_child_name("preview")
        self.preview_text.grab_focus()

    def _close_preview(self) -> None:
        self._preview_entry = None
        self.preview_text.get_buffer().set_text("")
        self.pages.set_visible_child_name("history")
        self.results.grab_focus()

    def _copy_preview(self) -> None:
        if self._preview_entry is not None:
            self.app.restore(self._preview_entry)
            if self.app.picker is self:
                self.preview_status.set_text(self.app.status or "Could not copy this entry.")
                self.preview_status.show()

    def _restore_selected(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.app.restore(entry)

    def _open_selected(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.app.open_in_studio(entry)

    def _remove_selected(self) -> None:
        entry = self._selected()
        if entry is not None:
            self.app.remove(entry)

    def _window_key(self, _widget, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            if self._preview_entry is None:
                self.destroy()
            else:
                self._close_preview()
            return True
        return False

    def _activate_search(self, _entry) -> None:
        self.refresh()
        self._restore_selected()

    def _search_key(self, _widget, event) -> bool:
        if event.keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        self.refresh()
        model, row = self.results.get_selection().get_selected()
        if row is not None:
            index = model.get_path(row).get_indices()[0]
            offset = 1 if event.keyval == Gdk.KEY_Down else -1
            next_index = min(max(0, index + offset), len(model) - 1)
            self.results.set_cursor(Gtk.TreePath.new_from_indices([next_index]), None, False)
        return True

    def _confirmation(self, title: str, detail: str, label: str, action) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, destroy_with_parent=True, text=title,
            message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.CANCEL,
        )
        dialog.format_secondary_text(detail)
        dialog.add_button(label, Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(_dialog, response) -> None:
            dialog.destroy()
            if response == Gtk.ResponseType.OK:
                action()

        dialog.connect("response", respond)
        dialog.show_all()

    def _toggle_capture(self) -> None:
        if self.app.preferences.enabled:
            self._confirmation(
                "Disable background capture?",
                "This clears clipboard history for this session. Your current clipboard stays available.",
                "Disable and Clear", lambda: self.app.set_enabled(False),
            )
            return
        limits = self.app.history.limits
        self._confirmation(
            "Enable clipboard capture?",
            f"Markveil keeps up to {limits.count:,} items of {limits.size_kib:,} KiB each "
            "in memory for this session, up to 16 MiB total. Ordinary clipboard text can include "
            "passwords or other private information. Recognized exclusion hints are skipped. "
            "Use Pause before copying private text. This preference applies to future logins.",
            "Enable Capture", lambda: self.app.set_enabled(True),
        )

    def _set_shortcut(self) -> None:
        result = set_gnome_shortcut(replace_custom=True)
        self.app.report(result.message)
        if result.can_reassign_notifications:
            self._confirmation(
                "Use Super+V for Clipboard History?",
                "GNOME Notifications will keep its other configured keyboard shortcuts.",
                "Use Super+V", lambda: self.app.report(
                    set_gnome_shortcut(reassign_notifications=True, replace_custom=True).message
                ),
            )

    def _confirm_clear(self) -> None:
        self._confirmation(
            "Clear this session’s history?", "Your current clipboard stays available.",
            "Clear History", self.app.clear,
        )

    def _show_limits(self) -> None:
        dialog = Gtk.Dialog(
            title="Clipboard History Limits", transient_for=self, modal=True, destroy_with_parent=True,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Apply", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        body = dialog.get_content_area()
        grid = Gtk.Grid(row_spacing=8, column_spacing=12, margin=12)
        body.add(grid)
        limits = self.app.history.limits
        count = self._limit_field(grid, 0, "Entry count (1–1,000)", limits.count)
        size = self._limit_field(grid, 1, "Item size in KiB (1–1,024)", limits.size_kib)
        budget = Gtk.Label(
            label="History keeps up to 16 MiB of text. Large entries can fill it before the count limit.",
            max_width_chars=58, wrap=True, xalign=0,
        )
        grid.attach(budget, 0, 2, 2, 1)
        error = Gtk.Label(wrap=True, xalign=0)
        error.get_accessible().set_role(Atk.Role.STATUSBAR)
        grid.attach(error, 0, 3, 2, 1)

        def respond(_dialog, response) -> None:
            if response != Gtk.ResponseType.OK:
                dialog.destroy()
                return
            try:
                text_count = count.get_text().strip()
                text_size = size.get_text().strip()
                if not (text_count.isdecimal() and text_size.isdecimal()):
                    raise ValueError("Enter whole numbers for both limits.")
                updated = HistoryLimits(int(text_count), int(text_size))
            except ValueError as exc:
                error.set_text(str(exc))
                return
            if self.app.apply_limits(updated):
                dialog.destroy()
            else:
                error.set_text("Could not save the limits. The previous limits are still in use.")

        dialog.connect("response", respond)
        dialog.show_all()

    @staticmethod
    def _limit_field(grid: Gtk.Grid, row: int, name: str, value: int) -> Gtk.Entry:
        label = Gtk.Label(label=name, xalign=0)
        entry = Gtk.Entry(text=str(value), input_purpose=Gtk.InputPurpose.DIGITS, max_length=8)
        label.set_mnemonic_widget(entry)
        entry.get_accessible().set_name(name)
        entry.set_activates_default(True)
        grid.attach(label, 0, row, 1, 1)
        grid.attach(entry, 1, row, 1, 1)
        return entry
