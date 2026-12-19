"""Studio's Live Clipboard workspace, backed by the session history service."""

from __future__ import annotations

import json
from dataclasses import asdict
from types import SimpleNamespace

from gi.repository import Gio, GLib, Gtk, Pango

from mdviewer import clipboard
from mdviewer.controls import icon_button
from mdviewer.history import History, HistoryEntry, HistoryLimits, HistoryPreferences, _preview, picker_id
from mdviewer.history_ipc import INTERFACE, launch, object_path
from mdviewer.history_picker import HistoryContent, _clip_metadata
from mdviewer.history_studio import markveil_peer


class HistoryClient:
    """Cache the visible list in RAM. Discard it on lock, disconnect or tab switch."""

    def __init__(self, studio, page):
        self.studio = studio
        self.page = page
        self.bus = studio.get_dbus_connection()
        self.name = picker_id()
        self.path = object_path(self.name)
        self.owner = None
        self.watch = self.subscription = self.timer = 0
        self.generation = 0
        self.project_session = self
        self._reset()

    def _reset(self):
        self.preferences = HistoryPreferences()
        self.history = History()
        self.projects = {}
        self.active_project = self.capture = None
        self.paused = self.all_paused = self.observing = self.lock_known = False
        self.capture_available = self.disable_pending = False
        self.capture_error = self.status = ""
        self.locked = True

    def start(self, *_):
        if self.watch:
            return
        self._offline("Connecting to clipboard history…")
        if self.bus is None:
            self._offline("Clipboard history needs a desktop session bus.")
            return
        self.watch = Gio.bus_watch_name_on_connection(
            self.bus, self.name, Gio.BusNameWatcherFlags.NONE, self._connected, self._missing,
        )

    def _missing(self, *_):
        self._disconnect()
        self._offline("Connecting to clipboard history…")
        try:
            launch(["--clipboard-history-attach"])
            self.timer = GLib.timeout_add_seconds(5, self._timeout)
        except OSError:
            self._timeout()

    def _timeout(self):
        self.timer = 0
        self._offline("Clipboard history is unavailable. Reopen the tab to try again.")
        return GLib.SOURCE_REMOVE

    def _connected(self, bus, name, owner):
        self._disconnect()
        if not markveil_peer(bus, owner):
            self._offline("Could not verify the clipboard service for this installation.")
            return
        self.owner = owner
        self.startup_tries = 0
        self.subscription = bus.signal_subscribe(
            owner, INTERFACE, "HistoryChanged", self.path, None, Gio.DBusSignalFlags.NONE, self._changed,
        )
        self._read()

    def _offline(self, message):
        self._reset()
        if self.page._batch:
            self.page._batch.destroy()
        self.page.refresh()
        self.page.pages.set_sensitive(False)
        self.page.actions.set_sensitive(False)
        self.page.empty.set_text(message)
        self.page.notice_panel.hide()

    def _disconnect(self):
        self.generation += 1
        self.owner = None
        if self.subscription:
            self.bus.signal_unsubscribe(self.subscription)
            self.subscription = 0
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def stop(self, *_):
        if self.watch:
            Gio.bus_unwatch_name(self.watch)
            self.watch = 0
        if self.owner:
            self.bus.call(*self._request("detach"), None, None)
        self._disconnect()
        self._offline("")
        self.page._cancel_refresh()

    def _request(self, *args):
        return (
            self.owner, self.path, INTERFACE, "Studio",
            GLib.Variant("(s)", (json.dumps(args, ensure_ascii=False),)), GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NO_AUTO_START, 3000, None,
        )

    def _changed(self, *_):
        if self.owner and not self.timer:
            self.timer = GLib.timeout_add(40, self._read)

    def _read(self):
        self.timer = 0
        self.generation += 1
        known = [e.key for e in self.history.entries]
        self.bus.call(*self._request("snapshot", known), self._received, self.generation)
        return GLib.SOURCE_REMOVE

    def _received(self, bus, result, generation):
        if generation != self.generation:
            return
        try:
            data = json.loads(bus.call_finish(result).unpack()[0])
        except GLib.Error as error:
            if error.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_METHOD):
                # Gio acquires its bus name before the startup handler registers our object.
                if self.startup_tries < 5:
                    self.startup_tries += 1
                    self.timer = GLib.timeout_add(180, self._read)
                    return
                self._offline("Clipboard service update needed. Save your work, then sign out and back in.")
            else:
                self._offline("Could not read clipboard history. Reopen the tab to try again.")
            return
        if data["locked"]:
            self.page.search.set_text("")
            self._offline("Clipboard history is locked.")
            return
        prefs = data["preferences"]
        self.preferences = HistoryPreferences(
            enabled=prefs["enabled"], limits=HistoryLimits(**prefs["limits"]),
            mirror_project_clips=prefs["mirror_project_clips"],
        )
        cached = {e.key: e for e in self.history.entries}
        self.history.entries = [
            cached[key] if text is None else HistoryEntry(text, source, len(text.encode()), _preview(text), key)
            for key, source, text in data["entries"]
        ]
        self.history.set_limits(self.preferences.limits)
        self.projects = {k: SimpleNamespace(title=p[0], ready=p[1]) for k, p in data["projects"].items()}
        for field in ("active_project", "paused", "all_paused", "observing", "lock_known", "locked",
                      "capture_error", "capture_available", "disable_pending", "status"):
            setattr(self, field, data[field])
        self.capture = True if data["capture"] else None
        first = not self.page.pages.get_sensitive()
        self.page.pages.set_sensitive(True)
        self.page.actions.set_sensitive(True)
        self.page.refresh()
        if first:
            self.page.focus_search()

    def _call(self, *args):
        if not self.owner or self.locked:
            return None
        try:
            return json.loads(self.bus.call_sync(*self._request(*args)).unpack()[0])
        except GLib.Error:
            self._offline("Clipboard service disconnected. Reopen the tab to try again.")
            return None

    def create_project(self, title):
        token = self._call("create", title)
        if token:
            self.studio._open_clipboard_project(token, embedded=True)
        return bool(token)

    def project_action(self, token, action, *, timestamp=0):
        self._call("project", token, action, timestamp)

    def send_batch(self, token, text, done):
        def finished(bus, result, _data):
            try:
                ok = json.loads(bus.call_finish(result).unpack()[0])
            except GLib.Error:
                ok = False
            done(ok)
        # The target document may itself be in this main loop.
        self.bus.call(*self._request("batch", token, text), finished, None)

    def capture_current(self):
        if self._call("capture") == "manual":
            self.studio.action_open_clipboard()

    def open_in_studio(self, entry):
        self.studio._open_clipboard_history_entry(entry.text, "HTML → Markdown" in entry.source)

    def restore(self, entry):
        if self._call("restore", entry.key) == "focused":
            copied = clipboard.write_clipboard_text(entry.text)
            self.report("Copied to clipboard." if copied else "Could not copy this clip.")

    def remove(self, entry):
        self._call("remove", entry.key)

    def clear(self):
        self._call("clear")

    def toggle_pause(self):
        self._call("pause")

    def set_all_paused(self, paused):
        self._call("suspend", paused)

    def set_enabled(self, enabled):
        self._call("enable", enabled)

    def retry(self):
        self._call("retry")

    def apply_limits(self, limits):
        return self._call("limits", asdict(limits))

    def set_project_mirroring(self, enabled):
        return self._call("mirror", enabled)

    def report(self, message):
        self._call("report", message)


