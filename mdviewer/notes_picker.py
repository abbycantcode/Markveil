"""Studio's local picker for Inbox notes, live documents, and selected folders."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from itertools import islice
import threading

import gi

from mdviewer.controls import ActionMenu, icon_button, search_field, text_scale
from mdviewer.gtk_styles import install_note_header
from mdviewer.notes_search import (
    FILE_LIMIT, Source, checked_excerpts, find_matches, match_source, passages, reload_file, scan_folders,
)
from mdviewer.notes_store import note_title
from mdviewer.search_text import match_ranges

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

PAGE_SIZE = 64


def _tab_key(tab):
    if tab.note_binding is not None:
        return "inbox", tab.note_binding.note_id
    if tab.current_file:
        return "file", tab.current_file
    return "draft", str(id(tab))


def _eligible(tab):
    if tab.note_binding:
        return True
    if tab.clipboard_mode or tab.clipboard_project:
        return bool(tab.current_file and not tab.dirty)
    return True


def _filter_sources(stored, live, scopes, project_filter):
    sources = {source.key: source for source in stored}
    for tab_source in live:
        if tab_source.key != tab_source.resolved_key:
            tab_source = replace(tab_source, key=tab_source.resolved_key)
        backing = sources.get(tab_source.key)
        if tab_source.key[0] == "inbox" and backing is None:
            # Project membership comes from the store. Until it is loaded
            # (or if the note was deleted), do not publish a stale membership.
            continue
        if backing is not None:
            tab_source = replace(tab_source, root=backing.root, label=backing.label,
                                 project_id=backing.project_id, revision=backing.revision,
                                 updated=0 if tab_source.dirty else backing.updated)
        sources[tab_source.key] = tab_source
    visible = []
    for source in sources.values():
        if source.key[0] == "inbox":
            project = source.project_id or "inbox"
            if "Inbox" in scopes and project_filter in ("all", project):
                visible.append(source)
        elif project_filter == "all":
            if (source.tab_id is not None and "This window" in scopes
                    or source.root and "Selected folders" in scopes):
                visible.append(source)
    return visible


class _SourceOptions(Gtk.FlowBox):
    """Keep the scopes together, wrapping without forcing a wider window."""

    def do_get_preferred_width(self):
        widths = [child.get_preferred_width()[1] for child in self.get_children()]
        spacing = max(0, len(widths) - 1) * self.get_column_spacing()
        return max(widths, default=0), sum(widths) + spacing


def _highlight(text, query):
    """Underline matching text without interpreting Markdown or Pango from a note."""
    chunks, offset = [], 0
    for start, end in match_ranges(text, query, limit=12):
        chunks.append(GLib.markup_escape_text(text[offset:start]))
        chunks.append(f"<b><u>{GLib.markup_escape_text(text[start:end])}</u></b>")
        offset = end
    chunks.append(GLib.markup_escape_text(text[offset:]))
    return "".join(chunks)


class NotesPicker(Gtk.Window):
    def __init__(self, app, inbox_only=False):
        super().__init__(title="Inbox" if inbox_only else "Find Notes",
                         transient_for=app.window, modal=True, destroy_with_parent=True)
        self.app = app
        self.inbox_only = inbox_only
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        self.set_default_size(840, 540)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        header = install_note_header(self)
        refresh = icon_button("view-refresh-symbolic", "Refresh notes")
        refresh.connect("clicked", lambda *_: self.refresh())
        header.pack_start(refresh)
        self.menu = ActionMenu("Note actions")
        header.pack_end(self.menu)

        # The folder scan and query workers are independent, so typing can
        # search live drafts and the Inbox while the disk scan is in flight.
        self._scanner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="note-folder")
        self._matcher = ThreadPoolExecutor(max_workers=1, thread_name_prefix="note-match")
        self._scan_cancel = threading.Event()
        self._query_cancel = threading.Event()
        self._query_job = None
        self._stored = ()
        self._projects = ()
        self._cache = {}
        self._skipped = 0
        self._scanning = True
        self._error = ""
        self._closed = False
        self._selected = {}
        self._pages = {}
        self._saving = False
        self._fit_source = 0
        self._wide_results = True
        self.folder_menu = None

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=14)
        self.add(content)
        self.search_row = Gtk.Box(spacing=8)
        content.pack_start(self.search_row, False, False, 0)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Find a title or passage")
        self.search.set_width_chars(4)
        self.search.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY, "markveil-search-symbolic")
        self.search.get_accessible().set_name("Find notes")
        self.search.get_style_context().add_class("library-search")
        self.search_row.pack_start(search_field(self.search), True, True, 0)
        self._project_controls(self.search_row)

        controls = _SourceOptions(selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.START,
                                  min_children_per_line=1, max_children_per_line=3, column_spacing=8)
        controls.get_style_context().add_class("search-scopes")
        controls.get_accessible().set_name("Search in")
        content.pack_start(controls, False, True, 0)
        self.scopes = {}
        for label in (("Inbox",) if inbox_only else ("Inbox", "This window", "Selected folders")):
            toggle = Gtk.CheckButton.new_with_label(label)
            toggle.set_active(True)
            toggle.set_halign(Gtk.Align.START)
            controls.add(toggle)
            toggle.get_parent().set_can_focus(False)
            self.scopes[label] = toggle
            toggle.connect("toggled", self._search_changed)
        actions = Gtk.Box(spacing=8)
        actions.get_style_context().add_class("library-footer")
        self._build_results(content)

        self.status = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.status.get_style_context().add_class("library-meta")
        actions.pack_start(self.status, True, True, 0)
        self.open_hint = Gtk.Box(spacing=6)
        key = Gtk.Label(label="Enter", valign=Gtk.Align.CENTER)
        key.get_style_context().add_class("capture-key")
        self.open_hint.add(key)
        self.open_hint.add(Gtk.Label(label="Open"))
        self.open_hint.show_all()
        self.open_hint.get_style_context().add_class("library-meta")
        self.open_hint.set_no_show_all(True)
        actions.pack_end(self.open_hint, False, False, 0)
        self.save_excerpts = Gtk.Button(label="Save excerpts")
        self.save_excerpts.get_style_context().add_class("suggested-action")
        self.save_excerpts.set_tooltip_text("Save checked lines in a new Inbox note (Ctrl+Enter)")
        self.save_excerpts.set_no_show_all(True)
        self.save_excerpts.connect("clicked", self._save_excerpts)
        actions.pack_end(self.save_excerpts, False, False, 0)
        content.pack_start(actions, False, False, 0)
        if not inbox_only:
            self._folder_controls(header)
        self.search.connect("changed", self._search_changed)
        self.search.connect("activate", lambda *_: self._activate())
        self.search.connect("stop-search", lambda *_: self.destroy())
        self.search.connect("key-press-event", self._entry_key)
        self.tree.get_selection().connect("changed", self._on_selection)
        self.tree.connect("row-activated", lambda _tree, path, _column: self._activate(path))
        self.tree.connect("row-expanded", self._expanded)
        self.tree.connect("key-press-event", self._tree_key)
        self.connect("size-allocate", self._queue_fit)
        self.connect("key-press-event", self._key)
        self.connect("destroy", self._on_destroy)
        self.connect("show", self._shown)

    def _build_results(self, content):
        self.model = Gtk.TreeStore(object, str, str, str, str, bool, bool)
        self.tree = Gtk.TreeView(model=self.model)
        self.tree.set_enable_search(False)
        self.tree.set_has_tooltip(True)
        self.tree.connect("query-tooltip", self._result_tooltip)
        self.tree.get_style_context().add_class("library-table")
        self.tree.get_accessible().set_name("Matching notes")
        self.tree.get_accessible().set_description("Right expands a group. Space selects a passage. "
                                                   "Ctrl+Enter saves selected lines in the Inbox.")
        self._desktop_columns = []
        self._column_scale = text_scale(self)
        for i, (label, width) in enumerate((("Title", 178), ("Passage", 145),
                                           ("Source", 100), ("Date / state", 104)), 1):
            cell = Gtk.CellRendererText(xpad=7, ypad=8)
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            if i == 1:
                cell.set_property("weight", 600)
            if i in (3, 4):
                cell.set_property("size-points", 9)
            column = Gtk.TreeViewColumn(label)
            if i == 1:
                self.toggle = self._passage_toggle(column)
            column.pack_start(cell, True)
            if i < 3:
                column.set_cell_data_func(cell, self._result_cell, i)
            else:
                column.set_attributes(cell, text=i)
            column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            column.set_fixed_width(round(width * self._column_scale))
            column.set_resizable(True)
            column.set_expand(label == "Passage")
            self.tree.append_column(column)
            self._desktop_columns.append(column)

        self._compact_column = Gtk.TreeViewColumn("Title and passage")
        self._passage_toggle(self._compact_column)
        compact = Gtk.CellRendererText(xpad=8, ypad=7, ellipsize=Pango.EllipsizeMode.END)
        self._compact_column.pack_start(compact, True)
        self._compact_column.set_cell_data_func(compact, self._result_cell, 0)
        self._compact_column.set_expand(True)
        self._compact_column.set_visible(False)
        self.tree.append_column(self._compact_column)

        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("library-table-frame")
        scroll.add(self.tree)
        self.results = Gtk.Stack()
        self.results.set_hhomogeneous(False)
        self.results.add_named(scroll, "matches")
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=7, margin=16)
        glyph = Gtk.Image.new_from_icon_name("markveil-search-symbolic", Gtk.IconSize.DIALOG)
        glyph.set_pixel_size(32)
        glyph.get_style_context().add_class("library-meta")
        empty.add(glyph)
        self.empty_title = Gtk.Label(wrap=True)
        self.empty_title.get_style_context().add_class("library-heading")
        empty.add(self.empty_title)
        self.empty_detail = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.empty_detail.get_style_context().add_class("library-meta")
        empty.add(self.empty_detail)
        self.reset_filters = Gtk.Button(label="Reset filters", halign=Gtk.Align.CENTER)
        self.reset_filters.connect("clicked", self._reset_filters)
        empty.add(self.reset_filters)
        self.results.add_named(empty, "empty")
        content.pack_start(self.results, True, True, 0)

    def _reset_filters(self, _button):
        self.search.set_text("")
        self.project_filter.set_active_id("all")
        for toggle in self.scopes.values():
            toggle.set_active(True)
        self.search.grab_focus()

    def _show_results(self, count):
        if count or self._scanning:
            self.results.set_visible_child_name("matches")
            return
        active = [toggle.get_active() for toggle in self.scopes.values()]
        filtered = self.search.get_text() or self.project_filter.get_active_id() != "all" or not all(active)
        if not any(active):
            title, detail = "Choose a source", "Select where to search using the options above."
        elif filtered:
            title, detail = "No matching notes", "Try a shorter phrase or include another source."
        elif self.inbox_only:
            title, detail = "Your Inbox is empty", "Save a Quick Note or a passage to see it here."
        else:
            title, detail = "No notes here yet", "Create a Quick Note or choose Folders to add local files."
        self.empty_title.set_text(title)
        self.empty_detail.set_text(detail)
        self.reset_filters.set_visible(bool(filtered))
        self.results.set_visible_child_name("empty")

    def _passage_toggle(self, column):
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", lambda _cell, path: self._toggle(path))
        column.pack_start(toggle, False)
        column.set_attributes(toggle, active=5, visible=6)
        return toggle

    def _result_cell(self, _column, cell, model, row, field):
        match, title, passage, source, date, *_ = model[row]
        query = self.search.get_text() if match else ""
        # Numbered subrows and group counts are navigation, never search hits.
        if field != 2:
            title = _highlight(title, query if match and not model.iter_parent(row) else "")
            if field == 1:
                cell.set_property("markup", title)
                return
        if match and match.count > 1:
            passage = f"{match.count} matches · " + _highlight(match.excerpt, query)
        else:
            passage = _highlight(passage, query)
        if field == 2:
            cell.set_property("markup", passage)
            return
        markup = []
        if title:
            markup.append(f"<b>{title}</b>")
        if passage:
            markup.append(passage)
        meta = " · ".join(filter(None, (date, source)))
        if meta:
            markup.append(f'<span font="9">{GLib.markup_escape_text(meta)}</span>')
        cell.set_property("markup", "\n".join(markup))

    @staticmethod
    def _result_tooltip(tree, x, y, keyboard, tooltip):
        available, _, _, model, path, row = tree.get_tooltip_context(x, y, keyboard)
        if not available:
            return False
        _match, title, passage, source, date, *_ = model[row]
        context = " · ".join(filter(None, (source, date)))
        tooltip.set_text("\n".join(filter(None, (title, passage, context))))
        tree.set_tooltip_row(tooltip, path)
        return True

    def _queue_fit(self, *_):
        if not self._fit_source:
            self._fit_source = GLib.idle_add(self._fit_columns)

    def _fit_columns(self):
        self._fit_source = 0
        scale = text_scale(self)
        if scale != self._column_scale:
            for column in self._desktop_columns:
                column.set_fixed_width(round(column.get_fixed_width() * scale / self._column_scale))
            self._column_scale = scale
        width = self.get_size()[0] / scale
        self.search_row.set_orientation(Gtk.Orientation.VERTICAL if width < 380 else Gtk.Orientation.HORIZONTAL)
        if self.folder_menu:
            self.folder_menu.caption.set_visible(width >= 410)
            self.folder_menu.arrow.set_visible(width >= 320)
        header = self.get_titlebar().get_style_context()
        if width < 380:
            header.add_class("compact")
        else:
            header.remove_class("compact")
        wide = width >= 620
        if self._wide_results != wide:
            self._wide_results = wide
            self.tree.set_headers_visible(wide)
            self._compact_column.set_visible(not wide)
            for column in self._desktop_columns:
                column.set_visible(wide)
            expander = self._desktop_columns[0] if wide else self._compact_column
            self.tree.set_expander_column(expander)
        return GLib.SOURCE_REMOVE

    def _project_controls(self, controls):
        self.project_filter = Gtk.ComboBoxText()
        renderer = self.project_filter.get_cells()[0]
        renderer.props.ellipsize = Pango.EllipsizeMode.END
        renderer.props.max_width_chars = 18
        self.project_filter.set_size_request(130, -1)
        self.project_filter.get_accessible().set_name("Project filter")
        self.project_filter.append("all", "All projects")
        self.project_filter.append("inbox", "Unassigned Inbox")
        self.project_filter.set_active_id("all")
        self._filter_handler = self.project_filter.connect("changed", self._search_changed)
        self.project_filter.connect("changed", lambda combo: combo.set_tooltip_text(combo.get_active_text()))
        self.new_project = self.menu.action("New project…", self._new_project_dialog)
        self.move_project = self.menu.action("Move to project…", self._move_dialog)
        self.move_project.set_sensitive(False)
        controls.pack_end(self.project_filter, False, False, 0)

    def _project_dialog(self, title, accept, control, *, detail=""):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True, destroy_with_parent=True)
        dialog.get_style_context().add_class("markveil-window")
        dialog.get_style_context().add_class("library-window")
        dialog.set_default_size(392, -1)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, accept, Gtk.ResponseType.OK)
        dialog.get_widget_for_response(Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(14)
        area.set_spacing(8)
        if detail:
            context = Gtk.Label(label=detail, ellipsize=Pango.EllipsizeMode.END, xalign=0)
            context.get_style_context().add_class("library-heading")
            context.set_tooltip_text(detail)
            area.add(context)
        label = Gtk.Label(label=control.get_accessible().get_name(), xalign=0)
        label.get_style_context().add_class("library-label")
        label.set_mnemonic_widget(control)
        area.add(label)
        area.add(control)
        dialog.show_all()
        control.grab_focus()
        return dialog

    def _new_project_dialog(self, *_):
        name = Gtk.Entry()
        name.get_accessible().set_name("Project name")
        name.set_activates_default(True)
        dialog = self._project_dialog("New project", "Create", name)
        confirm = dialog.get_widget_for_response(Gtk.ResponseType.OK)
        confirm.set_sensitive(False)
        name.connect("changed", lambda entry: confirm.set_sensitive(bool(entry.get_text().strip())))

        def finish(_dialog, response):
            if response == Gtk.ResponseType.OK:
                try:
                    self.app.note_store.create_project(name.get_text().strip())
                except (OSError, ValueError) as exc:
                    self.status.set_text(f"Could not create project: {exc}")
                else:
                    self.refresh()
            dialog.destroy()
        dialog.connect("response", finish)

    def _on_selection(self, selection):
        model, row = selection.get_selected()
        match = model[row][0] if row else None
        source = match.source if match else None
        self.move_project.set_sensitive(bool(source and source.key[0] == "inbox" and source.revision))

    def _move_dialog(self, *_):
        model, row = self.tree.get_selection().get_selected()
        if row is None or model[row][0] is None:
            return
        source = model[row][0].source
        destination = Gtk.ComboBoxText()
        renderer = destination.get_cells()[0]
        renderer.props.ellipsize = Pango.EllipsizeMode.END
        renderer.props.max_width_chars = 32
        destination.get_accessible().set_name("Destination project")
        destination.append("inbox", "Unassigned Inbox")
        for project in self._projects:
            destination.append(project.id, project.name)
        current = source.project_id or "inbox"
        destination.set_active_id(current)
        dialog = self._project_dialog("Move to project", "Move", destination, detail=source.title)
        confirm = dialog.get_widget_for_response(Gtk.ResponseType.OK)
        confirm.set_sensitive(False)
        destination.connect("changed", lambda combo: confirm.set_sensitive(combo.get_active_id() != current))

        def finish(_dialog, response):
            project = destination.get_active_id()
            dialog.destroy()
            if response == Gtk.ResponseType.OK and project and project != current:
                self._move_note(source, None if project == "inbox" else project)
        dialog.connect("response", finish)

    def _move_note(self, source, project_id):
        tab = self._live_tab(source)
        binding = tab.note_binding if tab is not None else None
        if binding:
            if binding.project_id != source.project_id:
                self.status.set_text("This note changed in another window. Reload the open note before moving it.")
                return
            if not binding.set_project(project_id):
                self.status.set_text(f"Could not save or move this note: {binding.error}")
                return
        else:
            try:
                self.app.note_store.move_to_project(source.key[1], source.revision, project_id)
            except (OSError, ValueError) as exc:
                self.status.set_text(f"Could not move this note: {exc}. Refresh to see the current project.")
                return
        self.refresh()

    def _set_projects(self, projects):
        if self._projects == projects:
            return
        selected = self.project_filter.get_active_id()
        self._projects = projects
        self.project_filter.handler_block(self._filter_handler)
        try:
            self.project_filter.remove_all()
            self.project_filter.append("all", "All projects")
            self.project_filter.append("inbox", "Unassigned Inbox")
            for project in projects:
                self.project_filter.append(project.id, project.name)
            if not self.project_filter.set_active_id(selected):
                self.project_filter.set_active_id("all")
        finally:
            self.project_filter.handler_unblock(self._filter_handler)

    def _folder_controls(self, header):
        folder_menu = ActionMenu("Folders searched in Find Notes", label="Folders", icon="markveil-folder-symbolic")
        self.folder_menu = folder_menu
        folder_menu.caption.set_ellipsize(Pango.EllipsizeMode.END)
        folder_menu.panel.get_style_context().add_class("library-popover")
        header.pack_end(folder_menu)
        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        folder_menu.items.add(controls)
        self.folder_hint = Gtk.Label(label="Add a folder to search local Markdown and text files.",
                                     xalign=0, wrap=True, max_width_chars=28)
        self.folder_hint.get_style_context().add_class("library-meta")
        controls.add(self.folder_hint)
        self.roots = Gtk.ComboBoxText()
        renderer = self.roots.get_cells()[0]
        renderer.props.ellipsize = Pango.EllipsizeMode.MIDDLE
        renderer.props.max_width_chars = 28
        self.roots.get_accessible().set_name("Selected folder path")
        self.roots.set_no_show_all(True)
        self.roots.connect("changed", lambda combo: combo.set_tooltip_text(combo.get_active_text()))
        controls.add(self.roots)
        controls.show_all()
        folder_menu.action("Add folder…", self._choose_folder)
        self.remove = folder_menu.action("Remove selected folder", lambda: self._change_root(
            self.app.note_store.remove_root, self.roots.get_active_text()))
        self.remove.set_no_show_all(True)
        self.remove.set_tooltip_text("Stop searching this folder. Its files stay in place.")
        self.remove.set_sensitive(False)
        self.remove.hide()

    def _choose_folder(self):
        chooser = Gtk.FileChooserDialog(title="Add folder to Find Notes", transient_for=self,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER)
        chooser.get_style_context().add_class("markveil-window")
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add folder", Gtk.ResponseType.OK)
        if chooser.run() == Gtk.ResponseType.OK:
            self._change_root(self.app.note_store.add_root, chooser.get_filename())
        chooser.destroy()

    def _change_root(self, action, path):
        if path:
            self.refresh((action, path))

    def _shown(self, *_):
        self.search.grab_focus()
        self.refresh()

    def refresh(self, root_change=None):
        self._scan_cancel.set()
        cancel = self._scan_cancel = threading.Event()
        self._stored = ()
        self._skipped = 0
        self._error = ""
        self._scanning = True
        self._search_changed()
        # A requested folder change is queued ahead of all subsequent scans.
        self._scanner.submit(self._load, cancel, root_change)

    def _load(self, cancel, root_change):
        try:
            if root_change:
                action, path = root_change
                action(path)
            if cancel.is_set():
                return
            store = self.app.note_store
            projects = tuple(store.list_projects())
            labels = {project.id: project.name for project in projects}
            notes = store.list_recent()
            inbox = tuple(Source(("inbox", n.id), n.title, n.body, labels.get(n.project_id, "Inbox"),
                                 datetime.fromisoformat(n.updated_utc).timestamp(),
                                 project_id=n.project_id, revision=n.revision)
                          for n in notes)
            roots = [] if self.inbox_only else store.list_roots()
            GLib.idle_add(self._loaded, cancel, inbox, projects, roots, 0, not roots, "", notes)
            if not roots or cancel.is_set():
                return
            files, skipped = scan_folders(roots, cancel.is_set)
            if not cancel.is_set():
                GLib.idle_add(self._loaded, cancel, (*inbox, *files), projects, roots, skipped, True, "")
        except (OSError, ValueError) as exc:
            GLib.idle_add(self._loaded, cancel, (), (), [], 0, True, str(exc))

    def _loaded(self, cancel, sources, projects, roots, skipped, done, error, notes=()):
        if cancel.is_set():
            return False
        if notes:
            by_id = {note.id: note for note in notes}
            for tab in self.app.get_all_tabs():
                if tab.note_binding and not tab.dirty and tab.note_binding.note_id in by_id:
                    tab.refresh_note(by_id[tab.note_binding.note_id])
        self._stored = sources
        self._set_projects(projects)
        self._skipped = skipped
        self._scanning = not done
        self._error = error
        if not self.inbox_only:
            selected = self.roots.get_active_text()
            self.roots.remove_all()
            for root in roots:
                self.roots.append_text(str(root))
            self.roots.set_active(roots.index(selected) if selected in roots else 0)
            self.folder_hint.set_visible(not roots)
            self.roots.set_visible(bool(roots))
            self.remove.set_visible(bool(roots))
            self.remove.set_sensitive(bool(roots))
        self._search_changed(keep_checks=not error)
        return False

    def _live_sources(self):
        current = {}
        for tab in self.app.get_all_tabs():
            if not _eligible(tab) or (self.inbox_only and not tab.note_binding):
                continue
            key = _tab_key(tab)
            stamp = (key, tab.edit_generation, tab.display_name, tab.dirty)
            previous = self._cache.get(tab)
            if previous is None or previous[0] != stamp:
                body = tab.get_text()
                title = tab.display_name
                if key[0] == "inbox" or (key[0] == "draft" and title == "Untitled.md"):
                    title = note_title(body)
                source = Source(key, title, body, "Inbox" if key[0] == "inbox" else "This window",
                                tab_id=id(tab), dirty=tab.dirty)
                previous = stamp, source
            current[tab] = previous
        self._cache = current
        return tuple(source for _, source in current.values())

    def _search_changed(self, *_, keep_checks=False):
        self._query_cancel.set()
        cancel = self._query_cancel = threading.Event()
        if self._query_job is not None:
            self._query_job.cancel()
        # Don't lose checked Inbox or live passages when a folder scan finishes.
        if not keep_checks:
            self._selected.clear()
        self._pages.clear()
        self.save_excerpts.hide()
        self.open_hint.hide()
        self.model.clear()
        self.status.set_text(self._error or "Searching…")
        scopes = {name for name, button in self.scopes.items() if button.get_active()}
        self._query_job = self._matcher.submit(self._match, cancel, self._stored,
                                               self._live_sources(), scopes, self.search.get_text(),
                                               self.project_filter.get_active_id())

    def _match(self, cancel, stored, live, scopes, query, project_filter):
        sources = _filter_sources(stored, live, scopes, project_filter)
        matches = find_matches(sources, query, cancel.is_set)
        if not cancel.is_set():
            GLib.idle_add(self._show_batch, cancel, iter(matches), len(matches))

    def _show_batch(self, cancel, matches, count):
        if cancel.is_set():
            return False
        for _ in range(32):
            match = next(matches, None)
            if match is None:
                break
            source = match.source
            if source.updated > 0:
                date = datetime.fromtimestamp(source.updated).strftime("%Y-%m-%d")
            else:
                date = "Unsaved" if source.is_unsaved else "Open"
            multiple = match.count > 1
            preview = f"{match.count} matches · {match.excerpt}" if multiple else match.excerpt
            parent = self.model.append(None, [
                match, source.title, preview, source.label, date,
                not multiple and (source.key, match.line_number) in self._selected, match.count == 1,
            ])
            if multiple:
                # A single placeholder gives the group an expander. No child
                # matches are materialized until the group is opened.
                self.model.append(parent, [None, "", "Loading…", "", "", False, False])
                if any(key == source.key for key, _ in self._selected):
                    self.tree.expand_row(self.model.get_path(parent), False)
        if len(self.model) and self.tree.get_selection().count_selected_rows() == 0:
            self.tree.get_selection().select_path(0)
        self._show_results(count)
        self._summary = f"{count} {'result' if count == 1 else 'results'}"
        if self._skipped:
            self._summary += f" · {self._skipped} skipped"
        if not self.inbox_only and self.roots.get_active() >= 0:
            self._summary += f" · {FILE_LIMIT // (1024 ** 2)} MiB file limit"
        if self._scanning:
            self._summary += " · Searching…"
        self._update_status()
        return len(self.model) < count

    def _expanded(self, tree, parent, path):
        if self.model[self.model.iter_children(parent)][0] is None:
            self._next_page(parent)

    def _next_page(self, parent):
        group = self.model[parent][0]
        key = group.source.key
        cancel = self._query_cancel
        if key not in self._pages:
            self._pages[key] = passages(group, self.search.get_text().casefold(), cancel.is_set)
        iterator = self._pages[key]
        if iterator is None:
            return
        self._pages[key] = None  # disable repeated activation while the page loads
        index = self.model.iter_n_children(parent) - 1
        placeholder = self.model.iter_nth_child(parent, index)
        self.model[placeholder][2] = "Loading…"

        def fill(batch):
            if cancel.is_set():
                return False
            for offset, match in enumerate(batch):
                checked = (key, match.line_number) in self._selected
                values = [match, f"Line {match.line_number}", match.excerpt, "", "", checked, True]
                if offset == 0:
                    # Keep the cursor and expanded state when replacing the placeholder.
                    self.model[placeholder] = values
                else:
                    self.model.append(parent, values)
            if index + len(batch) < group.count:
                self._pages[key] = iterator
                self.model.append(parent, [None, "", "Show more matches…", "", "", False, False])
            else:
                del self._pages[key]
            return False

        def load():
            if not cancel.is_set():
                GLib.idle_add(fill, list(islice(iterator, PAGE_SIZE)))
        self._matcher.submit(load)

    def _update_status(self):
        self.save_excerpts.set_visible(bool(self._selected))
        self.open_hint.set_visible(bool(len(self.model)) and not self._selected)
        if self._selected:
            self.status.set_text(f"{len(self._selected)} selected · Ctrl+Enter to save in Inbox")
        else:
            self.status.set_text(self._error or self._summary)

    def _toggle(self, path):
        row = self.model[path]
        match = row[0]
        if not row[6] or self._saving:
            return
        key = match.source.key, match.line_number
        if row[5]:
            del self._selected[key]
        else:
            self._selected[key] = match
        row[5] = not row[5]
        self._update_status()

    def _save_excerpts(self, *_):
        if self._saving or not self._selected:
            return
        self._saving = True
        self.set_sensitive(False)
        self.status.set_text("Checking selected passages…")
        chosen = tuple(self._selected.values())
        live = self._live_sources()
        store = self.app.note_store

        def finish(note, error):
            if self._closed:
                return False
            self._saving = False
            self.set_sensitive(True)
            if error:
                self.status.set_text(error)
            else:
                self.destroy()
                self.app.open_note(note.id)
            return False

        def save(excerpts):
            try:
                note = store.create_excerpts(excerpts)
            except (ValueError, OSError) as exc:
                GLib.idle_add(finish, None, f"Could not save excerpts: {exc}")
            else:
                GLib.idle_add(finish, note, "")

        def confirm(excerpts):
            if self._closed:
                return False
            # GTK buffers may have changed while checking disk and the Inbox.
            current = {tab.tab_id: tab for tab in self._live_sources()}
            keys = {match.source.key for match in chosen}
            if any(current.get(tab.tab_id) is not tab for tab in live if tab.resolved_key in keys):
                return finish(None, "A tab changed. Refresh the results and select the passages again.")
            self._matcher.submit(save, excerpts)
            return False

        def verify():
            try:
                excerpts = checked_excerpts(chosen, live, store.get)
            except (ValueError, OSError) as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(confirm, excerpts)
        self._matcher.submit(verify)

    def _tree_key(self, tree, event):
        path, _column = tree.get_cursor()
        if path is None:
            return False
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if event.state & Gdk.ModifierType.CONTROL_MASK:
                self._save_excerpts()
            else:
                self._activate(path)
        elif event.keyval == Gdk.KEY_space:
            self._toggle(path)
        elif event.keyval == Gdk.KEY_Right:
            if tree.row_expanded(path):
                path.down()
                tree.set_cursor(path)
            else:
                tree.expand_row(path, False)
        elif event.keyval == Gdk.KEY_Left:
            if not tree.collapse_row(path) and path.up() and path.get_depth():
                tree.set_cursor(path)
        else:
            return False
        return True

    def _key(self, _window, event):
        mask = event.state & Gtk.accelerator_get_default_mod_mask()
        if mask == Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(event.keyval) == Gdk.KEY_f:
            self.search.grab_focus()
            return True
        if event.keyval == Gdk.KEY_Escape:
            for menu in (self.menu, self.folder_menu):
                if menu is not None and menu.panel.get_mapped():
                    menu.panel.popdown()
                    return True
            self.destroy()
            return True
        return False

    def _entry_key(self, _entry, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and event.state & Gdk.ModifierType.CONTROL_MASK:
            self._save_excerpts()
            return True
        if (event.keyval == Gdk.KEY_Right and not self.search.get_selection_bounds()
                and self.search.get_position() == len(self.search.get_text())):
            model, row = self.tree.get_selection().get_selected()
            if row and model.iter_has_child(row):
                path = model.get_path(row)
                self.tree.grab_focus()
                self.tree.set_cursor(path)
                self.tree.expand_row(path, False)
                return True
        if event.keyval not in (Gdk.KEY_Down, Gdk.KEY_Up) or not len(self.model):
            return False
        model, row = self.tree.get_selection().get_selected()
        current = model.get_path(row).get_indices()[0] if row else -1
        delta = 1 if event.keyval == Gdk.KEY_Down else -1
        index = min(len(model) - 1, max(0, current + delta))
        self.tree.get_selection().select_path(index)
        self.tree.scroll_to_cell(index)
        return True

    def _live_tab(self, source):
        for tab in self.app.get_all_tabs():
            if not _eligible(tab):
                continue
            key = _tab_key(tab)
            if source.tab_id is not None:
                cached = self._cache.get(tab)
                if id(tab) == source.tab_id and cached and cached[1].key == key:
                    return tab
            elif key == source.key:
                return tab
        return None

    def _activate(self, path=None):
        row = self.model.get_iter(path) if path is not None else self.tree.get_selection().get_selected()[1]
        if row is None:
            return
        match = self.model[row][0]
        if match is None:
            self._next_page(self.model.iter_parent(row))
            return
        source = match.source
        # A group opens its first current hit. For an explicit child, never
        # substitute another occurrence after a change to the source.
        passage = match if self.model.iter_parent(row) is not None else None
        tab = self._live_tab(source)
        if tab is not None:
            self._revalidate_tab(tab, source, passage)
        elif source.tab_id is not None:
            self.refresh()
        elif source.key[0] == "inbox":
            tab = self.app.open_note(source.key[1])
            if tab is None:
                self.refresh()
            else:
                self._revalidate_tab(tab, source, passage)
        elif source.root:
            cancel = self._query_cancel
            query = self.search.get_text().casefold()

            def reread():
                current = reload_file(source)
                if current is not None:
                    if passage and current.body != source.body:
                        current = None
                    elif not passage and not match_source(current, query, cancel.is_set):
                        current = None
                GLib.idle_add(self._open_file, cancel, current, passage)
            self._matcher.submit(reread)

    def _open_file(self, cancel, source, passage):
        if cancel.is_set():
            return False
        if source is None:
            self.refresh()
            return False
        tab = self.app.open_file(source.key[1], mode="edit")
        if tab is None:
            self.refresh()
        else:
            self._revalidate_tab(tab, source, passage)
        return False

    def _revalidate_tab(self, tab, source, passage):
        # The editor can change between indexing, file reopening, and selecting
        # a row. Match exactly the text the user will see and check its generation.
        body = tab.get_text()
        title = note_title(body) if source.key[0] == "inbox" else tab.display_name
        if source.key[0] == "draft" and title == "Untitled.md":
            title = note_title(body)
        current = replace(source, title=title, body=body)
        generation = tab.edit_generation
        cancel = self._query_cancel
        query = self.search.get_text().casefold()

        def recheck():
            if passage is not None:
                match = passage if current.body == passage.source.body else None
            else:
                match = match_source(current, query, cancel.is_set)
            GLib.idle_add(self._navigate, cancel, generation, tab, match)
        self._matcher.submit(recheck)

    def _navigate(self, cancel, generation, tab, match):
        if cancel.is_set():
            return False
        if match is None or tab.edit_generation != generation or tab not in self.app.get_all_tabs():
            self.refresh()
            return False
        self.app.notebook.set_current_page(self.app.notebook.page_num(tab))
        if tab.edit_generation != generation:  # Switching tabs may load an external edit.
            self.refresh()
            return False
        if not tab.readonly and tab.view_mode == "preview":
            tab.set_view_mode("edit")
        tab.scroll_to_line(match.line_number)
        if not tab.readonly and match.end > match.start:
            buffer = tab.source_buffer
            buffer.select_range(buffer.get_iter_at_offset(match.start), buffer.get_iter_at_offset(match.end))
        self.destroy()
        return False

    def _on_destroy(self, *_):
        if self._closed:
            return
        self._closed = True
        if self._fit_source:
            GLib.source_remove(self._fit_source)
            self._fit_source = 0
        self._scan_cancel.set()
        self._query_cancel.set()
        self._scanner.shutdown(wait=False)
        self._matcher.shutdown(wait=False, cancel_futures=True)
        self._stored = ()
        self._cache.clear()
        self._pages.clear()
        self._selected.clear()
