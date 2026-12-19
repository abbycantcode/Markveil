"""Session-local access for the visible Live Clipboard tab."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from gi.repository import Gio, GLib

from mdviewer.history import HistoryLimits, launch_command
from mdviewer.history_ipc import INTERFACE, object_path


def markveil_peer(bus, sender: str) -> bool:
    """Limit the tab protocol to this installation on the user's Linux session bus."""
    try:
        pid, = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
            GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NO_AUTO_START, 500, None,
        ).unpack()
        proc = Path("/proc") / str(pid)
        args = (proc / "cmdline").read_bytes().split(b"\0")
        python, script = launch_command()
        return (len(args) >= 2 and (proc / "exe").samefile(python)
                and (proc / "cwd" / args[1].decode()).samefile(script))
    except (GLib.Error, OSError, UnicodeError, ValueError):
        return False


def _reply(invocation, result):
    invocation.return_value(GLib.Variant("(s)", (json.dumps(result, ensure_ascii=False),)))


class StudioSessions:
    """Only notify attached viewers. Clip data travels in direct method replies."""

    def __init__(self, app):
        self.app = app
        self.viewers = {}

    def disconnect(self, sender):
        if sender in self.viewers:
            Gio.bus_unwatch_name(self.viewers.pop(sender))
            self.app._update_hold()

    def changed(self):
        for sender in self.viewers:
            self.app.get_dbus_connection().emit_signal(
                sender, object_path(self.app.get_application_id()), INTERFACE, "HistoryChanged", None,
            )

    def handle(self, bus, sender, value, invocation):
        if sender not in self.viewers and not markveil_peer(bus, sender):
            invocation.return_dbus_error(INTERFACE + ".Denied", "Only Markveil can access clipboard history.")
            return
        try:
            command, *args = json.loads(value.unpack()[0])
            if command == "detach":
                self.disconnect(sender)
                _reply(invocation, None)
                return
            if sender not in self.viewers:
                if command != "snapshot":
                    raise ValueError
                self.viewers[sender] = Gio.bus_watch_name_on_connection(
                    bus, sender, Gio.BusNameWatcherFlags.NONE, None, lambda *_: self.disconnect(sender),
                )
                self.app._update_hold()
            if self.app.locked:
                _reply(invocation, {"locked": True} if command == "snapshot" else False)
            elif command == "batch":
                token, text = args
                self.app.project_session.send_batch(token, text, lambda ok: _reply(invocation, ok))
            else:
                _reply(invocation, self._execute(command, args))
        except (TypeError, ValueError, KeyError, IndexError):
            invocation.return_dbus_error(INTERFACE + ".Invalid", "Invalid clipboard request.")

    def _execute(self, command, args):
        app = self.app
        if command == "snapshot":
            known = set(args[0])
            return {
                "preferences": asdict(app.preferences),
                "entries": [(e.key, e.source, None if e.key in known else e.text) for e in app.history.entries],
                "projects": {token: (p.title, p.ready) for token, p in app.projects.items()},
                "active_project": app.active_project, "paused": app.paused, "all_paused": app.all_paused,
                "observing": app.observing, "lock_known": app.lock_known, "locked": False,
                "capture_available": app.capture_available, "capture": app.capture is not None,
                "capture_error": app.capture_error, "disable_pending": app.disable_pending, "status": app.status,
            }
        if command == "create":
            if app.create_project(args[0], embedded=True):
                return next(reversed(app.projects))
            return None
        if command == "project":
            app.project_action(args[0], args[1], timestamp=args[2])
        elif command == "limits":
            return app.apply_limits(HistoryLimits(**args[0]))
        elif command == "mirror":
            return app.set_project_mirroring(args[0])
        elif command in ("remove", "restore"):
            entry = next((e for e in app.history.entries if e.key == args[0]), None)
            if not entry:
                app.report("This entry is no longer in history.")
                return False
            if command == "remove":
                app.remove(entry)
            else:
                return app.restore(entry, studio=True)
        elif command == "capture":
            if app.all_paused:
                return False
            if not (app.capture_available and (app.preferences.enabled or app.active_project)):
                return "manual"
            app.capture_current()
        else:
            actions = {
                "pause": app.toggle_pause, "suspend": app.set_all_paused, "enable": app.set_enabled,
                "clear": app.clear, "retry": app.retry, "report": app.report,
            }
            actions[command](*args)
        return True
