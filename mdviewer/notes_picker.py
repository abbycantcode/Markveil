"""Studio's local picker for Inbox notes, live documents, and selected folders."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
import threading

import gi

from mdviewer.notes_search import FILE_LIMIT, Source, find_matches, match_source, reload_file, scan_folders
from mdviewer.notes_store import note_title

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402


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


def _filter_sources(stored, live, scopes):
    sources = {source.key: source for source in stored}
    for tab_source in live:
        if tab_source.key != tab_source.resolved_key:
            tab_source = replace(tab_source, key=tab_source.resolved_key)
        backing = sources.get(tab_source.key)
        if backing is not None:
            tab_source = replace(tab_source, root=backing.root, label=backing.label,
                                 updated=0 if tab_source.dirty else backing.updated)
        sources[tab_source.key] = tab_source
    return [s for s in sources.values() if
            (s.key[0] == "inbox" and "Inbox" in scopes)
            or (s.tab_id is not None and s.key[0] != "inbox" and "This window" in scopes)
            or (s.root and "Selected folders" in scopes)]


class NotesPicker(Gtk.Window):
    def __init__(self, app, inbox_only=False):
        super().__init__(title="Inbox" if inbox_only else "Find Notes",
                         transient_for=app.window, modal=True, destroy_with_parent=True)
        self.app = app
        self.inbox_only = inbox_only
        self.set_default_size(760, 460)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)

        # The folder scan and query workers are independent, so typing can
        # search live drafts and the Inbox while the disk scan is in flight.
        self._scanner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="note-folder")
        self._matcher = ThreadPoolExecutor(max_workers=1, thread_name_prefix="note-match")
        self._scan_cancel = threading.Event()
        self._query_cancel = threading.Event()
        self._query_job = None
        self._stored = ()
        self._cache = {}
        self._skipped = 0
        self._scanning = True
        self._error = ""
        self._closed = False

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, border_width=12)
        self.add(content)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Find a title or passage")
        self.search.get_accessible().set_name("Find notes")
        content.pack_start(self.search, False, False, 0)

        controls = Gtk.Box(spacing=8)
        content.pack_start(controls, False, False, 0)
        self.scopes = {}
        for label in (("Inbox",) if inbox_only else ("Inbox", "This window", "Selected folders")):
            toggle = Gtk.CheckButton.new_with_label(label)
            toggle.set_active(True)
            controls.pack_start(toggle, False, False, 0)
            self.scopes[label] = toggle
            toggle.connect("toggled", self._search_changed)
        refresh = Gtk.Button.new_with_label("Refresh")
        refresh.connect("clicked", lambda *_: self.refresh())
        controls.pack_end(refresh, False, False, 0)

        self.model = Gtk.ListStore(object, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.model)
        self.tree.set_enable_search(False)
        self.tree.get_accessible().set_name("Matching notes")
        for i, (label, width) in enumerate((("Title", 145), ("Passage", 245),
                                           ("Source", 110), ("Date", 100)), 1):
            cell = Gtk.CellRendererText()
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(label, cell, text=i)
            column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            column.set_fixed_width(width)
            column.set_resizable(True)
            column.set_expand(label == "Passage")
            self.tree.append_column(column)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.tree)
        content.pack_start(scroll, True, True, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        content.pack_start(self.status, False, False, 0)
        if not inbox_only:
            self._folder_controls(content)
        self.search.connect("changed", self._search_changed)
        self.search.connect("activate", lambda *_: self._activate())
        self.search.connect("stop-search", lambda *_: self.destroy())
        self.search.connect("key-press-event", self._entry_key)
        self.tree.connect("row-activated", lambda *_: self._activate())
        self.connect("key-press-event", self._key)
        self.connect("destroy", self._on_destroy)
        self.connect("show", self._shown)

    def _folder_controls(self, content):
        controls = Gtk.Box(spacing=6)
        self.roots = Gtk.ComboBoxText()
        self.roots.get_accessible().set_name("Selected folder path")
        controls.pack_start(self.roots, True, True, 0)
        add = Gtk.Button.new_with_label("Add folder…")
        add.connect("clicked", self._choose_folder)
        controls.add(add)
        self.remove = Gtk.Button.new_with_label("Remove folder")
        self.remove.set_sensitive(False)
        self.remove.connect("clicked", lambda *_: self._change_root(
            self.app.note_store.remove_root, self.roots.get_active_text()))
        controls.add(self.remove)
        content.pack_start(controls, False, False, 0)
        content.pack_start(Gtk.Label(label="Removing a folder stops searching it. Its files stay in place.",
                                     xalign=0), False, False, 0)

    def _choose_folder(self, _button):
        chooser = Gtk.FileChooserDialog(title="Add folder to Find Notes", transient_for=self,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER)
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
            inbox = tuple(Source(("inbox", n.id), n.title, n.body, "Inbox",
                                 datetime.fromisoformat(n.updated_utc).timestamp())
                          for n in store.list_recent())
            roots = [] if self.inbox_only else store.list_roots()
            GLib.idle_add(self._loaded, cancel, inbox, roots, 0, not roots, "")
            if not roots or cancel.is_set():
                return
            files, skipped = scan_folders(roots, cancel.is_set)
            if not cancel.is_set():
                GLib.idle_add(self._loaded, cancel, (*inbox, *files), roots, skipped, True, "")
        except (OSError, ValueError) as exc:
            GLib.idle_add(self._loaded, cancel, (), [], 0, True, str(exc))

    def _loaded(self, cancel, sources, roots, skipped, done, error):
        if cancel.is_set():
            return False
        self._stored = sources
        self._skipped = skipped
        self._scanning = not done
        self._error = error
        if not self.inbox_only:
            selected = self.roots.get_active_text()
            self.roots.remove_all()
            for root in roots:
                self.roots.append_text(str(root))
            self.roots.set_active(roots.index(selected) if selected in roots else 0)
            self.remove.set_sensitive(bool(roots))
        self._search_changed()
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

    def _search_changed(self, *_):
        self._query_cancel.set()
        cancel = self._query_cancel = threading.Event()
        if self._query_job is not None:
            self._query_job.cancel()
        self.model.clear()
        self.status.set_text(self._error or "Searching…")
        scopes = {name for name, button in self.scopes.items() if button.get_active()}
        self._query_job = self._matcher.submit(self._match, cancel, self._stored,
                                               self._live_sources(), scopes, self.search.get_text())

    def _match(self, cancel, stored, live, scopes, query):
        sources = _filter_sources(stored, live, scopes)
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
            date = datetime.fromtimestamp(source.updated).strftime("%Y-%m-%d") if source.updated > 0 else "Open draft"
            self.model.append([match, source.title, match.excerpt, source.label, date])
        if len(self.model) and self.tree.get_selection().count_selected_rows() == 0:
            self.tree.get_selection().select_path(0)
        if self._error:
            self.status.set_text(self._error)
        else:
            summary = f"{count} {'result' if count == 1 else 'results'}"
            if not self.inbox_only:
                summary += f" · {self._skipped} skipped · {FILE_LIMIT // (1024 ** 2)} MiB file limit"
            self.status.set_text(summary + (" · Searching…" if self._scanning else ""))
        return len(self.model) < count

    def _key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.destroy()
            return True
        return False

    def _entry_key(self, _entry, event):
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

    def _activate(self):
        model, row = self.tree.get_selection().get_selected()
        if row is None:
            return
        source = model[row][0].source
        tab = self._live_tab(source)
        if tab is not None:
            self._revalidate_tab(tab, source)
        elif source.tab_id is not None:
            self.refresh()
        elif source.key[0] == "inbox":
            tab = self.app.open_note(source.key[1])
            if tab is None:
                self.refresh()
            else:
                self._revalidate_tab(tab, source)
        elif source.root:
            cancel = self._query_cancel
            query = self.search.get_text().casefold()

            def reread():
                current = reload_file(source)
                match = match_source(current, query) if current is not None else None
                GLib.idle_add(self._open_file, cancel, current, match)
            self._matcher.submit(reread)

    def _open_file(self, cancel, source, match):
        if cancel.is_set():
            return False
        if match is None:
            self.refresh()
            return False
        tab = self.app.open_file(source.key[1], mode="edit")
        if tab is None:
            self.refresh()
        else:
            self._revalidate_tab(tab, source)
        return False

    def _revalidate_tab(self, tab, source):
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
            match = match_source(current, query)
            GLib.idle_add(self._navigate, cancel, generation, tab, match)
        self._matcher.submit(recheck)

    def _navigate(self, cancel, generation, tab, match):
        if cancel.is_set():
            return False
        if match is None or tab.edit_generation != generation or tab not in self.app.get_all_tabs():
            self.refresh()
            return False
        self.app.notebook.set_current_page(self.app.notebook.page_num(tab))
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
        self._scan_cancel.set()
        self._query_cancel.set()
        self._scanner.shutdown(wait=False)
        self._matcher.shutdown(wait=False, cancel_futures=True)
        self._stored = ()
        self._cache.clear()
