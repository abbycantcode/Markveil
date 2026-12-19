"""Session-local communication between Studio and the lightweight History picker."""

from __future__ import annotations

import json
import subprocess
import threading

from gi.repository import Gio, GLib

from mdviewer.history import launch_command, load_preferences, payload_size, picker_id

# JSON control-character escapes can expand a single allowed item to 6 MiB.
# The receiving process applies its own current byte limit again.
IMPORT_BYTES = 7 * 1024 * 1024
INTERFACE = "dev.abby.markveil.ClipboardHistory"
DOCUMENT_PATH = "/dev/abby/markveil/ProjectDocument"
DOCUMENT_INTERFACE = "dev.abby.markveil.ProjectDocument"
IPC_XML = """
<node>
  <interface name="dev.abby.markveil.ClipboardHistory">
    <method name="Studio">
      <arg type="s" direction="in"/>
      <arg type="s" direction="out"/>
    </method>
    <signal name="HistoryChanged"/>
    <method name="AttachProject">
      <arg name="token" type="s" direction="in"/>
      <arg name="filename" type="s" direction="out"/>
    </method>
    <method name="ReadyProject"><arg name="token" type="s" direction="in"/></method>
    <method name="ReleaseProject"><arg name="token" type="s" direction="in"/></method>
    <method name="GetProjects"><arg type="a(ssb)" direction="out"/></method>
    <method name="GetProjectState">
      <arg type="a(ssb)" direction="out"/>
      <arg name="all_paused" type="b" direction="out"/>
    </method>
    <method name="ProjectAction">
      <arg name="project" type="s" direction="in"/>
      <arg name="action" type="s" direction="in"/>
    </method>
    <method name="OpenProject">
      <arg name="project" type="s" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <signal name="ProjectsChanged"/>
    <signal name="ProjectPresented">
      <arg name="studio_owner" type="s"/>
      <arg name="timestamp" type="u"/>
    </signal>
    <method name="Admit">
      <arg type="s" direction="in"/>
      <arg type="b" direction="in"/>
      <arg type="b" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <method name="BridgeOffer">
      <arg type="u" direction="in"/>
      <arg type="b" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="ay" direction="in"/>
    </method>
  </interface>
</node>
"""


def object_path(app_id: str) -> str:
    return "/" + app_id.replace(".", "/") + "/Clipboard"


def send_entry(text: str, was_html: bool, *, explicit: bool = False) -> bool | None:
    if payload_size(text) is None:
        return False
    app_id = picker_id()
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        reply = bus.call_sync(
            app_id, object_path(app_id), INTERFACE, "Admit",
            GLib.Variant("(sbb)", (text, was_html, explicit)), GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NO_AUTO_START, 500, None,
        )
    except GLib.Error:
        return None
    return reply.unpack()[0]


def share_entry(text: str, was_html: bool, *, explicit: bool = False) -> bool | None:
    result = send_entry(text, was_html, explicit=explicit)
    if result is not None:
        return result
    if payload_size(text, load_preferences().limits.item_bytes) is None:
        return False
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION)
        launch(
            ["--clipboard-history-record"],
            json.dumps([text, was_html, explicit], ensure_ascii=False).encode("utf-8"),
        )
    except (OSError, GLib.Error):
        return None
    return True


def _feed_child(child: subprocess.Popen, pending: list[bytes]) -> None:
    try:
        with child.stdin as pipe:
            pipe.write(pending.pop())
    except (BrokenPipeError, OSError):
        pass
    child.wait()


def launch(args: list[str], data: bytes | None = None) -> None:
    child = subprocess.Popen(
        [*launch_command(), *args],
        stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
        start_new_session=True,
    )
    if data is None:
        threading.Thread(target=child.wait, daemon=True).start()
    else:
        threading.Thread(target=_feed_child, args=(child, [data]), daemon=True).start()


def launch_picker() -> bool:
    try:
        launch(["--clipboard-history"])
    except OSError:
        return False
    return True
