"""GTK-only per-session clipboard history process."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import replace

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from mdviewer.history import (  # noqa: E402
    MAX_ITEM_BYTES, History, HistoryEntry, HistoryLimits, load_preferences,
    picker_id, save_preferences, set_autostart,
)
from mdviewer.history_gnome import BRIDGE_UNAVAILABLE, GnomeCapture  # noqa: E402
from mdviewer.history_ipc import (  # noqa: E402
    IMPORT_BYTES, INTERFACE, IPC_XML, launch, object_path, send_entry,
)
from mdviewer.history_picker import Picker  # noqa: E402
from mdviewer.history_projects import ProjectSession  # noqa: E402
from mdviewer.history_shortcut import is_gnome  # noqa: E402
from mdviewer.history_studio import StudioSessions  # noqa: E402
from mdviewer.history_x11 import X11Capture  # noqa: E402

_RESTORE_TARGETS = ("UTF8_STRING", "text/plain;charset=utf-8", "text/plain")


def native_x11() -> bool:
    display = Gdk.Display.get_default()
    return (
        display is not None and display.__gtype__.name == "GdkX11Display"
        and os.environ.get("XDG_SESSION_TYPE") == "x11"
        and not os.environ.get("WAYLAND_DISPLAY")
    )


def gnome_wayland() -> bool:
    display = Gdk.Display.get_default()
    return (
        display is not None and display.__gtype__.name == "GdkWaylandDisplay"
        and os.environ.get("XDG_SESSION_TYPE") == "wayland" and is_gnome()
    )


def _shell_owner(bus) -> str | None:
    try:
        return bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "GetNameOwner", GLib.Variant("(s)", ("org.gnome.Shell",)),
            GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START, 500, None,
        ).unpack()[0]
    except GLib.Error:
        return None


class HistoryApplication(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id=picker_id(), flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.preferences = load_preferences()
        self.history = History(self.preferences.limits)
        self.current: HistoryEntry | None = None
        self.picker: Picker | None = None
        self.capture: X11Capture | GnomeCapture | None = None
        self.capture_error = ""
        self.status = ""
        self.paused = False
        self.all_paused = False
        self.locked = False
        self.lock_known = False
        self._logind_locked = None
        self.disable_pending = False
        self._held = False
        self._owner: Gtk.Invisible | None = None
        self._owned_text = ""
        self._login_session: Gio.DBusProxy | None = None
        self._ipc_registration = 0
        self.project_session = ProjectSession(
            self.get_dbus_connection, self._project_changed, self.report, self._project_presented,
        )
        self._mirroring_project = False
        self._published_projects = ()
        self.studios = StudioSessions(self)

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        # GNOME matches the window to a single launcher across display-specific D-Bus IDs.
        desktop_id = "dev.abby.markveil.history"
        GLib.set_prgname(desktop_id)
        Gdk.set_program_class(desktop_id)
        bus = self.get_dbus_connection()
        if bus is not None:
            interface = Gio.DBusNodeInfo.new_for_xml(IPC_XML).lookup_interface(INTERFACE)
            self._ipc_registration = bus.register_object(
                object_path(self.get_application_id()), interface, self._ipc_call, None, None,
            )
            if gnome_wayland():
                self.capture = GnomeCapture(
                    bus, self.get_application_id(), self._captured, self._backend_status,
                    lambda: self.history.limits.item_bytes, self._forget_current, self._capture_state,
                )
        self._watch_session_lock()
        self._refresh_capture()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        if "--service" not in command_line.get_arguments():
            self.activate()
        return 0

    def do_activate(self) -> None:
        if self.locked:
            return
        if self.picker is None:
            self.picker = Picker(self)
            self.picker.connect("destroy", self._picker_destroyed)
            self.picker.show_all()
        event = Gtk.get_current_event_time()
        if event:
            self.picker.present_with_time(event)
        else:
            self.picker.present()
        self.picker.refresh()
        self.picker.focus_search()

    def _picker_destroyed(self, _window) -> None:
        self.picker = None
        self._update_hold()

    def do_shutdown(self) -> None:
        for viewer in tuple(self.studios.viewers):
            self.studios.disconnect(viewer)
        self.project_session.shutdown()
        if self._ipc_registration:
            self.get_dbus_connection().unregister_object(self._ipc_registration)
            self._ipc_registration = 0
        if self.capture is not None:
            self.capture.close()
            self.capture = None
        if self._owner is not None:
            self._owner.destroy()
        Gtk.Application.do_shutdown(self)

    def _watch_session_lock(self) -> None:
        session_id = os.environ.get("XDG_SESSION_ID")
        if not session_id:
            return
        name, iface = "org.freedesktop.login1", "org.freedesktop.login1.Session"
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            reply = bus.call_sync(
                name, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                "GetSession", GLib.Variant("(s)", (session_id,)), GLib.VariantType.new("(o)"),
                Gio.DBusCallFlags.NO_AUTO_START, 500, None,
            )
            proxy = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, name, reply.unpack()[0], iface,
                None,
            )
        except GLib.Error:
            return
        self._login_session = proxy
        proxy.connect("g-properties-changed", self._session_changed)
        proxy.connect("notify::g-name-owner", self._session_changed)
        self._session_changed(proxy)

    def _session_changed(self, proxy: Gio.DBusProxy, *_args) -> None:
        session_state = proxy.get_cached_property("State")
        if session_state is not None and session_state.get_string() == "closing":
            self.quit()
            return
        hint = proxy.get_cached_property("LockedHint")
        self._logind_locked = hint.get_boolean() if hint is not None and proxy.get_name_owner() else None
        self._capture_state()

    def _capture_state(self) -> None:
        shell_locked = self.capture.locked if isinstance(self.capture, GnomeCapture) else None
        self.lock_known = shell_locked is not None or self._logind_locked is not None
        self.locked = bool(shell_locked or self._logind_locked)
        if self.locked:
            self._forget_current()
            if self.picker is not None:
                self.picker.destroy()
        self._refresh_capture()

    @property
    def observing(self) -> bool:
        return self.capture is not None and self.capture.observing

    @property
    def capture_available(self) -> bool:
        if isinstance(self.capture, GnomeCapture):
            return self.capture.available
        return self.capture is not None

    @property
    def capture_platform(self) -> str:
        return "GNOME Wayland" if isinstance(self.capture, GnomeCapture) else "X11"

    def _refresh_capture(self) -> None:
        recording_project = self.active_project is not None and not self.all_paused
        recording_history = self.preferences.enabled and not self.paused and not self.all_paused
        wanted = recording_project or recording_history
        mirror = recording_project and recording_history and self.preferences.mirror_project_clips
        started_mirroring = mirror and not self._mirroring_project
        self._mirroring_project = mirror
        if started_mirroring and self.capture is not None:
            # An offer queued under project-only capture must stay out of history.
            self.capture.discard_pending()
        if isinstance(self.capture, GnomeCapture):
            self.capture_error = (
                BRIDGE_UNAVAILABLE if wanted and not self.capture.available else ""
            )
        if wanted and self.capture is None and not self.capture_error:
            if not native_x11():
                self.capture_error = "Background observation is unavailable in this session."
            else:
                try:
                    self.capture = X11Capture(
                        self._captured, self._backend_status, lambda: self.history.limits.item_bytes,
                        self._forget_current,
                    )
                except OSError as error:
                    self.capture_error = str(error)
        if isinstance(self.capture, GnomeCapture):
            self.capture.observe(
                wanted and not self.locked,
                project=self.active_project is not None and not self.preferences.enabled,
            )
        elif self.capture is not None:
            self.capture.observe(wanted and not self.locked)
        self._update_hold()
        self._notify()
        self._notify_projects()

    def _update_hold(self) -> None:
        hold = bool(
            (self.preferences.enabled and self.capture is not None)
            or self.history.entries or self.projects or self.studios.viewers or self._owned_text or self.disable_pending
        )
        if hold != self._held:
            self._held = hold
            if hold:
                self.hold()
            else:
                self.release()

    def _notify(self) -> None:
        self.studios.changed()
        if self.picker:
            self.picker.schedule_refresh()

    def report(self, message: str) -> None:
        self.status = message
        self._notify()

    def _backend_status(self, message: str) -> None:
        if message == "The X11 clipboard connection closed.":
            # The display connection is tied to this session. Do not reuse it.
            self.quit()
        else:
            self.report(message)

    def _forget_current(self) -> None:
        self.current = None
        self._notify()

    def _captured(self, text: str, explicit: bool) -> None:
        if self.locked or self.all_paused or not (explicit or self.observing):
            return
        if self.active_project:
            self.project_session.append(text)
            if not self._mirroring_project:
                self.current = None
                self.report("")
                return
        entry = self.history.add(text, "Manual · Text" if not self.observing else "Text")
        self.current = entry if self.observing else None
        self.report("Captured manually." if not self.observing else "")
        self._update_hold()

    def _ipc_call(self, _bus, sender, _path, _interface, method, value, invocation) -> None:
        if method == "Studio":
            self.studios.handle(_bus, sender, value, invocation)
            return
        if method == "BridgeOffer":
            if (isinstance(self.capture, GnomeCapture) and not self.locked and not self.all_paused
                    and (self.active_project or self.preferences.enabled)):
                self.capture.receive(sender, value)
            invocation.return_value(None)
            return
        if method == "AttachProject":
            name = self.project_session.attach(value.unpack()[0], sender) if not self.locked else ""
            invocation.return_value(GLib.Variant("(s)", (name,)))
            return
        if method == "ReadyProject":
            self.project_session.ready(value.unpack()[0], sender, locked=self.locked or self.all_paused)
            invocation.return_value(None)
            return
        if method == "ReleaseProject":
            self.project_session.release(value.unpack()[0], sender)
            invocation.return_value(None)
            return
        if method in ("GetProjects", "GetProjectState", "ProjectAction", "OpenProject"):
            # The picker acts in-process. Only the user's Shell controls the dock.
            if sender != _shell_owner(_bus):
                invocation.return_dbus_error(INTERFACE + ".Denied", "Only the desktop shell can control the dock.")
            elif method == "GetProjects":
                invocation.return_value(GLib.Variant("(a(ssb))", (self._dock_projects(),)))
            elif method == "GetProjectState":
                invocation.return_value(GLib.Variant("(a(ssb)b)", (self._dock_projects(), self.all_paused)))
            else:
                if method == "OpenProject":
                    token, timestamp = value.unpack()
                    self.project_action(token, "open", timestamp=timestamp)
                else:
                    self.project_action(*value.unpack())
                invocation.return_value(None)
            return
        accepted = value.get_size() <= MAX_ITEM_BYTES + 16 and self.admit(*value.unpack())
        invocation.return_value(GLib.Variant("(b)", (accepted,)))

    def admit(self, text: str, was_html: bool, explicit: bool) -> bool:
        if self.locked or self.all_paused or (not explicit and (self.paused or self.observing or self.active_project)):
            return False
        if was_html:
            source = "HTML → Markdown" if self.observing else "Manual · HTML → Markdown"
        else:
            source = "Text" if self.observing else "Manual · Text"
        if self.history.add(text, source) is not None:
            self.report("")
            self._update_hold()
            return True
        if explicit:
            self.report("No plain text was kept. The item may exceed the current size limit.")
        return False

    def set_enabled(self, enabled: bool) -> None:
        if enabled and self.all_paused:
            return
        if enabled:
            try:
                set_autostart(True)
            except OSError:
                self.report("Could not save the capture preference.")
                return
        self.preferences = replace(self.preferences, enabled=enabled)
        self.status = ""
        self.paused = False
        self.disable_pending = False
        if not enabled:
            if self.capture is not None:
                self.capture.observe(False)
                self.capture.discard_pending()
                if not isinstance(self.capture, GnomeCapture) and not self.active_project:
                    self.capture.close()
                    self.capture = None
            self.history.clear()
            self._forget_current()
            try:
                set_autostart(False)
            except OSError:
                self.disable_pending = True
                self.status = "Capture stopped for this session. Could not disable capture for future logins."
        self.capture_error = ""
        self._refresh_capture()

    def retry(self) -> None:
        if self.disable_pending:
            self.set_enabled(False)
            return
        self.capture_error = ""
        self.status = ""
        if isinstance(self.capture, GnomeCapture):
            self.capture.retry()
        self._refresh_capture()

    def toggle_pause(self) -> None:
        if self.capture is not None and self.preferences.enabled and not self.all_paused:
            self.paused = not self.paused
            self._forget_current()
            self.status = ""
            self._refresh_capture()

    def set_all_paused(self, paused: bool) -> None:
        """Suspend capture without changing either destination's own recording state."""
        if self.locked or paused == self.all_paused:
            return
        self.all_paused = paused
        self.current = None
        self.status = ""
        if self.capture is not None:
            self.capture.discard_pending()
        self._refresh_capture()

    @property
    def projects(self):
        return self.project_session.items

    @property
    def active_project(self):
        return self.project_session.active

    def create_project(self, title: str, *, embedded: bool = False) -> bool:
        if self.locked or self.all_paused:
            return False
        if not self.capture_available and not native_x11():
            self.report(BRIDGE_UNAVAILABLE if gnome_wayland() else "Background capture is unavailable on this desktop.")
            return False
        self.status = ""
        return self.project_session.create(title, embedded=embedded)

    def project_action(self, token: str, action: str, *, timestamp: int = 0) -> None:
        if self.locked or token not in self.projects:
            return
        if action in ("pause-all", "resume-all"):
            self.set_all_paused(action == "pause-all")
            return
        if action == "toggle" and self.all_paused:
            return
        self.status = ""
        self.project_session.action(token, action, timestamp=timestamp)

    def _project_presented(self, studio_owner: str, timestamp: int) -> None:
        if self.locked or not self._ipc_registration:
            return
        bus = self.get_dbus_connection()
        shell = _shell_owner(bus)
        if shell:
            # On Wayland the window's process may lack the input serial required to focus it.
            bus.emit_signal(
                shell, object_path(self.get_application_id()), INTERFACE, "ProjectPresented",
                GLib.Variant("(su)", (studio_owner, timestamp)),
            )

    def _project_changed(self, route_changed: bool) -> None:
        if route_changed:
            self.current = None
            if self.capture:
                self.capture.discard_pending()
        self._refresh_capture()

    def _dock_projects(self):
        if self.locked:
            return ()
        return tuple(
            (token, project.title, token == self.active_project and self.observing)
            for token, project in self.projects.items() if project.ready
        )

    def _notify_projects(self) -> None:
        rows = (self._dock_projects(), self.all_paused)
        if rows != self._published_projects and self._ipc_registration:
            self._published_projects = rows
            self.get_dbus_connection().emit_signal(
                None, object_path(self.get_application_id()), INTERFACE, "ProjectsChanged", None,
            )

    def set_project_mirroring(self, enabled: bool) -> bool:
        preferences = replace(self.preferences, mirror_project_clips=enabled)
        try:
            save_preferences(preferences)
        except OSError:
            self.report("Could not save the project history preference.")
            return False
        self.preferences = preferences
        self._refresh_capture()
        return True

    def clear(self) -> None:
        if self.capture is not None and (not self.active_project or self._mirroring_project):
            self.capture.discard_pending()
        self.history.clear()
        self._forget_current()
        self._update_hold()
        self.report("History cleared.")

    def remove(self, entry: HistoryEntry) -> None:
        current = self.history.find(entry.text)
        if current is None:
            self.report("This entry is no longer in history.")
            return
        self.history.remove(current)
        if self.current is not None and self.current.text == entry.text:
            self._forget_current()
        self._update_hold()
        self.report("Entry removed.")

    def apply_limits(self, limits: HistoryLimits) -> bool:
        preferences = replace(self.preferences, limits=limits)
        try:
            save_preferences(preferences)
        except OSError:
            return False
        self.preferences = preferences
        self.history.set_limits(limits)
        if self.capture is not None:
            self.capture.discard_pending()
            self._forget_current()
        if self.current is not None and self.history.find(self.current.text) is None:
            self._forget_current()
        self._update_hold()
        self.report("Limits updated.")
        return True

    def capture_current(self) -> None:
        if self.locked or self.all_paused:
            return
        if self.capture_available and (self.preferences.enabled or self.active_project):
            self._forget_current()
            self.capture.capture_current()
            return
        try:
            launch(["--clipboard"])
        except OSError:
            self.report("Could not open Clipboard Studio.")

    def open_in_studio(self, entry: HistoryEntry) -> None:
        if self.locked:
            return
        entry = self.history.find(entry.text)
        if entry is None:
            self.report("This entry is no longer in history.")
            return
        args = ["--clipboard-history-draft"]
        if "HTML → Markdown" in entry.source:
            args.append("--clipboard-history-converted")
        try:
            launch(args, entry.text.encode("utf-8"))
        except OSError:
            self.report("Could not open Clipboard Studio.")
            return
        if self.picker is not None:
            self.picker.destroy()

    def restore(self, entry: HistoryEntry, *, studio: bool = False) -> str | None:
        if self.locked or (not studio and self.picker is None):
            return
        entry = self.history.find(entry.text)
        if entry is None:
            self.report("This entry is no longer in history.")
            return
        if (self.preferences.enabled or self.active_project) and isinstance(self.capture, GnomeCapture) and self.capture.available:
            if self.capture.restore(entry.text):
                self._complete_restore(entry, studio=studio)
            else:
                self.report("GNOME Shell could not restore this clipboard entry.")
            return
        display = Gdk.Display.get_default() if studio else self.picker.get_display()
        if studio and display.__gtype__.name != "GdkX11Display":
            # On Wayland only the focused Studio can own a manual clipboard write.
            return "focused"
        if display.__gtype__.name != "GdkX11Display" and not self.picker.is_active():
            self.report("The picker must have focus to copy on this desktop.")
            return
        if self._owner is None:
            self._owner = Gtk.Invisible.new_for_screen(display.get_default_screen())
            self._owner.realize()
            self._set_restore_targets(_RESTORE_TARGETS)
            self._owner.connect("selection-get", self._selection_get)
            self._owner.connect("selection-clear-event", self._selection_clear)
        if not Gtk.selection_owner_set_for_display(
            display, self._owner, Gdk.SELECTION_CLIPBOARD, Gtk.get_current_event_time(),
        ):
            self.report("The system clipboard refused the write. Try again.")
            return
        self._owned_text = entry.text
        if isinstance(self.capture, X11Capture):
            self.capture.own_window = self._owner.get_window().get_xid()
        if display.__gtype__.name == "GdkX11Display":
            targets = _RESTORE_TARGETS
            if all(ord(char) <= 255 for char in entry.text):
                targets = (*targets, "STRING")
            self._set_restore_targets(targets)
        self._complete_restore(entry, studio=studio)

    def _complete_restore(self, entry: HistoryEntry, *, studio: bool = False) -> None:
        self.current = self.history.add(entry.text, entry.source)
        self._update_hold()
        self.status = "Copied to clipboard." if studio else ""
        if not studio:
            self.picker.destroy()
        self._notify()

    def _set_restore_targets(self, names: tuple[str, ...]) -> None:
        Gtk.selection_clear_targets(self._owner, Gdk.SELECTION_CLIPBOARD)
        targets = [Gtk.TargetEntry.new(name, 0, 0) for name in names]
        Gtk.selection_add_targets(self._owner, Gdk.SELECTION_CLIPBOARD, targets)

    def _selection_get(self, _widget, data: Gtk.SelectionData, _info, _time) -> None:
        target = data.get_target()
        encoding = "latin-1" if target.name() == "STRING" else "utf-8"
        try:
            encoded = self._owned_text.encode(encoding)
        except UnicodeEncodeError:
            return
        data.set(target, 8, encoded)

    def _selection_clear(self, _widget, _event) -> bool:
        self._owned_text = ""
        self._forget_current()
        self._update_hold()
        return False


