"""Explicit per-user installation for the bundled GNOME clipboard extension."""

from __future__ import annotations

import json
import os
from pathlib import Path

from gi.repository import Gio, GLib

from mdviewer.history import _atomic_write, set_autostart
from mdviewer.history_shortcut import is_gnome

UUID = "clipboard-history@markveil"
EXTENSION_FILES = ("sessionLock.js", "clipboardOwner.js", "projectDock.js", "extension.js", "metadata.json")


def install_gnome_clipboard(*, projects_only: bool = False) -> None:
    session_types = ("wayland", "x11") if projects_only else ("wayland",)
    if os.environ.get("XDG_SESSION_TYPE") not in session_types or not is_gnome():
        session = "GNOME Wayland or X11" if projects_only else "GNOME Wayland"
        raise RuntimeError(f"Run this command from a {session} session.")
    source = Gio.SettingsSchemaSource.get_default()
    schema = source.lookup("org.gnome.shell", True) if source else None
    if schema is None:
        raise RuntimeError("GNOME Shell extension settings are unavailable.")
    shell = Gio.Settings.new_full(schema, None, None)
    if (
        not shell.get_boolean("allow-extension-installation")
        or shell.get_boolean("disable-user-extensions")
    ):
        raise RuntimeError("GNOME must allow user extensions before installing Clipboard History.")

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    reply = bus.call_sync(
        "org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions",
        "org.freedesktop.DBus.Properties", "Get",
        GLib.Variant("(ss)", ("org.gnome.Shell.Extensions", "ShellVersion")),
        GLib.VariantType.new("(v)"), Gio.DBusCallFlags.NONE, 2000, None,
    )
    version = reply.unpack()[0].split(".", 1)[0]
    root = Path(__file__).resolve().parents[1] / "extensions" / UUID
    files = {name: (root / name).read_text(encoding="utf-8") for name in EXTENSION_FILES}
    if version not in json.loads(files["metadata.json"])["shell-version"]:
        raise RuntimeError(f"The Markveil extension has been verified on GNOME 46. This session uses GNOME {version}.")

    updates = {}
    enabled = shell.get_strv("enabled-extensions")
    if UUID not in enabled:
        updates["enabled-extensions"] = [*enabled, UUID]
    disabled = shell.get_strv("disabled-extensions")
    if UUID in disabled:
        updates["disabled-extensions"] = [item for item in disabled if item != UUID]
    if any(not shell.is_writable(key) for key in updates):
        raise RuntimeError("GNOME Shell extension settings are locked.")

    target = Path(GLib.get_user_data_dir()) / "gnome-shell" / "extensions" / UUID
    for name, content in files.items():
        _atomic_write(target / name, content)

    shell.delay()
    if not all(shell.set_strv(key, values) for key, values in updates.items()):
        shell.revert()
        raise RuntimeError("Could not enable the Markveil extension in GNOME.")
    try:
        if not projects_only:
            set_autostart(True)
    except OSError:
        shell.revert()
        raise
    shell.apply()
    Gio.Settings.sync()
