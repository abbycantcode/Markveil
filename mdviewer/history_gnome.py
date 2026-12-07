"""Session-local client for the optional GNOME Wayland clipboard extension."""

from __future__ import annotations

from gi.repository import Gio, GLib

from mdviewer.history import payload_size

BRIDGE = "dev.abby.markveil.GnomeClipboard"
BRIDGE_UNAVAILABLE = "Install or update the Markveil GNOME extension for background capture, then sign out and back in."
_TRANSFER_STATUS = {
    "oversize": "The last clipboard item exceeded the size limit.",
    "timeout": "The last clipboard offer timed out.",
    "unavailable": "The last clipboard offer was excluded or had no plain text.",
}


class GnomeCapture:
    def __init__(self, bus, app_id, on_text, on_status, item_limit, on_change, on_state):
        self.bus = bus
        self.name = f"{BRIDGE}.{app_id.rsplit('.', 1)[-1]}"
        self.path = "/" + self.name.replace(".", "/")
        self.on_text = on_text
        self.on_status = on_status
        self.item_limit = item_limit
        self.on_change = on_change
        self.on_state = on_state
        self.owner = None
        self.available = False
        self.locked = None
        self._wanted = False
        self._project_consent = False
        self._generation = 0
        self._configured = None
        self._lock_subscription = bus.signal_subscribe(
            self.name, BRIDGE, "LockChanged", self.path, None,
            Gio.DBusSignalFlags.NONE, self._lock_changed, None,
        )
        self._watch = Gio.bus_watch_name_on_connection(
            bus, self.name, Gio.BusNameWatcherFlags.NONE, self._appeared, self._vanished,
        )

    @property
    def observing(self) -> bool:
        return self.available and self._wanted and not self.locked

    def _appeared(self, _bus, _name, owner):
        try:
            shell = self.bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "GetNameOwner", GLib.Variant("(s)", ("org.gnome.Shell",)),
                GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START, 500, None,
            )
        except GLib.Error:
            return
        if shell.get_child_value(0).get_string() != owner:
            return
        self.owner = owner
        self._configured = None
        self._configure()

    def _vanished(self, *_args):
        self.owner = None
        self.available = False
        self.locked = None
        self._configured = None
        self._generation += 1
        self.on_change()
        self.on_state()

    def _call(self, method, signature, values, reply):
        if not self.owner:
            return None
        try:
            return self.bus.call_sync(
                self.owner, self.path, BRIDGE, method, GLib.Variant(signature, values),
                GLib.VariantType.new(reply), Gio.DBusCallFlags.NO_AUTO_START, 750, None,
            )
        except GLib.Error:
            return None

    def _configure(self):
        if not self.owner:
            return
        values = (self._wanted, self.item_limit(), self._generation)
        method = "ConfigureProject" if self._project_consent else "Configure"
        if self._configured == (method, values):
            return
        self._configured = (method, values)
        previous = (self.available, self.locked)
        reply = self._call(method, "(buu)", values, "(b)")
        self.available = reply is not None
        self.locked = reply.get_child_value(0).get_boolean() if self.available else None
        if (self.available, self.locked) != previous:
            self.on_state()

    def _lock_changed(self, _bus, sender, _path, _interface, _signal, parameters, _data):
        if sender == self.owner and self.available:
            self.locked = parameters.get_child_value(0).get_boolean()
            if self.locked:
                self.on_change()
            self.on_state()

    def observe(self, enabled: bool, *, project: bool = False):
        if (enabled, project) != (self._wanted, self._project_consent):
            self._wanted, self._project_consent = enabled, project
            self.discard_pending()

    def discard_pending(self):
        self._generation = (self._generation + 1) & 0xffffffff
        self._configure()

    def retry(self):
        self.discard_pending()

    def capture_current(self):
        self.discard_pending()
        if self._call("CaptureCurrent", "(u)", (self._generation,), "()") is None:
            self.on_status("Could not read the clipboard through GNOME Shell.")

    def restore(self, text: str) -> bool:
        # Invalidate an already queued observation before the explicit write.
        self.discard_pending()
        reply = self._call("Restore", "(ay)", (text.encode("utf-8"),), "(b)")
        return reply is not None and reply.get_child_value(0).get_boolean()

    def receive(self, sender, value):
        if sender != self.owner or not self.available or self.locked:
            return
        if value.get_child_value(0).get_uint32() != self._generation:
            return
        explicit = value.get_child_value(1).get_boolean()
        if not explicit and not self.observing:
            return
        self.on_change()
        encoding = value.get_child_value(2).get_string()
        if encoding in _TRANSFER_STATUS:
            self.on_status(_TRANSFER_STATUS[encoding])
            return
        raw = value.get_child_value(3)
        limit = self.item_limit()
        if encoding not in ("utf-8", "latin-1") or raw.get_size() > limit:
            return
        try:
            text = raw.get_data_as_bytes().get_data().decode(encoding)
        except UnicodeError:
            self.on_status("The last clipboard item contained invalid text.")
            return
        if payload_size(text, limit) is not None:
            self.on_text(text, explicit)
        elif text:
            self.on_status("The last clipboard item was empty, invalid, or too large.")

    def close(self):
        self.observe(False)
        self.discard_pending()
        self.bus.signal_unsubscribe(self._lock_subscription)
        Gio.bus_unwatch_name(self._watch)
