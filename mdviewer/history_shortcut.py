"""GNOME's session-native shortcut for the compact History picker."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, Gio, Gtk  # noqa: E402

from mdviewer.history import launch_command  # noqa: E402

MEDIA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM = MEDIA + ".custom-keybinding"
SHELL = "org.gnome.shell.keybindings"
PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/markveil-history/"
BINDING = "<Super>v"
NOTIFICATIONS = "toggle-message-tray"
_COMMAND = "mdv --clipboard-history"
_KEYBINDING_SCHEMAS = (
    MEDIA, SHELL, "org.gnome.desktop.wm.keybindings", "org.gnome.mutter.keybindings",
    "org.gnome.mutter.wayland.keybindings",
)


@dataclass(frozen=True)
class ShortcutResult:
    message: str
    registered: bool = False
    can_reassign_notifications: bool = False


def is_gnome() -> bool:
    return any("gnome" in desktop.lower() for desktop in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"))


def _uses_super_v(accelerator: str) -> bool:
    key, modifiers = Gtk.accelerator_parse(accelerator)
    super_modifiers = Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD4_MASK
    return Gdk.keyval_to_lower(key) == Gdk.KEY_v and bool(modifiers & super_modifiers) and not (
        modifiers & ~super_modifiers
    )


def set_gnome_shortcut(
    *, reassign_notifications: bool = False, replace_custom: bool = False,
    source: Gio.SettingsSchemaSource | None = None, backend=None,
) -> ShortcutResult:
    fallback = f"Bind {_COMMAND} in your desktop's keyboard settings."
    if not is_gnome():
        return ShortcutResult(f"GNOME shortcut settings are unavailable. {fallback}")
    source = source or Gio.SettingsSchemaSource.get_default()
    if source is None:
        return ShortcutResult(f"GNOME shortcut settings are unavailable. {fallback}")
    parent_schema = source.lookup(MEDIA, True)
    custom_schema = source.lookup(CUSTOM, True)
    if parent_schema is None or custom_schema is None:
        return ShortcutResult(f"GNOME shortcut settings are unavailable. {fallback}")

    parent = Gio.Settings.new_full(parent_schema, backend, None)
    stored = parent.get_strv("custom-keybindings")
    custom = Gio.Settings.new_full(custom_schema, backend, PATH)
    existing_binding = custom.get_string("binding") if PATH in stored else ""
    if existing_binding and not _uses_super_v(existing_binding) and not replace_custom:
        return ShortcutResult("Clipboard History already has a custom shortcut.")
    for path in stored:
        if path == PATH:
            continue
        existing = Gio.Settings.new_full(custom_schema, backend, path)
        if _uses_super_v(existing.get_string("binding")):
            return ShortcutResult(f"Super+V is assigned to another custom shortcut. {fallback}")

    notifications = None
    original_notification_keys = []
    alternative_notification_keys = []
    for schema_id in _KEYBINDING_SCHEMAS:
        schema = source.lookup(schema_id, True)
        if schema is None:
            continue
        settings = Gio.Settings.new_full(schema, backend, None)
        for key in schema.list_keys():
            value = settings.get_value(key)
            if value.get_type_string() == "s":
                bindings = [value.get_string()]
            elif value.get_type_string() == "as":
                bindings = value.get_strv()
            else:
                continue
            if not any(_uses_super_v(binding) for binding in bindings):
                continue
            if schema_id != SHELL or key != NOTIFICATIONS:
                return ShortcutResult(f"Super+V is assigned to another GNOME action. {fallback}")
            notifications = settings
            original_notification_keys = bindings
            alternative_notification_keys = [item for item in bindings if not _uses_super_v(item)]

    if notifications is not None:
        alternate = any(Gtk.accelerator_parse(item)[0] for item in alternative_notification_keys)
        can_reassign = alternate and notifications.is_writable(NOTIFICATIONS)
        if not reassign_notifications or not can_reassign:
            return ShortcutResult(
                f"GNOME Notifications already uses Super+V. {fallback}",
                can_reassign_notifications=can_reassign,
            )

    values = {
        "name": "Markveil Clipboard History",
        "binding": BINDING,
        "command": shlex.join([*launch_command(), "--clipboard-history"]),
    }
    if not all(custom.is_writable(key) for key in values) or not parent.is_writable("custom-keybindings"):
        return ShortcutResult(f"GNOME shortcut settings are locked. {fallback}")

    custom.delay()
    if not all(custom.set_string(key, value) for key, value in values.items()):
        custom.revert()
        return ShortcutResult(f"Could not save the History shortcut. {fallback}")
    if notifications is not None and not notifications.set_strv(NOTIFICATIONS, alternative_notification_keys):
        custom.revert()
        return ShortcutResult(f"Could not update the notification shortcut. {fallback}")
    if PATH not in stored and not parent.set_strv("custom-keybindings", [*stored, PATH]):
        if notifications is not None:
            notifications.set_strv(NOTIFICATIONS, original_notification_keys)
        custom.revert()
        return ShortcutResult(f"Could not save the History shortcut. {fallback}")
    custom.apply()
    Gio.Settings.sync()
    return ShortcutResult("Super+V opens Clipboard History.", registered=True)
