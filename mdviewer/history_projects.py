"""Live document destinations owned by one graphical clipboard session."""

from __future__ import annotations

import secrets
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import Gio, GLib

from mdviewer.history import MAX_PROJECTS
from mdviewer.history_ipc import DOCUMENT_INTERFACE, DOCUMENT_PATH, launch


@dataclass
class Project:
    title: str
    owner: str | None = None
    ready: bool = False
    timeout: int = 0
    watch: int = 0
    path: str = DOCUMENT_PATH


class ProjectSession:
    def __init__(self, connection, changed, report, presented):
        self.connection = connection
        self.changed = changed
        self.report = report
        self.presented = presented
        self.items: dict[str, Project] = {}
        self.active: str | None = None
        self._route_generation = 0
        # Studio processes can finish loading in a different order from launch.
        self._requested: str | None = None

    def create(self, title: str, *, embedded: bool = False) -> bool:
        if len(self.items) >= MAX_PROJECTS:
            self.report("Close a project to start another.")
            return False
        title = title.strip()
        if not title or len(title) > 100 or any(
            c in "/\\" or unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp"} for c in title
        ) or title in {".", ".."}:
            self.report("Enter a project name of 1–100 characters without slashes or control characters.")
            return False
        token = secrets.token_hex(16)
        project = Project(title)
        self.items[token] = project
        try:
            if embedded:
                project.path = DOCUMENT_PATH + "/p" + token
            else:
                launch(["--clipboard-project", token])
        except OSError:
            del self.items[token]
            self.report("Could not open the project document.")
            return False
        self._requested = token
        project.timeout = GLib.timeout_add_seconds(30, self._timed_out, token)
        self.changed(False)
        return True

    def _timed_out(self, token):
        self.items[token].timeout = 0
        self.close(token)
        self.report("The project document did not finish opening.")
        return GLib.SOURCE_REMOVE

    def attach(self, token: str, owner: str) -> str:
        project = self.items.get(token)
        if project is None or project.owner is not None:
            return ""
        project.owner = owner
        project.watch = Gio.bus_watch_name_on_connection(
            self.connection(), owner, Gio.BusNameWatcherFlags.NONE, None,
            lambda *_args: self.release(token, owner),
        )
        return project.title if project.title.lower().endswith(".md") else project.title + ".md"

    def ready(self, token: str, owner: str, *, locked: bool = False) -> None:
        project = self.items.get(token)
        if not project or project.owner != owner or project.ready:
            return
        project.ready = True
        GLib.source_remove(project.timeout)
        project.timeout = 0
        if self._requested == token and not locked:
            self._select(token)
        else:
            self.changed(False)

    def _select(self, token: str | None) -> None:
        self._requested = None
        self.active = token
        self._route_generation += 1
        self.changed(True)

    def action(self, token: str, action: str, *, timestamp: int = 0) -> None:
        project = self.items.get(token)
        if project is None:
            return
        if action == "close":
            self.close(token)
        elif project.ready and action == "toggle":
            self._select(None if self.active == token else token)
        elif project.ready and action == "open":
            self._send(token, "Present", timestamp=timestamp)

    def release(self, token: str, owner: str) -> None:
        project = self.items.get(token)
        if project and project.owner == owner:
            self.close(token, detach=False)

    def close(self, token: str, *, detach: bool = True) -> None:
        project = self.items[token]
        if detach and project.owner:
            self._send(token, "Detach")
        if project.watch:
            Gio.bus_unwatch_name(project.watch)
        if project.timeout:
            GLib.source_remove(project.timeout)
        del self.items[token]
        if self._requested == token:
            self._requested = None
        route_changed = self.active == token
        if route_changed:
            self.active = None
        self.changed(route_changed)

    def append(self, text: str) -> None:
        if self.active:
            self._send(self.active, "Append", text)

    def send_batch(self, token: str, text: str, done: Callable[[bool], None]) -> None:
        """Deliver one undoable insert, independent of the current recording route."""
        project = self.items.get(token)
        if not project or not project.ready or not project.owner:
            done(False)
            return
        self._send(token, "Append", text, done=done)

    def _send(
        self, token: str, method: str, text: str | None = None, *, timestamp: int = 0,
        done: Callable[[bool], None] | None = None,
    ) -> None:
        project = self.items[token]
        route_generation = self._route_generation
        # D-Bus delivers messages on this connection in order. Capture the
        # destination now so a delayed reply can never redirect a clip.
        def finished(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error:
                if done is not None:
                    done(False)
                    return
                if token not in self.items:
                    return
                if method == "Append":
                    if self.active == token and self._route_generation == route_generation:
                        self._select(None)
                    self.report(f"Could not append a clip to {project.title}.")
                elif method == "Present":
                    self.report(f"Could not open {project.title}.")
            else:
                if done is not None:
                    done(True)
                if method == "Present" and self.items.get(token) is project and project.owner:
                    self.presented(project.owner, timestamp)

        self.connection().call(
            project.owner, project.path, DOCUMENT_INTERFACE,
            method, GLib.Variant("(s)", (text,)) if text is not None else None,
            GLib.VariantType.new("()"), Gio.DBusCallFlags.NO_AUTO_START, -1, None, finished,
        )

    def shutdown(self) -> None:
        for project in self.items.values():
            if project.timeout:
                GLib.source_remove(project.timeout)
            if project.watch:
                Gio.bus_unwatch_name(project.watch)
        self.items.clear()
        self.active = self._requested = None