class ClipboardPage(HistoryContent, Gtk.Box):
    embedded = True

    def __init__(self, studio):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = HistoryClient(studio, self)
        self._fit_source = 0
        self._preview_position_set = False
        self.get_style_context().add_class("clipboard-picker")
        self.get_style_context().add_class("clipboard-workspace")
        self._build_content()
        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=16)
        self.detail.get_style_context().add_class("clipboard-reading")
        self.history_panes.pack2(self.detail, resize=True, shrink=True)
        heading = Gtk.Box(spacing=8)
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label="Clip preview", xalign=0)
        title.get_style_context().add_class("clipboard-pane-title")
        details.add(title)
        self.detail_title = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.detail_title.get_style_context().add_class("clipboard-count")
        details.add(self.detail_title)
        heading.pack_start(details, True, True, 0)
        open_document = icon_button("markveil-folder-symbolic", "Open in Documents")
        open_document.connect("clicked", lambda _: self._open_selected())
        heading.add(open_document)
        copy = Gtk.Button(label="Copy clip", valign=Gtk.Align.CENTER)
        copy.get_style_context().add_class("suggested-action")
        copy.connect("clicked", lambda _: self._restore_selected())
        heading.add(copy)
        self.detail.add(heading)
        self.detail_text = Gtk.TextView(
            editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=18, right_margin=18, top_margin=14, bottom_margin=14,
            pixels_above_lines=2, pixels_below_lines=2,
        )
        self.detail_text.get_accessible().set_name("Selected clip")
        self.detail_text.get_style_context().add_class("clipboard-preview")
        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("clipboard-preview-frame")
        scroll.add(self.detail_text)
        self.detail.pack_start(scroll, True, True, 0)
        self.connect("size-allocate", self._queue_fit)
        self.connect("map", self.app.start)
        self.connect("unmap", self.app.stop)
        self.connect("destroy", self._cancel_fit)
        self.detail.show_all()
        self.detail.set_no_show_all(True)
        self.detail.hide()
        self.show_all()

    def _queue_fit(self, *_):
        # Let GTK finish allocating both panes before changing which ones it lays out.
        if self._fit_source == 0:
            self._fit_source = GLib.idle_add(self._fit)

    def _cancel_fit(self, *_):
        if self._fit_source:
            GLib.source_remove(self._fit_source)
        self._fit_source = None

    def _fit(self):
        self._fit_source = 0
        width = self.get_allocated_width()
        visible = width >= 740 and self._selected() is not None
        self.detail.set_visible(visible)
        if visible and not self._preview_position_set:
            self.history_panes.set_position(max(284, min(420, round(width * 0.39))))
            self._preview_position_set = True
        return GLib.SOURCE_REMOVE

    def _selection_changed(self, selection):
        super()._selection_changed(selection)
        entry = self._selected()
        if entry is not getattr(self, "_shown", None):
            self._shown = entry
            self.detail_title.set_text(_clip_metadata(entry) if entry else "")
            self.detail_text.get_buffer().set_text(entry.text if entry else "")
        self._queue_fit()
