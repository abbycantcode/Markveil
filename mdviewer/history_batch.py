"""Choose and review clipboard entries without copying them again."""

from __future__ import annotations

from uuid import uuid4

from gi.repository import Atk, Gdk, GLib, Gtk, Pango

from mdviewer.clip_batch import FORMATS, format_clips
from mdviewer.clip_views import ClipFilter, clip_column, clip_row
from mdviewer.controls import icon_button
from mdviewer.gtk_styles import install_note_header
from mdviewer.history import HistoryEntry
from mdviewer.notes_store import NoteConflict, NoteStore


def _scroll(widget, *, preview=False):
    policy = Gtk.PolicyType.AUTOMATIC if preview else Gtk.PolicyType.NEVER
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=policy, min_content_height=88)
    scroll.get_style_context().add_class("capture-preview-frame" if preview else "capture-list-frame")
    scroll.add(widget)
    return scroll


def _list(name, model):
    tree = Gtk.TreeView(model=model, headers_visible=False, enable_search=False)
    tree.get_accessible().set_name(name)
    tree.get_style_context().add_class("capture-table")
    cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, xpad=10, ypad=8)
    column = Gtk.TreeViewColumn(name, cell, text=0)
    column.set_expand(True)
    tree.append_column(column)
    return tree


def _selector(name, choices):
    combo = Gtk.ComboBoxText()
    combo.get_accessible().set_name(name)
    for key, label in choices.items():
        combo.append(key, label)
    combo.set_active(0)
    return combo


