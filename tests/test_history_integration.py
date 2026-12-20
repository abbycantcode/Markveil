"""Real GTK/X11 tests. Opt in only on a disposable graphical display."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("MARKVEIL_TEST_X11") != "1",
    reason="requires an isolated X11 server and session bus",
)


def until(predicate, timeout=3):
    from gi.repository import GLib

    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return
        time.sleep(0.005)
    assert predicate()


def test_x11_capture_restore_and_session_lifecycle(tmp_path, monkeypatch):
    from mdviewer.history import HistoryLimits
    from mdviewer.history_app import HistoryApplication
    from gi.repository import Gdk, Gio, GLib, Gtk

    assert Gtk.init_check([])[0]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_SESSION_ID", "markveil-test-x11")
    monkeypatch.setenv("XDG_SEAT", "markveil-x11-test")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    app = HistoryApplication()
    assert app.register(None)
    assert app.get_dbus_connection() is not None
    assert not app.observing
    app.activate()
    assert app.picker is not None
    picker = app.picker
    desktop_file = Path(__file__).resolve().parents[1] / "dev.abby.markveil.history.desktop"
    launcher = GLib.KeyFile()
    launcher.load_from_file(str(desktop_file), GLib.KeyFileFlags.NONE)
    assert GLib.get_prgname() == Gdk.get_program_class() == desktop_file.stem
    assert launcher.get_string("Desktop Entry", "StartupWMClass") == desktop_file.stem
    display = picker.get_display()
    clipboard = Gtk.Clipboard.get_for_display(display, Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text("before enabling", -1)
    display.sync()
    app.set_enabled(True)
    assert app.observing
    assert app.history.entries == []
    app.capture_current()
    until(lambda: len(app.history.entries) == 1)
    assert app.history.entries[0].text == "before enabling"
    app.clear()
    picker.destroy()
    assert app.picker is None

    primary = Gtk.Clipboard.get_for_display(display, Gdk.SELECTION_PRIMARY)
    primary.set_text("PRIMARY only", -1)
    originals = ["\t" + "a" * 220 + "\r\nFind This Later e\u0301 👋\n"]
    originals.extend(f"synthetic item {number}" for number in range(1, 8))
    for index, text in enumerate(originals, 1):
        clipboard.set_text(text, -1)
        display.sync()
        until(lambda: len(app.history.entries) == index)
    assert [entry.text for entry in app.history.entries] == originals[::-1]

    # Remote CLI launches address the same process and show a single picker.
    cli = Path(__file__).resolve().parent.parent / "md_viewer.py"
    launch = [sys.executable, str(cli), "--clipboard-history"]
    first = subprocess.Popen(launch)
    until(lambda: first.poll() is not None)
    assert first.returncode == 0
    second = subprocess.Popen(launch)
    picker = app.picker
    until(lambda: second.poll() is not None)
    assert second.returncode == 0 and app.picker is picker
    picker.search.set_text("FIND THIS LATER")
    picker.refresh()
    assert len(picker.rows) == 1

    # Selecting a row leaves the clipboard alone. The primary view gives
    # Enter a visible purpose and keeps preview behind the actions menu.
    assert not picker.results.get_activate_on_single_click()
    assert not picker.results.get_headers_visible()
    assert picker.copy_hint.get_accessible().get_name() == "Enter to copy"
    assert picker.get_title() == "Markveil Clipboard History"
    assert picker.get_style_context().has_class("markveil-window")
    path = Gtk.TreePath.new_from_indices([0])
    picker.results.set_cursor(path)
    assert clipboard.wait_for_text() == originals[-1]
    picker.preview_action.clicked()
    assert picker.pages.get_visible_child_name() == "preview"
    preview = picker.preview_text.get_buffer()
    assert preview.get_text(*preview.get_bounds(), True) == originals[0]
    assert clipboard.wait_for_text() == originals[-1]
    picker.preview_back.clicked()
    assert picker.pages.get_visible_child_name() == "history"
    assert preview.get_char_count() == 0

    # A rejected write keeps the picker, selection and old order.
    original_claim = Gtk.selection_owner_set_for_display
    monkeypatch.setattr(Gtk, "selection_owner_set_for_display", lambda *_args: False)
    picker.search.emit("activate")
    assert app.picker is picker
    assert app.history.entries[0].text == originals[-1]
    assert "refused" in app.status
    monkeypatch.setattr(Gtk, "selection_owner_set_for_display", original_claim)
    # Activating the selected row still resolves the clip before a queued
    # history refresh updates the display.
    selected = picker._selected()
    assert selected is not None
    assert app.admit(selected.text, True, True)
    assert app.history.entries[0] is not selected
    picker.results.row_activated(path, picker.results.get_column(0))
    assert app.picker is None
    restored = clipboard.wait_for_contents(Gdk.Atom.intern("UTF8_STRING", False))
    assert bytes(restored.get_data()).decode() == originals[0]
    assert app.history.entries[0].text == originals[0]
    assert len(app.history.entries) == 8
    assert app.current is app.history.entries[0]

    app.activate()
    latin = app.history.add("café")
    app.restore(latin)
    legacy = clipboard.wait_for_contents(Gdk.Atom.intern("STRING", False))
    assert bytes(legacy.get_data()) == b"caf\xe9"

    app.toggle_pause()
    assert app.current is None
    clipboard.set_text("copied while paused", -1)
    display.sync()
    app.toggle_pause()
    clipboard.set_text("copied after resume", -1)
    display.sync()
    until(lambda: app.history.entries[0].text == "copied after resume")
    assert app.history.search("copied while paused") == []

    clipboard.set_text("queued before global pause", -1)
    display.sync()
    app.set_all_paused(True)
    assert not app.observing
    clipboard.set_text("private during global pause", -1)
    display.sync()
    app.set_all_paused(False)
    clipboard.set_text("resumed normally", -1)
    display.sync()
    until(lambda: app.history.entries[0].text == "resumed normally")
    assert app.history.search("global pause") == []

    clipboard.set_text("queued before clear", -1)
    display.sync()
    app.clear()
    clipboard.set_text("after clear", -1)
    display.sync()
    until(lambda: len(app.history.entries) == 1)
    assert app.history.entries[0].text == "after clear"

    assert app.apply_limits(HistoryLimits(3, 64))
    for size in (65535, 65536):
        clipboard.set_text("x" * (size - 3) + "€", -1)
        display.sync()
        until(lambda: app.history.entries[0].size == size)
    too_large = "z" * 65537
    clipboard.set_text(too_large, -1)
    display.sync()
    until(lambda: "64 KiB" in app.status)
    assert clipboard.wait_for_text() == too_large
    assert app.history.entries[0].size == 65536

    # Studio admits conversions only on explicit request when observing.
    from mdviewer.history_ipc import send_entry
    import threading

    sent = []
    sender = threading.Thread(target=lambda: sent.append(send_entry("# Converted", True)))
    sender.start()
    until(lambda: not sender.is_alive())
    assert sent == [False]
    assert not app.history.search("Converted")
    sender = threading.Thread(target=lambda: sent.append(send_entry("# Converted", True, explicit=True)))
    sender.start()
    until(lambda: not sender.is_alive())
    assert app.history.entries[0].source == "HTML → Markdown"

    # GTK switches to the ICCCM INCR protocol for an offer above the X11
    # maximum single-property size. Verify the chunks actually arrived.
    incremental = []
    capture = app.capture
    read_data = capture._on_data

    def track_incremental(transfer):
        incremental.append(transfer.incremental)
        read_data(transfer)

    monkeypatch.setattr(capture, "_on_data", track_incremental)
    assert app.apply_limits(HistoryLimits(3, 1024))
    big = "L" * (1024 * 1024)
    clipboard.set_text(big, -1)
    display.sync()
    until(lambda: app.history.entries[0].size == len(big))
    assert any(incremental)
    clipboard.set_text(big + "z", -1)
    display.sync()
    until(lambda: "1024 KiB" in app.status)
    assert app.history.entries[0].text == big

    # A confidential offer is skipped even if its UTF-8 text is readable.
    sensitive = Gtk.Invisible.new()
    selection_reads = []
    sensitive.realize()
    Gtk.selection_add_targets(
        sensitive, Gdk.SELECTION_CLIPBOARD,
        [Gtk.TargetEntry.new(name, 0, 0)
         for name in ("UTF8_STRING", "x-kde-passwordManagerHint")],
    )

    def sensitive_get(_widget, data, _info, _stamp):
        selection_reads.append(data.get_target().name())
        data.set_text("excluded synthetic text", -1)

    sensitive.connect("selection-get", sensitive_get)
    assert Gtk.selection_owner_set_for_display(
        display, sensitive, Gdk.SELECTION_CLIPBOARD, Gdk.CURRENT_TIME,
    )
    display.sync()
    until(lambda: "excluded" in app.status)
    assert selection_reads == []
    assert not app.history.search("excluded synthetic")
    sensitive.destroy()

    # Drain the one capture source before shutting down the fixture.
    while GLib.MainContext.default().iteration(False):
        pass
    def unwritable(_enabled):
        raise PermissionError
    with monkeypatch.context() as failing:
        failing.setattr("mdviewer.history_app.set_autostart", unwritable)
        app.set_enabled(False)
        assert not app.observing and app.history.entries == []
        assert app.disable_pending and "future logins" in app.status
    app.retry()
    assert not app.disable_pending
    assert not app.observing and app.history.entries == []
    assert not (tmp_path / "autostart" / "dev.abby.markveil.history.desktop").exists()
    assert too_large.encode() not in (tmp_path / "markveil" / "clipboard-history.json").read_bytes()
    assert not app.get_flags() & Gio.ApplicationFlags.NON_UNIQUE
    # Let GApplication unregister its D-Bus objects and release its default
    # instance before another GTK application starts in this test process.
    app.hold()
    GLib.idle_add(app.quit)
    assert app.run(["markveil", "--service"]) == 0
    assert not app.get_is_registered()


def test_first_manual_capture_starts_a_quiet_session_owner(tmp_path, monkeypatch):
    import json
    import textwrap

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_SEAT", "markveil-manual-test")
    marker = "synthetic first manual Studio capture"
    script = textwrap.dedent("""
        from mdviewer.history_app import run_picker
        from gi.repository import Gio, GLib

        observed = []
        def inspect_quiet_owner():
            app = Gio.Application.get_default()
            observed.append((
                app.picker is None,
                app.observing,
                [(item.text, item.source) for item in app.history.entries],
            ))
            app.quit()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(inspect_quiet_owner)
        code = run_picker(record=True)
        expected = [(True, False, [("synthetic first manual Studio capture", "Manual · Text")])]
        raise SystemExit(0 if code == 0 and observed == expected else 1)
    """)
    result = subprocess.run(
        [sys.executable, "-c", script], input=json.dumps([marker, False, False]),
        text=True, capture_output=True, timeout=8,
    )
    assert result.returncode == 0, result.stderr


def test_live_clipboard_denies_unrelated_session_clients(tmp_path, monkeypatch):
    from gi.repository import Gio, GLib

    from mdviewer.history import launch_command, picker_id
    from mdviewer.history_ipc import INTERFACE, object_path, send_entry

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_SEAT", f"unrelated-{os.getpid()}")
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    service = subprocess.Popen([*launch_command(), "--clipboard-history-attach"])
    try:
        until(lambda: send_entry("Synthetic private clip", False, explicit=True))
        name = picker_id()
        with pytest.raises(GLib.Error) as denied:
            bus.call_sync(
                name, object_path(name), INTERFACE, "Studio",
                GLib.Variant("(s)", ('["snapshot", []]',)), GLib.VariantType.new("(s)"),
                Gio.DBusCallFlags.NO_AUTO_START, 1000, None,
            )
        assert Gio.DBusError.get_remote_error(denied.value) == INTERFACE + ".Denied"
    finally:
        service.terminate()
        service.wait(timeout=5)
