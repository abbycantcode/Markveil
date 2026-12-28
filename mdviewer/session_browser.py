"""GTK session picker shared by the launcher and the Agents sidebar."""

from __future__ import annotations

import shlex
import sqlite3
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from mdviewer.agent_sessions import DAY, NAMES, recent_sessions  # noqa: E402
from mdviewer.controls import ActionMenu, fit_dialog_width, icon_button, search_field  # noqa: E402
from mdviewer.session_resume import resume, resume_command  # noqa: E402


def _label(text, style="env-meta"):
    label = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    if style:
        label.get_style_context().add_class(style)
    return label


def _copy(text):
    Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)


class SessionBrowser(Gtk.Box):
    def __init__(self, source, compact, back, export=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.source = source
        self._export = export
        self._closed = False
        self.connect("destroy", self._close)
        self._sessions = []
        self._error = False
        self._loading = False

        heading = Gtk.Box(spacing=6)
        self.back = icon_button("go-previous-symbolic", "Back to agents")
        self.back.connect("clicked", lambda _: back())
        heading.add(self.back)
        heading.pack_start(_label(NAMES[source], "sidebar-section-title"), True, True, 0)
        self.count = _label("")
        heading.add(self.count)
        self.refresh = icon_button("view-refresh-symbolic", "Refresh sessions")
        self.refresh.connect("clicked", self._load)
        heading.add(self.refresh)
        self.pack_start(heading, False, False, 0)

        self.search = Gtk.SearchEntry(placeholder_text="Search sessions", width_chars=10)
        self.search.get_accessible().set_name("Search sessions by text, folder or ID")
        self.search.connect("search-changed", self._render)
        self.pack_start(search_field(self.search), False, False, 0)
        ranges = Gtk.Box(homogeneous=True)
        ranges.get_style_context().add_class("session-ranges")
        self.ranges = {}
        group = None
        for days, name in ((1, "1D"), (7, "7D"), (30, "1M")):
            button = Gtk.RadioButton.new_with_label_from_widget(group, name)
            button.set_mode(False)
            button.set_relief(Gtk.ReliefStyle.NONE)
            hint = "Last 24 hours" if days == 1 else f"Last {days} days"
            button.set_tooltip_text(hint)
            button.get_accessible().set_name(hint)
            self.ranges[days] = button
            ranges.add(button)
            group = button
        self.ranges[7].set_active(True)
        for button in self.ranges.values():
            button.connect("toggled", lambda b: b.get_active() and self._render())
        self.pack_start(ranges, False, False, 0)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.get_style_context().add_class("env-results")
        self.list.connect("row-activated", self._activate)
        self.empty = Gtk.Label(xalign=0, wrap=True, max_width_chars=20)
        self.empty.get_style_context().add_class("env-empty")
        self.list.set_placeholder(self.empty)
        self.empty.show()
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        if not compact:
            self.scroll.set_propagate_natural_height(True)
            self.scroll.set_max_content_height(300)
        self.scroll.add(self.list)
        self.pack_start(self.scroll, True, True, 0)
        self._load()

    def _close(self, *_):
        self._closed = True
        self._sessions.clear()
        self._filtered.clear()

    def _load(self, *_):
        self._loading = True
        self.refresh.set_sensitive(False)
        self._sessions.clear()
        self._render()

        def worker():
            try:
                entries = recent_sessions(self.source, export=self._export)
            except (OSError, sqlite3.Error, TypeError, ValueError):
                entries = None
            GLib.idle_add(self._loaded, entries)

        threading.Thread(target=worker, daemon=True).start()

    def _loaded(self, entries):
        if self._closed:
            return
        self._loading = False
        self._error = entries is None
        self._sessions = entries or []
        self.refresh.set_sensitive(True)
        self._render()

    def _render(self, *_):
        for row in self.list.get_children():
            row.destroy()
        self.scroll.get_vadjustment().set_value(0)
        query = self.search.get_text().strip()
        days = next(d for d, button in self.ranges.items() if button.get_active())
        cutoff = time.time() - days * DAY
        self._filtered = [r for r in self._sessions if r.updated >= cutoff and r.matches(query)]
        count = len(self._filtered)
        self.count.set_text(f"{count:,} session" + ("s" if count != 1 else "") if count else "")
        if self._loading:
            message = "Reading local sessions…"
        elif self._error:
            message = (
                "Choose an extracted conversations JSON file up to 128 MiB."
                if self._export
                else "Couldn’t read local history. Try refreshing."
            )
        elif query:
            message = "No matching sessions in this period."
        else:
            message = "No local sessions in this period."
        self.empty.set_text(message)
        self._append(0)

    def _append(self, start):
        end = min(start + 30, len(self._filtered))
        previous = None
        if start:
            previous = datetime.fromtimestamp(self._filtered[start - 1].updated).date()
        for entry in self._filtered[start:end]:
            stamp = datetime.fromtimestamp(entry.updated)
            if stamp.date() != previous:
                header = Gtk.ListBoxRow(activatable=False, selectable=False, can_focus=False)
                header.add(_label(stamp.strftime("%a, %d %b %Y"), "sidebar-section-title"))
                self.list.add(header)
                previous = stamp.date()
            self._row(entry, stamp)
        if end < len(self._filtered):
            more = Gtk.ListBoxRow()
            more.offset = end
            more.add(_label(f"Show {min(len(self._filtered) - end, 30)} more", "env-more"))
            self.list.add(more)
        self.list.show_all()

    def _row(self, entry, stamp):
        row = Gtk.ListBoxRow()
        row.entry = entry
        line = Gtk.Box(spacing=4)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        when = stamp.strftime("%H:%M")
        folder = Path(entry.cwd).name if entry.cwd else ""
        short_id = entry.id if len(entry.id) <= 16 else f"{entry.id[:6]}…{entry.id[-6:]}"
        meta = " · ".join(filter(None, (when, folder, short_id)))
        title = entry.title or entry.preview or entry.id
        text.add(_label(meta))
        if entry.title and entry.preview:
            text.add(_label(entry.title, "env-name"))
        if entry.preview or entry.title:
            body = _label(entry.preview or entry.title, "" if entry.preview else "env-name")
            body.set_line_wrap(True)
            body.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            body.set_lines(2)
            text.add(body)
        line.pack_start(text, True, True, 0)
        row.get_accessible().set_name(f"{title}, {when}, {folder}, {entry.id}")
        hint = "\n".join(filter(None, (entry.title, entry.preview, entry.cwd, entry.id)))
        text.set_tooltip_text(hint)
        menu = row.menu = ActionMenu("Session actions")
        command = resume_command(self.source, entry)
        if command:
            launch = menu.action("Resume in terminal", lambda: self._open(entry))
            launch.set_tooltip_text(f"{entry.cwd or Path.home()}\n{shlex.join(command)}")
        if self.source in ("codex", "antigravity", "t3code", "chatgpt"):
            label = {"chatgpt": "Open on chatgpt.com", "t3code": "Open in local T3 Code"}.get(
                self.source, "Open in " + NAMES[self.source]
            )
            menu.action(label, lambda: self._open(entry, desktop=True))
        if command:
            menu.action("Copy resume command", lambda: _copy(shlex.join(command)))
        menu.action("Copy session ID", lambda: _copy(entry.id))
        if entry.title or entry.preview:
            menu.action("Copy title" if entry.title else "Copy preview", lambda: _copy(title))
        if entry.cwd:
            menu.action("Copy folder path", lambda: _copy(entry.cwd))
        menu.set_valign(Gtk.Align.START)
        line.add(menu)
        row.add(line)
        self.list.add(row)

    def _activate(self, _, row):
        if hasattr(row, "offset"):
            index = row.get_index()
            row.destroy()
            self._append(row.offset)
            next_row = self.list.get_row_at_index(index)
            if next_row and not next_row.get_can_focus():
                next_row = self.list.get_row_at_index(index + 1)
            if next_row:
                next_row.grab_focus()
        elif hasattr(row, "menu"):
            row.menu.set_active(True)

    def _open(self, entry, desktop=False):
        def worker():
            try:
                resume(self.source, entry, desktop=desktop)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                GLib.idle_add(self._failed, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _failed(self, detail):
        if self._closed:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self.get_toplevel(),
            modal=True,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text="Couldn’t open session",
        )
        dialog.format_secondary_text(detail)
        fit_dialog_width(dialog)
        dialog.connect("response", lambda w, _: w.destroy())
        dialog.show_all()