def _admit_pipe(app: HistoryApplication) -> None:
    data = sys.stdin.buffer.read(IMPORT_BYTES + 1)
    if len(data) > IMPORT_BYTES:
        return
    try:
        text, was_html, explicit = json.loads(data)
    except (ValueError, TypeError):
        return
    if not (isinstance(text, str) and isinstance(was_html, bool) and isinstance(explicit, bool)):
        return
    if app.get_is_remote():
        send_entry(text, was_html, explicit=explicit)
    else:
        app.admit(text, was_html, explicit)


def run_picker(*, service: bool = False, record: bool = False, attach: bool = False) -> int:
    if service and not load_preferences().enabled:
        return 0
    ok, _ = Gtk.init_check([])
    if not ok:
        if not service:
            print("Markveil History needs access to a graphical clipboard.", file=sys.stderr)
        return int(not service)
    if service and not (native_x11() or gnome_wayland()):
        return 0
    app = HistoryApplication()
    try:
        app.register(None)
    except GLib.Error:
        if not service:
            print("Markveil History needs the graphical session bus.", file=sys.stderr)
        return int(not service)
    if app.get_dbus_connection() is None:
        if not service:
            print("Markveil History needs the graphical session bus.", file=sys.stderr)
        return int(not service)
    if attach and not app.get_is_remote():
        # Leave time for the viewer to subscribe even with capture disabled.
        app.hold()
        GLib.timeout_add_seconds(5, app.release)
    if record:
        _admit_pipe(app)
    arguments = [sys.argv[0], "--service"] if service or record or attach else [sys.argv[0]]
    return int(app.run(arguments))
