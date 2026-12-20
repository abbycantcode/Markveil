"""Exercise extension installation in a private temporary user data directory."""

from unittest.mock import Mock

import pytest

pytest.importorskip("gi")

from mdviewer import history_gnome_setup as setup  # noqa: E402


@pytest.fixture
def shell(monkeypatch, tmp_path):
    settings = Mock()
    settings.get_boolean.side_effect = {"allow-extension-installation": True,
                                        "disable-user-extensions": False}.__getitem__
    settings.get_strv.return_value = []
    bus = Mock()
    bus.call_sync.return_value.unpack.return_value = ("46.0",)
    gio = Mock()
    gio.Settings.new_full.return_value = settings
    gio.bus_get_sync.return_value = bus
    glib = Mock()
    glib.get_user_data_dir.return_value = str(tmp_path)
    monkeypatch.setattr(setup, "Gio", gio)
    monkeypatch.setattr(setup, "GLib", glib)
    monkeypatch.setattr(setup, "is_gnome", lambda: True)
    monkeypatch.setattr(setup, "set_autostart", Mock())
    return settings


@pytest.mark.parametrize("session_type", ["wayland", "x11"])
def test_project_dock_installs_without_enabling_history(monkeypatch, shell, tmp_path, session_type):
    monkeypatch.setenv("XDG_SESSION_TYPE", session_type)
    setup.install_gnome_clipboard(projects_only=True)

    target = tmp_path / "gnome-shell" / "extensions" / setup.UUID
    assert (target / "projectDock.js").is_file()
    assert (target / "clipboardOwner.js").is_file()
    assert (target / "sessionLock.js").is_file()
    assert (target / "metadata.json").is_file()
    shell.set_strv.assert_called_once_with("enabled-extensions", [setup.UUID])
    setup.set_autostart.assert_not_called()


def test_wayland_history_install_enables_login_capture(monkeypatch, shell):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    setup.install_gnome_clipboard()

    setup.set_autostart.assert_called_once_with(True)
    shell.apply.assert_called_once()


def test_wayland_history_install_rejects_x11(monkeypatch, shell):
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    with pytest.raises(RuntimeError, match="GNOME Wayland"):
        setup.install_gnome_clipboard()

    setup.set_autostart.assert_not_called()
