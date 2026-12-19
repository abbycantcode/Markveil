"""Bind one Studio document to the clipboard project's current service owner."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from gi.repository import Gio, GLib

from mdviewer import history
from mdviewer.history_ipc import DOCUMENT_INTERFACE, DOCUMENT_PATH, INTERFACE, object_path

if TYPE_CHECKING:
    from mdviewer.tab import DocumentTab

_DOCUMENT_XML = f"""
<node>
  <interface name="{DOCUMENT_INTERFACE}">
    <method name="Append"><arg name="text" type="s" direction="in"/></method>
    <method name="Present"/>
    <method name="Detach"/>
  </interface>
</node>
"""
_DOCUMENT_NODE = Gio.DBusNodeInfo.new_for_xml(_DOCUMENT_XML)


class ProjectDocument:
    """Receive project actions via D-Bus without sharing Studio's window state."""

    def __init__(
        self,
        connection: Gio.DBusConnection,
        token: str,
        open_document: Callable[[str], DocumentTab],
        present_document: Callable[[DocumentTab], None],
        notify_unavailable: Callable[[], None],
        *, embedded: bool = False, detached=None,
    ) -> None:
        self._connection = connection
        self._token: str | None = token
        self._path = DOCUMENT_PATH + "/p" + token if embedded else DOCUMENT_PATH
        self._detached = detached
        self._open_document = open_document
        self._present_document = present_document
        self._notify_unavailable = notify_unavailable
        self._owner: str | None = None
        self._registration = 0
        self._tab: DocumentTab | None = None
        service = history.picker_id()
        self._service_path = object_path(service)
        self._watch = Gio.bus_watch_name_on_connection(
            connection, service, Gio.BusNameWatcherFlags.NONE,
            self._owner_appeared, self._owner_vanished,
        )

    def is_bound(self, tab: DocumentTab) -> bool:
        return self._tab is tab

    def release(self, tab: DocumentTab | None = None) -> None:
        """Release the route if its document is leaving, or Studio is exiting."""
        if tab is None or self._tab is tab:
            self._detach(notify_service=True)

    def _owner_appeared(
        self, _bus: Gio.DBusConnection, _name: str, owner: str,
    ) -> None:
        if self._token is None:
            return
        self._owner = owner
        try:
            self._registration = self._connection.register_object(
                self._path, _DOCUMENT_NODE.interfaces[0], self._on_method_call,
            )
        except GLib.Error:
            self._detach(notify_service=False)
            self._notify_unavailable()
            return
        self._call("AttachProject", "(s)", self._attached)

    def _owner_vanished(self, _bus: Gio.DBusConnection | None, _name: str) -> None:
        if self._token is None:
            return
        unattached = self._tab is None
        self._detach(notify_service=False)
        if unattached:
            self._notify_unavailable()

    def _call(
        self, method: str, reply_type: str,
        callback: Callable[[Gio.DBusConnection, Gio.AsyncResult, object], None] | None = None,
    ) -> None:
        self._connection.call(
            self._owner, self._service_path, INTERFACE, method,
            GLib.Variant("(s)", (self._token,)), GLib.VariantType.new(reply_type),
            Gio.DBusCallFlags.NO_AUTO_START, 1500, None, callback, None,
        )

    def _attached(self, connection: Gio.DBusConnection, result: Gio.AsyncResult, _data) -> None:
        if self._token is None:
            return
        try:
            (filename,) = connection.call_finish(result).unpack()
        except GLib.Error:
            filename = ""
        if not filename:
            self._detach(notify_service=True)
            self._notify_unavailable()
            return
        self._tab = self._open_document(filename)
        self._call("ReadyProject", "()", self._ready)

    def _ready(self, connection: Gio.DBusConnection, result: Gio.AsyncResult, _data) -> None:
        if self._token is None:
            return
        try:
            connection.call_finish(result)
        except GLib.Error:
            self._detach(notify_service=True)
            self._notify_unavailable()

    def _on_method_call(
        self, _bus, sender, _path, _interface, method, parameters, invocation,
    ) -> None:
        tab = self._tab
        if sender == self._owner and method == "Detach":
            # The picker can cancel a project while Studio is still opening it.
            self._detach(notify_service=False)
        elif sender != self._owner or tab is None:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.AccessDenied",
                "Only the attached clipboard project service can act on this document.",
            )
            return
        elif method == "Append":
            (text,) = parameters.unpack()
            tab.append_project_clip(text)
        elif method == "Present":
            self._present_document(tab)
        invocation.return_value(GLib.Variant("()", ()))

    def _detach(self, *, notify_service: bool) -> None:
        if self._token is None:
            return
        if notify_service and self._owner is not None:
            self._call("ReleaseProject", "()")
        self._token = None
        self._owner = None
        self._tab = None
        Gio.bus_unwatch_name(self._watch)
        if self._registration:
            self._connection.unregister_object(self._registration)
            self._registration = 0
        if self._detached:
            self._detached(self)
