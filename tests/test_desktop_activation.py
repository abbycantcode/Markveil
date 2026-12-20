"""Check launch ordering without consuming a real desktop activation token."""

from unittest.mock import Mock, call

import pytest

from mdviewer import desktop


@pytest.fixture
def startup(monkeypatch):
    notification = Mock()
    monkeypatch.setattr(desktop.Gtk.Window, "set_auto_startup_notification", notification)
    monkeypatch.setattr(desktop, "gnome_wayland", lambda: True)
    window = Mock(spec=desktop.Gtk.Window)
    window.get_visible.return_value = False
    return window, notification


def test_activation_waits_for_frame_then_reuses_window(startup):
    window, notification = startup
    window.show_all.side_effect = lambda: notification.assert_called_once_with(False)
    desktop.present_window(window, show_all=True, timestamp=42)
    notification.assert_has_calls([call(False), call(True)])
    window.show_all.assert_called_once()
    window.get_visible.return_value = True
    desktop.present_window(window)
    window.present.assert_not_called()
    signal, draw = window.connect_after.call_args.args
    assert signal == "draw"
    assert not draw(window, None)
    window.disconnect.assert_called_once_with(window.connect_after.return_value)
    window.present_with_time.assert_not_called()
    window.get_mapped.return_value = True
    tick, = window.add_tick_callback.call_args.args
    assert not tick(window, None)
    window.present_with_time.assert_called_once_with(42)
    desktop.present_window(window, show_all=True)
    window.present.assert_called_once()
    window.show_all.assert_called_once()


def test_dismissal_before_frame_does_not_reopen_window(startup):
    window, _ = startup
    desktop.present_window(window)
    window.connect_after.call_args.args[1](window, None)
    window.get_mapped.return_value = False
    assert not window.add_tick_callback.call_args.args[0](window, None)
    window.present.assert_not_called()
    window.present_with_time.assert_not_called()


def test_failed_show_restores_notifications_and_allows_retry(startup):
    window, notification = startup
    window.show.side_effect = RuntimeError("Could not show")
    with pytest.raises(RuntimeError, match="Could not show"):
        desktop.present_window(window)
    assert notification.call_args_list == [call(False), call(True)]
    window.disconnect.assert_called_once()
    window.show.side_effect = None
    desktop.present_window(window)
    assert window.show.call_count == 2


def test_other_desktops_present_immediately(startup, monkeypatch):
    window, notification = startup
    monkeypatch.setattr(desktop, "gnome_wayland", lambda: False)
    desktop.present_window(window)
    notification.assert_not_called()
    window.show.assert_called_once()
    window.present.assert_called_once()
    window.connect_after.assert_not_called()
