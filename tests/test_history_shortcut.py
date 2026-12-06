"""GNOME shortcut registration tests using a private in-memory settings backend."""

from __future__ import annotations

import shutil
import subprocess

import pytest

gi = pytest.importorskip("gi")

from mdviewer.history_shortcut import (  # noqa: E402
    BINDING, CUSTOM, MEDIA, NOTIFICATIONS, PATH, SHELL, set_gnome_shortcut,
)
from gi.repository import Gio  # noqa: E402


@pytest.fixture
def shortcut_settings(tmp_path, monkeypatch):
    compiler = shutil.which("glib-compile-schemas")
    if not compiler:
        pytest.skip("fixture requires glib-compile-schemas")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    (tmp_path / "shortcuts.gschema.xml").write_text(
        f"""<schemalist>
          <schema id="{MEDIA}" path="/org/gnome/settings-daemon/plugins/media-keys/">
            <key name="custom-keybindings" type="as"><default>[]</default></key>
          </schema>
          <schema id="{CUSTOM}">
            <key name="name" type="s"><default>''</default></key>
            <key name="binding" type="s"><default>''</default></key>
            <key name="command" type="s"><default>''</default></key>
          </schema>
          <schema id="{SHELL}" path="/org/gnome/shell/keybindings/">
            <key name="{NOTIFICATIONS}" type="as"><default>['&lt;Super&gt;v', '&lt;Super&gt;m']</default></key>
            <key name="unrelated" type="as"><default>['&lt;Super&gt;b']</default></key>
          </schema>
        </schemalist>""",
        encoding="utf-8",
    )
    subprocess.run([compiler, "--strict", str(tmp_path)], check=True)
    source = Gio.SettingsSchemaSource.new_from_directory(str(tmp_path), None, False)
    backend = Gio.memory_settings_backend_new()

    def settings(schema, path=None):
        return Gio.Settings.new_full(source.lookup(schema, False), backend, path)

    def register(**kwargs):
        return set_gnome_shortcut(source=source, backend=backend, **kwargs)

    return settings, register


def test_preserves_alternate_notification_binding(shortcut_settings):
    settings, register = shortcut_settings
    shell = settings(SHELL)
    original = shell.get_strv(NOTIFICATIONS)
    result = register()
    assert not result.registered and result.can_reassign_notifications
    assert shell.get_strv(NOTIFICATIONS) == original
    assert settings(MEDIA).get_strv("custom-keybindings") == []

    assert register(reassign_notifications=True).registered
    assert shell.get_strv(NOTIFICATIONS) == ["<Super>m"]
    assert shell.get_strv("unrelated") == ["<Super>b"]
    assert settings(MEDIA).get_strv("custom-keybindings") == [PATH]
    shortcut = settings(CUSTOM, PATH)
    assert shortcut.get_string("binding") == BINDING
    assert shortcut.get_string("command").endswith(" --clipboard-history")
    assert register().registered
    assert settings(MEDIA).get_strv("custom-keybindings") == [PATH]


def test_refuses_custom_and_only_notification_binding(shortcut_settings):
    settings, register = shortcut_settings
    shell = settings(SHELL)
    assert shell.set_strv(NOTIFICATIONS, [BINDING])
    result = register(reassign_notifications=True)
    assert not result.registered and not result.can_reassign_notifications
    assert shell.get_strv(NOTIFICATIONS) == [BINDING]

    assert shell.set_strv(NOTIFICATIONS, [])
    other = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom1/"
    assert settings(CUSTOM, other).set_string("binding", "<Mod4>v")
    assert settings(MEDIA).set_strv("custom-keybindings", [other])
    assert not register(reassign_notifications=True).registered
    assert settings(MEDIA).get_strv("custom-keybindings") == [other]
    assert settings(CUSTOM, other).get_string("binding") == "<Mod4>v"


def test_registers_an_unclaimed_chord(shortcut_settings):
    settings, register = shortcut_settings
    assert settings(SHELL).set_strv(NOTIFICATIONS, ["<Super>m"])
    assert register().registered
    assert settings(CUSTOM, PATH).get_string("binding") == BINDING


def test_preserves_existing_history_chord_unless_user_reassigns(shortcut_settings):
    settings, register = shortcut_settings
    assert settings(SHELL).set_strv(NOTIFICATIONS, ["<Super>m"])
    assert register().registered
    custom = settings(CUSTOM, PATH)
    assert custom.set_string("binding", "<Super><Shift>v")
    assert not register().registered
    assert custom.get_string("binding") == "<Super><Shift>v"
    assert register(replace_custom=True).registered
    assert custom.get_string("binding") == BINDING
