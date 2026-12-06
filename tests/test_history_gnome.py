"""Bridge input checks without a running compositor or a real clipboard."""

from unittest.mock import Mock

import pytest

pytest.importorskip("gi")

from gi.repository import GLib  # noqa: E402

from mdviewer.history_gnome import GnomeCapture  # noqa: E402


@pytest.fixture
def capture():
    bridge = object.__new__(GnomeCapture)
    bridge.owner = ":1.2"
    bridge.available = True
    bridge.locked = False
    bridge._wanted = True
    bridge._generation = 7
    bridge.item_limit = lambda: 1024
    bridge.on_text = Mock()
    bridge.on_change = Mock()
    bridge.on_status = Mock()
    return bridge


def offer(generation=7, explicit=False, kind="utf-8", data=b"\tfirst\r\n"):
    return GLib.Variant("(ubsay)", (generation, explicit, kind, data))


def test_only_current_authenticated_offers_are_kept(capture):
    capture.receive(":1.3", offer())
    capture.receive(":1.2", offer(generation=6))
    capture.locked = True
    capture.receive(":1.2", offer())
    capture.on_text.assert_not_called()
    capture.on_change.assert_not_called()
    capture.locked = False
    capture.receive(":1.2", offer())
    capture.on_text.assert_called_once_with("\tfirst\r\n", False)


def test_paused_observation_accepts_only_explicit_reads(capture):
    capture._wanted = False
    capture.receive(":1.2", offer())
    capture.on_text.assert_not_called()
    capture.receive(":1.2", offer(explicit=True))
    capture.on_text.assert_called_once_with("\tfirst\r\n", True)


def test_transfer_bounds_encoding_and_status(capture):
    for value in (
        offer(data=b"\xff"),
        offer(data=b"a\0b"),
        offer(data=b"x" * 1025),
        offer(kind="latin-1", data=b"\xe9" * 513),
        offer(kind="oversize", data=b""),
    ):
        capture.receive(":1.2", value)
    capture.on_text.assert_not_called()
    capture.on_status.assert_called_with("The last clipboard item exceeded the size limit.")
    capture.receive(":1.2", offer(kind="latin-1", data=b"\xe9" * 512))
    capture.on_text.assert_called_once_with("é" * 512, False)



def test_bridge_must_be_exported_by_gnome_shell(capture):
    capture.owner = None
    capture.bus = Mock()
    capture.bus.call_sync.return_value = GLib.Variant("(s)", (":1.2",))
    capture._configure = Mock()
    capture._appeared(capture.bus, "bridge", ":1.3")
    assert capture.owner is None
    capture._configure.assert_not_called()
    capture._appeared(capture.bus, "bridge", ":1.2")
    assert capture.owner == ":1.2"
    capture._configure.assert_called_once()
