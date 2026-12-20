"""A transient, local switcher for Markveil windows. Never reads document bodies."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from heapq import nsmallest
from os.path import isfile
from pathlib import Path

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402

from mdviewer.appearance import ThemeSample  # noqa: E402
from mdviewer.artwork import DocumentGlyph  # noqa: E402
from mdviewer.controls import search_field, text_scale  # noqa: E402
from mdviewer.themes import THEMES  # noqa: E402


@dataclass(frozen=True)
class Target:
    title: str
    group: str
    icon: str
    activate: Callable[[], object]
    hint: str = ""
    keys: str = ""
    theme: str = ""
    path: str = ""


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c))


def _rank(target, query):
    name = _fold(target.title.rstrip("…"))
    if query == name:
        return 0
    if name.startswith(query):
        return 1
    if query in name:
        return 2
    words = query.split()
    if all(word in name for word in words):
        return 3
    fields = f"{name} {_fold(target.hint)} {target.group.lower()} {target.keys.lower()}"
    if all(word in fields for word in words):
        return 4
    # Keep abbreviations such as "rpln" below all literal matches.
    remaining = iter(name)
    return 5 if len(query) >= 3 and all(c in remaining for c in query) else None


def _open_tab(app, tab):
    index = app.notebook.page_num(tab)
    if index != -1:
        app._show_workspace("documents")
        app._return_to_document()
        app.notebook.set_current_page(index)


def _open_board(app, board_id):
    app._show_workspace("boards")
    page = app._tools["boards"]
    if any(b["id"] == board_id for b in page.boards):
        page.select(board_id)


def _parent(path):
    if not path:
        return ""
    parent = Path(path).parent
    try:
        return str(Path("~") / parent.relative_to(Path.home()))
    except ValueError:
        return str(parent)


_ACTION_ICONS = {
    "new_tab": "edit", "open_file": "folder", "save": "save", "save_as": "save",
    "open_search": "search", "toggle_watch": "watch", "preferences": "settings",
    "quick_note": "note", "open_inbox": "inbox", "find_notes": "search",
    "clipboard_history": "history", "open_clipboard": "clipboard", "reopen_tab": "history",
    "add_comment": "comments", "ask_agent": "agent", "copy_file_path": "link",
    "open_diff_picker": "split", "resume_work": "history", "cycle_theme": "theme",
}


def _show_inspector(app, name):
    if not app.sidebar.get_visible():
        app.action_toggle_sidebar()
    app.sidebar.set_active_tab(name)


def _actions(app, tab):
    in_header = {
        app._menu_save: app._save_btn,
        app._menu_find: app._search_btn,
        app._menu_watch: app._watch_btn,
    }
    for button, callback, keys in app._command_actions:
        if not button.get_sensitive() or callback == app.action_boards:
            continue
        title = button.caption.get_text()
        # At different widths these commands move between the title bar and menu.
        if not button.get_visible() and (button not in in_header or not in_header[button].get_visible()):
            continue
        if button == app._menu_watch and tab:
            title = "Stop watching" if tab.watch_enabled else "Watch file"
        name = callback.__name__.removeprefix("action_")
        yield Target(title, "Commands", _ACTION_ICONS.get(name, "menu"), callback, keys=keys)
    if tab:
        yield Target("Reload", "Commands", "history", app.action_reload, keys="Ctrl+R")
        yield Target("Zoom in", "Commands", "search", partial(app.adjust_zoom, .1), keys="Ctrl++")
        yield Target("Zoom out", "Commands", "search", partial(app.adjust_zoom, -.1), keys="Ctrl+-")
        yield Target("Reset zoom", "Commands", "search", partial(app.set_zoom, 1.), keys="Ctrl+0")
        if not app.quick_mode:
            yield Target("Toggle sidebar", "Commands", "sidebar", app.action_toggle_sidebar, keys="Ctrl+B")
            for key, title, icon in (("outline", "Outline", "outline"), ("context", "Context", "context"),
                                     ("comments", "Review comments", "comments"), ("env", "Agents", "agent")):
                yield Target(f"Show {title}", "Commands", icon, partial(_show_inspector, app, key))
            status = app._menu_status_bar_btn
            title = "Hide status bar" if status.get_active() else "Show status bar"
            yield Target(title, "Commands", "settings", partial(status.set_active, not status.get_active()))
        if app._mode_selector.get_visible():
            for mode in ("preview", "split", "edit"):
                yield Target(f"{mode.title()} view", "Commands", mode, partial(app._on_mode_changed, mode))
            yield Target("Find and replace", "Commands", "search", partial(app.action_open_search, True),
                         keys="Ctrl+H")


def _catalog(app, workspaces, document):
    current = app.get_active_tab()
    tabs = app.get_all_tabs()
    for tab in sorted(tabs, key=lambda t: t is current):
        yield Target(app._tab_title(tab), "Open documents", "file", partial(_open_tab, app, tab),
                     "Current" if tab is current else _parent(tab.current_file), path=tab.current_file or "")
    opened = {tab.current_file for tab in tabs}
    for group, paths in (("Pinned files", app.config.pinned_files), ("Recent files", app.config.recent_files)):
        for path in paths:
            if path not in opened and isfile(path):
                yield Target(Path(path).name, group, "file", partial(app.open_file, path), _parent(path), path=path)
                opened.add(path)
    for index, (key, name, icon) in enumerate(workspaces):
        if key == "home" and not current:
            continue
        keys = "Alt+Home" if key == "home" else f"Alt+{index}"
        yield Target(name, "Workspaces", icon, partial(app._show_workspace, key), keys=keys)
    if "boards" in app._tools:
        for board in app._tools["boards"].boards:
            yield Target(board["name"], "Boards", "board-hash", partial(_open_board, app, board["id"]),
                         board["project"] + (" · Archived" if board["closed"] else ""))
    yield from _actions(app, document)
    for key, spec in THEMES.items():
        yield Target(spec.name, "Themes", "theme", partial(app.set_theme, key),
                     "Selected" if key == app.config.theme else "", theme=key)
    yield Target("Follow system", "Themes", "theme", partial(app.set_theme, "auto"),
                 "Selected" if app.config.theme == "auto" else "")


def _styled(widget, css_class):
    widget.get_style_context().add_class(css_class)
    return widget


class Navigator(Gtk.EventBox):
    """Window-local modal. Closing restores focus before invoking a command."""

    def __init__(self, app, workspaces):
        super().__init__(visible_window=False)
        self.app = app
        self.previous = app.window.get_focus()
        doc = app.get_active_tab() if app._workspace == "documents" else None
        self.targets = list(_catalog(app, workspaces, doc))
        self.document = doc if doc and not doc.diff_active else None
        self.get_accessible().set_name("Search Markveil")
        shade = _styled(Gtk.Box(), "navigator-shade")
        self.add(shade)
        panel = self.panel = _styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                             valign=Gtk.Align.START, halign=Gtk.Align.CENTER), "navigator")
        shade.pack_start(panel, True, True, 0)
        bar = _styled(Gtk.Box(spacing=8), "navigator-query")
        bar.add(Gtk.Image.new_from_icon_name("markveil-search-symbolic", Gtk.IconSize.LARGE_TOOLBAR))
        self.entry = Gtk.Entry(width_chars=4, placeholder_text="Search Markveil")
        self.entry.get_accessible().set_name("Search documents, workspaces, commands and themes")
        bar.pack_start(search_field(self.entry), True, True, 0)
        close = _styled(Gtk.Button(label="Esc", valign=Gtk.Align.CENTER), "navigator-keys")
        close.get_accessible().set_name("Dismiss search")
        close.connect("clicked", lambda *_: self.close())
        bar.add(close)
        panel.add(bar)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_propagate_natural_height(True)
        self.rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True)
        self.rows.set_header_func(self._group)
        self.rows.connect("row-activated", self._activate)
        self.rows.connect("row-selected", self._describe)
        self.empty = _styled(Gtk.Label(wrap=True, xalign=.5, justify=Gtk.Justification.CENTER,
                                       margin=18), "navigator-hint")
        self.rows.set_placeholder(self.empty)
        self.scroll.add(self.rows)
        panel.pack_start(self.scroll, True, True, 0)

        footer = self.footer = _styled(Gtk.Box(spacing=6), "navigator-footer")
        for prefix, name in ((">", "Commands"), ("#", "Headings"), (":", "Line")):
            if not self.document and prefix != ">":
                continue
            button = Gtk.Button()
            content = Gtk.Box(spacing=5)
            content.add(_styled(Gtk.Label(label=prefix), "navigator-keys"))
            content.add(Gtk.Label(label=name))
            button.add(content)
            button.get_accessible().set_name(f"Search {name.lower()} ({prefix})")
            button.connect("clicked", lambda _, key=prefix: self._scope(key))
            footer.add(button)
        self.accept = _styled(Gtk.Label(label="Open  ↵"), "navigator-accept")
        footer.pack_end(self.accept, False, False, 4)
        panel.add(footer)

        self.connect("button-press-event", self._pressed)
        self.connect("size-allocate", self._fit)
        self.entry.connect("changed", self._populate)
        self.entry.connect("activate", lambda *_: self._activate(self.rows, self.rows.get_selected_row()))

    def present(self, initial):
        overlay = self.app._overlay
        overlay.add_overlay(self)
        self.show_all()
        self._fit(self, overlay.get_allocation())
        self.grab_add()
        self._scope(initial)

    def _scope(self, key):
        self.entry.grab_focus()
        if self.entry.get_text() == key:
            self._populate()
        else:
            self.entry.set_text(key)
        self.entry.set_position(-1)

    def _fit(self, _, allocation):
        scale = text_scale(self)
        width = min(round(608 * scale), max(1, allocation.width - 24))
        height = min(round(472 * scale), max(1, allocation.height - 24))
        self.panel.set_size_request(width, -1)
        self.scroll.set_max_content_height(max(60, height - round(103 * scale)))
        self.panel.set_margin_top(min((allocation.height - height) // 2, round(allocation.height * .13))
                                  if allocation.height > height else 0)
        self.accept.set_visible(width > 404 * scale)
        self.footer.set_visible(width > 302 * scale and height > 230 * scale)

    def _pressed(self, _, event):
        # Events from a pointer grab can have coordinates relative to another window.
        _, x, y = self.get_window().get_origin()
        left, top = self.panel.translate_coordinates(self, 0, 0)
        if not (left <= event.x_root - x < left + self.panel.get_allocated_width() and
                top <= event.y_root - y < top + self.panel.get_allocated_height()):
            self.close()
            return True
        return False

    def close(self):
        if self.app._navigator is not self:
            return
        self.app._navigator = None
        self.grab_remove()
        self.destroy()
        if self.previous and self.previous.get_mapped() and self.previous.get_toplevel() == self.app.window:
            self.app.window.set_focus(self.previous)

    def _matches(self, raw):
        text = raw.strip()
        prefix = text[:1]
        self.empty.set_text("No matches. Try a different name or command.")
        if prefix == ":":
            if not self.document:
                self.empty.set_text("Open a document to jump to a line.")
                return []
            count = self.document.source_buffer.get_line_count()
            self.empty.set_text(f"Enter a line number from 1 to {count:,}.")
            number = text[1:].strip()
            if number.isdecimal() and len(number) < 12 and 1 <= int(number) <= count:
                return [Target(f"Go to line {int(number):,}", "Line", "board-hash",
                               partial(self.document.scroll_to_line, int(number)), self.document.display_name)]
            return []
        targets = self.targets
        if prefix == ">":
            targets = [t for t in targets if t.group == "Commands"]
            text = text[1:].strip()
        elif prefix == "#":
            text = text[1:].strip()
            targets = []
            if not self.document or not self.document.headings:
                self.empty.set_text("This document has no headings." if self.document else
                                    "Open a document to search its headings.")
        if self.document and (prefix == "#" or text and prefix != ">"):
            targets = targets + [
                Target(h.text, "Headings", "outline", partial(self.app._on_sidebar_heading_clicked, h),
                       f"H{h.level}  ·  Line {h.line}") for h in self.document.headings
            ]
        if not text:
            return targets[:60]
        query = _fold(text)
        ranked = ((score, i, target) for i, target in enumerate(targets)
                  if (score := _rank(target, query)) is not None)
        return [target for _, _, target in nsmallest(60, ranked)]

    def _populate(self, *_):
        for row in self.rows.get_children():
            row.destroy()
        targets = self._matches(self.entry.get_text())
        groups = {target.group for target in targets}
        self._group_title = None
        if self.entry.get_text().strip():
            self._group_title = groups.pop() if len(groups) == 1 else "Results"
        for target in targets:
            row = Gtk.ListBoxRow(can_focus=False)
            row.target = target
            row.get_accessible().set_name(", ".join(filter(None, (
                target.title, target.hint, target.keys, target.group))))
            box = Gtk.Box(spacing=11)
            if target.theme:
                box.add(ThemeSample(THEMES[target.theme]))
            elif target.icon == "file":
                box.add(DocumentGlyph(target.path))
            else:
                icon = target.icon if target.icon.endswith("-symbolic") else f"markveil-{target.icon}-symbolic"
                box.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            label = Gtk.Label(label=target.title, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
            box.pack_start(label, True, True, 0)
            if target.keys:
                keys = target.keys.replace("+", " ").rstrip() + (" +" if target.keys.endswith("++") else "")
                box.add(_styled(Gtk.Label(label=keys, valign=Gtk.Align.CENTER), "navigator-keys"))
            elif target.hint:
                box.add(_styled(Gtk.Label(label=target.hint, xalign=1, max_width_chars=28,
                                          ellipsize=Pango.EllipsizeMode.START), "navigator-hint"))
            if target.hint:
                row.set_tooltip_text(f"{target.title} · {target.hint}")
            row.add(box)
            self.rows.add(row)
        self.rows.show_all()
        self.empty.show()
        first = self.rows.get_row_at_index(0)
        self.rows.select_row(first)
        self.scroll.get_vadjustment().set_value(0)
        if not first:
            self.entry.get_accessible().set_description(self.empty.get_text())
            self.accept.set_text("")

    def _group(self, row, above):
        if above and (self.entry.get_text().strip() or row.target.group == above.target.group):
            row.set_header(None)
        else:
            title = self._group_title or row.target.group
            row.set_header(_styled(Gtk.Label(label=title, xalign=0, visible=True), "navigator-group"))

    def _describe(self, _, row):
        if row:
            self.entry.get_accessible().set_description(row.get_accessible().get_name())
            verb = {"Commands": "Run", "Themes": "Apply", "Headings": "Jump", "Line": "Jump"}
            self.accept.set_text(verb.get(row.target.group, "Open") + "  ↵")

    def _activate(self, _, row):
        if row and self.app._navigator is self:
            activate = row.target.activate
            self.close()
            activate()

    def key_press(self, key, state):
        if key == Gdk.KEY_Escape or (state == Gdk.ModifierType.CONTROL_MASK and key == Gdk.KEY_k):
            self.close()
            return True
        if key == Gdk.KEY_p and state == (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            self._scope(">")
            return True
        if state and state != Gdk.ModifierType.SHIFT_MASK:
            return False
        offsets = {Gdk.KEY_Down: 1, Gdk.KEY_Up: -1, Gdk.KEY_Page_Down: 6, Gdk.KEY_Page_Up: -6,
                   Gdk.KEY_Tab: 1, Gdk.KEY_ISO_Left_Tab: -1}
        if key not in offsets:
            return False
        rows = self.rows.get_children()
        if rows:
            current = self.rows.get_selected_row()
            i = (current.get_index() if current else 0) + offsets[key]
            index = i % len(rows) if abs(offsets[key]) == 1 else min(len(rows)-1, max(0, i))
            row = rows[index]
            self.rows.select_row(row)
            bounds = row.get_allocation()
            self.scroll.get_vadjustment().clamp_page(bounds.y if index else 0, bounds.y + bounds.height)
        return True