class ClipBatchWindow(Gtk.Window):
    def __init__(self, picker):
        super().__init__(title="Select clips", transient_for=picker.get_toplevel(), modal=True, destroy_with_parent=True)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        self.set_default_size(688, 544)
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("clip-batch")
        self.app = picker.app
        self.selected: set[HistoryEntry] = set()
        self.ordered: list[HistoryEntry] = []
        self.reordered = False
        self.markdown = ""
        self.notes = {}
        self.projects = {}
        self.sending = False
        self.closed = False
        self._fit_source = 0
        self._review_wide = False
        self.connect("destroy", self._closed)
        self.connect("key-press-event", self._key)
        self.header = install_note_header(self)
        self.header.get_style_context().add_class("capture-header")
        self.back = icon_button("go-previous-symbolic", "Back to clip selection")
        self.back.connect("clicked", lambda *_: self._select())
        self.header.pack_start(self.back)
        self.confirm = Gtk.Button(label="Review")
        self.confirm.set_valign(Gtk.Align.CENTER)
        self.confirm.get_style_context().add_class("suggested-action")
        self.confirm.connect("clicked", self._confirm)
        self.header.pack_end(self.confirm)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=14)
        self.add(content)
        self.pages = Gtk.Stack()
        content.pack_start(self.pages, True, True, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=45)
        self.status.get_style_context().add_class("capture-status")
        self.status.get_style_context().add_class("capture-footer")
        self.status.get_accessible().set_role(Atk.Role.STATUSBAR)
        content.pack_start(self.status, False, False, 0)
        self._build_selection(picker.search.get_text(), picker.filter_menu.kind)
        self._build_review()
        self.connect("size-allocate", self._queue_fit)
        self.show_all()
        self._select()

    def _build_selection(self, query, kind):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.pages.add_named(page, "select")
        self.search = Gtk.SearchEntry(placeholder_text="Search clips", text=query, max_length=1024)
        self.search.get_accessible().set_name("Filter clips")
        self.search.get_style_context().add_class("clipboard-search")
        self.filter_menu = ClipFilter(self, kind)
        page.pack_start(self.filter_menu.field(), False, False, 0)
        self.rows = Gtk.ListStore(str, object, bool, str)
        self._excerpt_query = ""
        self.clips = Gtk.TreeView(model=self.rows, headers_visible=False, enable_search=False)
        self.clips.get_accessible().set_name("Choose clips")
        self.clips.get_style_context().add_class("capture-table")
        check = Gtk.CellRendererToggle(activatable=False, xpad=9)
        column = clip_column(3, lambda: self._excerpt_query)
        column.pack_end(check, False)
        column.add_attribute(check, "active", 2)
        self.clips.append_column(column)
        self.clips.set_activate_on_single_click(True)
        self.clips.connect("row-activated", lambda _, path, col: self._toggle(path))
        self.search.connect("changed", lambda *_: self.refresh())
        self.search.connect("activate", lambda *_: self._toggle_cursor())
        page.pack_start(_scroll(self.clips), True, True, 0)

    def _build_review(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.review_scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, overlay_scrolling=False,
        )
        self.review_scroll.add(page)
        self.pages.add_named(self.review_scroll, "review")
        self.review_panes = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=True)
        page.pack_start(self.review_panes, True, True, 0)

        order = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.review_panes.pack1(order, resize=False, shrink=False)
        tools = Gtk.Box(spacing=4)
        order.pack_start(tools, False, False, 0)
        order_label = Gtk.Label(label="Clip order", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        order_label.get_style_context().add_class("capture-pane-title")
        tools.pack_start(order_label, True, True, 0)
        self.up = icon_button("go-up-symbolic", "Move clip up (Alt+Up)")
        self.down = icon_button("go-down-symbolic", "Move clip down (Alt+Down)")
        for button, step in ((self.up, -1), (self.down, 1)):
            button.connect("clicked", lambda _, step=step: self._move(step))
            tools.add(button)
        self.order = _list("Clip order", Gtk.ListStore(str))
        self.order.connect("cursor-changed", self._movement)
        order.pack_start(_scroll(self.order), True, True, 0)

        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.review_panes.pack2(preview, resize=True, shrink=False)
        self.preview_controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        preview.pack_start(self.preview_controls, False, False, 0)
        preview_label = Gtk.Label(label="Markdown preview", xalign=0, wrap=True)
        preview_label.get_style_context().add_class("capture-pane-title")
        self.preview_controls.pack_start(preview_label, True, True, 0)
        self.style = _selector("Clip format", FORMATS)
        self.style.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
        self.style.set_valign(Gtk.Align.CENTER)
        self.preview_controls.pack_start(self.style, False, False, 0)
        self.preview = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                    top_margin=10, bottom_margin=10, left_margin=12, right_margin=12,
                                    pixels_above_lines=2, pixels_below_lines=2)
        self.preview.get_accessible().set_name("Markdown preview")
        self.preview.get_style_context().add_class("clipboard-preview")
        preview.pack_start(_scroll(self.preview, preview=True), True, True, 0)

        self.annotation = Gtk.Expander(label="Source and annotation")
        fields = Gtk.Grid(row_spacing=6, column_spacing=10, margin_top=8)
        fields.get_style_context().add_class("capture-fields")
        self.annotation.add(fields)
        page.pack_start(self.annotation, False, False, 0)
        self.details = {}
        for row, (key, label) in enumerate((
            ("title", "Source title"), ("url", "Source URL"), ("annotation", "Annotation"),
        )):
            caption = Gtk.Label(label=label, xalign=0)
            caption.get_style_context().add_class("capture-field-name")
            field = Gtk.Entry(hexpand=True)
            caption.set_mnemonic_widget(field)
            field.get_accessible().set_name(label)
            field.connect("changed", self._render)
            fields.attach(caption, 0, row, 1, 1)
            fields.attach(field, 1, row, 1, 1)
            self.details[key] = field

        destination = Gtk.Box(spacing=8)
        page.pack_start(destination, False, False, 0)
        destination_label = Gtk.Label(label="Destination", xalign=0, valign=Gtk.Align.START)
        destination_label.get_style_context().add_class("capture-field-name")
        destination_label.set_margin_top(7)
        destination.pack_start(destination_label, False, False, 0)
        self.destination_controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        destination.pack_start(self.destination_controls, True, True, 0)
        self.destination = _selector("Destination", {
            "new": "New note", "append": "Append to note", "project": "Send to project",
        })
        self.destination.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
        destination_label.set_mnemonic_widget(self.destination)
        self.destination_controls.pack_start(self.destination, False, False, 0)
        self.target = Gtk.ComboBoxText()
        self.target.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
        self.target.set_no_show_all(True)
        self.destination_controls.pack_start(self.target, True, True, 0)
        self.target.connect("changed", self._ready)
        self.destination.connect("changed", self._targets)
        self.style.connect("changed", self._render)

    def _queue_fit(self, *_):
        if not self._fit_source and not self.closed:
            self._fit_source = GLib.idle_add(self._fit_review)

    def _fit_review(self):
        self._fit_source = 0
        wide = self.get_size()[0] >= 660
        if wide != self._review_wide:
            self._review_wide = wide
            orientation = Gtk.Orientation.HORIZONTAL if wide else Gtk.Orientation.VERTICAL
            self.review_panes.set_orientation(orientation)
            self.preview_controls.set_orientation(orientation)
            self.destination_controls.set_orientation(orientation)
            self.review_panes.set_position(242 if wide else 156)
        return GLib.SOURCE_REMOVE

    def _closed(self, *_):
        self.closed = True
        if self._fit_source:
            GLib.source_remove(self._fit_source)
            self._fit_source = 0
        self.markdown = ""
        self.selected.clear()
        self.ordered.clear()
        self.notes.clear()

    def _select(self):
        self.pages.set_visible_child_name("select")
        self.header.set_title("Select clips")
        self.back.hide()
        self.confirm.set_label("Review")
        self.markdown = ""
        self.preview.get_buffer().set_text("")
        self.order.get_model().clear()
        self.target.remove_all()
        self.notes.clear()
        self.refresh()
        self.search.grab_focus()

    def refresh(self):
        if self.sending:
            return
        history = self.app.history
        if self.selected.difference(history.entries):
            self.selected.intersection_update(history.entries)
            self.ordered = [item for item in self.ordered if item in self.selected]
            self._select()
            self.status.set_text("Some clips left history. Check your selection.")
            return
        if self.pages.get_visible_child_name() != "select":
            if self.destination.get_active_id() == "project" and self.projects != self._ready_projects():
                previous = self.target.get_active_id()
                self._targets()
                if previous in self.projects:
                    self.target.set_active_id(previous)
            return
        model, row = self.clips.get_selection().get_selected()
        prior = model[row][1] if row is not None else None
        query = self.search.get_text()
        matches = self.filter_menu.matches(history.search(query))
        if query != self._excerpt_query or [row[1] for row in model] != matches:
            self._excerpt_query = query
            model.clear()
            for entry in matches:
                markup, icon = clip_row(entry, query)
                model.append((markup, entry, entry in self.selected, icon))
            if matches:
                self.clips.set_cursor(matches.index(prior) if prior in matches else 0)
        self._count()

    def _count(self):
        hint = "Enter to toggle  ·  Ctrl+Enter to review" if len(self.rows) else "No matching clips"
        self.status.set_text(f"{len(self.selected)} selected  ·  {hint}")
        self.confirm.set_sensitive(bool(self.selected))

    def _toggle_cursor(self):
        path, _ = self.clips.get_cursor()
        if path is not None:
            self._toggle(path)

    def _toggle(self, path):
        row = self.rows[path]
        entry = row[1]
        if entry in self.selected:
            self.selected.remove(entry)
        else:
            self.selected.add(entry)
        row[2] = entry in self.selected
        self._count()

    def _key(self, _, event):
        key = event.keyval
        mask = event.state & Gtk.accelerator_get_default_mod_mask()
        choosing = self.pages.get_visible_child_name() == "select"
        if choosing and mask == Gdk.ModifierType.MOD1_MASK and Gdk.keyval_to_lower(key) == Gdk.KEY_t:
            self.filter_menu.clicked()
            return True
        if key == Gdk.KEY_Escape:
            if self.filter_menu.panel.get_visible():
                self.filter_menu.panel.popdown()
                return True
            if not self.sending:
                if choosing:
                    self.destroy()
                else:
                    self._select()
            return True
        if choosing and mask == Gdk.ModifierType.CONTROL_MASK and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.selected:
                self._confirm()
            return True
        if choosing and not mask and key == Gdk.KEY_space and self.get_focus() is self.clips:
            self._toggle_cursor()
            return True
        if key in (Gdk.KEY_Up, Gdk.KEY_Down):
            step = 1 if key == Gdk.KEY_Down else -1
            if choosing and not mask and self.get_focus() is self.search:
                index = self._index(self.clips)
                if index is not None:
                    self.clips.set_cursor(min(max(index + step, 0), len(self.rows) - 1))
                return True
            if not choosing and mask == Gdk.ModifierType.MOD1_MASK and not self.sending:
                self._move(step)
                return True
        return False

    @staticmethod
    def _index(tree):
        path, _ = tree.get_cursor()
        return path.get_indices()[0] if path is not None else None

    def _review(self):
        by_age = [entry for entry in reversed(self.app.history.entries) if entry in self.selected]
        if self.reordered:
            # Returning to selection must not discard a deliberate order.
            existing = set(self.ordered)
            self.ordered = [item for item in self.ordered if item in self.selected]
            self.ordered.extend(item for item in by_age if item not in existing)
        else:
            self.ordered = by_age
        self.header.set_title("Review clips")
        self.back.show()
        self.pages.set_visible_child_name("review")
        self.review_scroll.get_vadjustment().set_value(0)
        self._order_rows(0)
        self._render()
        self._targets()
        self.order.grab_focus()

    def _order_rows(self, index):
        model = self.order.get_model()
        model.clear()
        for i, entry in enumerate(self.ordered, 1):
            model.append((f"{i}.  {' '.join(entry.preview.split())}",))
        self.order.set_cursor(index)
        self.order.scroll_to_cell(index, use_align=True, row_align=0.5)
        self._movement()

    def _movement(self, *_):
        index = self._index(self.order)
        self.up.set_sensitive(index is not None and index > 0)
        self.down.set_sensitive(index is not None and index < len(self.ordered) - 1)

    def _move(self, step):
        i = self._index(self.order)
        if i is not None and 0 <= i + step < len(self.ordered):
            self.reordered = True
            self.ordered.insert(i + step, self.ordered.pop(i))
            self._order_rows(i + step)
            self._render()

    def _ready_projects(self):
        return {key: p.title for key, p in self.app.projects.items() if p.ready}

    def _targets(self, *_):
        mode = self.destination.get_active_id()
        self.confirm.set_label({"new": "Create note", "append": "Append", "project": "Send"}[mode])
        self.notes.clear()
        self.target.remove_all()
        self.target.set_visible(mode != "new")
        if mode == "append":
            self.target.get_accessible().set_name("Inbox note")
            try:
                self.notes = {note.id: note for note in NoteStore().list_recent()}
            except OSError as exc:
                self.status.set_text(f"Could not load notes: {exc}")
                self.confirm.set_sensitive(False)
                return
            self.target.append("", "Choose an Inbox note" if self.notes else "Inbox is empty")
            for index, note in enumerate(self.notes.values(), 1):
                self.target.append(note.id, f"{index}. {note.title} · {note.updated_utc[:10]}")
        elif mode == "project":
            self.target.get_accessible().set_name("Clipboard project")
            self.projects = self._ready_projects()
            self.target.append("", "Choose a project" if self.projects else "No open projects")
            for index, (token, title) in enumerate(self.projects.items(), 1):
                self.target.append(token, f"{index}. {title}")
        self.target.set_active(0)
        self._ready()

    def _render(self, *_):
        if not self.ordered:
            return
        try:
            self.markdown = format_clips(
                [entry.text for entry in self.ordered], self.style.get_active_id(),
                **{key: field.get_text() for key, field in self.details.items()},
            )
        except ValueError as exc:
            self.markdown = ""
            self.preview.get_buffer().set_text("")
            self.confirm.set_sensitive(False)
            self.status.set_text(str(exc))
            return
        self.preview.get_buffer().set_text(self.markdown)
        count = len(self.ordered)
        order = "Custom order" if self.reordered else "Oldest first"
        self.status.set_text("1 clip" if count == 1 else f"{count} clips  ·  {order}  ·  Alt+↑ or Alt+↓ to reorder")
        self._ready()

    def _ready(self, *_):
        self.target.set_tooltip_text(self.target.get_active_text())
        target = self.destination.get_active_id() == "new" or self.target.get_active_id()
        self.confirm.set_sensitive(bool(self.markdown and target))

    def _confirm(self, *_):
        if self.closed or self.sending or not self.confirm.get_sensitive() or self.app.locked:
            return
        if self.selected.difference(self.app.history.entries):
            self.refresh()
            return
        if self.pages.get_visible_child_name() == "select":
            self._review()
            return

        mode = self.destination.get_active_id()
        key = self.target.get_active_id()
        if mode == "project":
            self.sending = True
            self.set_sensitive(False)
            self.status.set_text("Sending to project…")
            self.app.project_session.send_batch(key, self.markdown, self._sent)
            return
        try:
            if mode == "new":
                NoteStore().create(str(uuid4()), self.markdown)
            else:
                note = self.notes[key]
                NoteStore().update(key, note.revision, note.body + "\n\n" + self.markdown)
        except NoteConflict:
            self._targets()
            self.status.set_text("This note changed or was deleted. Choose a note again.")
            return
        except (OSError, ValueError) as exc:
            self.status.set_text(f"Could not save clips: {exc}")
            return
        self.app.report("Created an Inbox note." if mode == "new" else "Appended clips to the Inbox note.")
        self.destroy()

    def _sent(self, success):
        if self.closed:
            return
        if success:
            self.app.report("Sent clips to the project.")
            self.destroy()
            return
        self.sending = False
        self.set_sensitive(True)
        self._targets()
        self.status.set_text("Delivery unconfirmed. Check the project before trying again.")
