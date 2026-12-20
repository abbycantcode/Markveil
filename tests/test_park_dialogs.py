"""GTK acceptance of the Park documents and Resume work choices."""

import os
from datetime import datetime
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.skipif(os.environ.get("MARKVEIL_TEST_X11") != "1",
                                reason="requires a disposable GTK display")


def tab(name, body="", path=None):
    return SimpleNamespace(display_name=name, get_text=lambda: body,
                           current_file=path, note_binding=None)


def named(widget, name):
    if widget.get_accessible().get_name() == name:
        return widget
    for child in widget.get_children() if hasattr(widget, "get_children") else ():
        match = named(child, name)
        if match:
            return match
    return None


def test_choose_group_and_exact_documents_to_close():
    from mdviewer.park_dialogs import ParkDocumentsDialog
    from gi.repository import Gtk

    first = tab("Untitled.md", "Business trip")
    second = tab("Untitled.md", "Dog sitter")
    regular = tab("notes.md", path="/local/travel/notes.md")
    clip = tab("Clipboard Studio", "sensitive content")
    recording = tab("Recording")
    copied = tab("saved.md", path="/local/saved.md")
    reasons = {id(clip): "Unsaved clipboard tab", id(recording): "Active clipboard recording"}

    def save_copy(original, parent):
        assert original is clip and parent is dialog
        return copied

    dialog = ParkDocumentsDialog(None, [first, second, regular, clip, recording],
                                 unavailable_reason=lambda t: reasons.get(id(t)), save_copy=save_copy)
    try:
        ok = dialog.get_widget_for_response(Gtk.ResponseType.ACCEPT)
        assert not ok.get_sensitive()
        dialog.group_name.set_text("   ")
        assert not ok.get_sensitive()
        dialog.group_name.set_text("  Trip  ")
        assert ok.get_sensitive()
        dialog.next_step.set_text("Call the sitter")
        checkbox = named(dialog, "Park Untitled.md · Dog sitter · Tab 2")
        assert checkbox and checkbox.get_active()
        checkbox.set_active(False)
        for title, reason in (("Clipboard Studio", reasons[id(clip)]), ("Recording", reasons[id(recording)])):
            control = named(dialog, f"Park {title} · {reason}")
            assert control and not control.get_sensitive() and not control.get_active()
        assert named(dialog, "Park notes.md · /local/travel/notes.md · Tab 3")
        assert not named(dialog, "sensitive content")
        assert dialog.get_selection() == ([first, regular], "Trip", "Call the sitter")
        named(dialog, "Save a copy of Clipboard Studio").clicked()
        assert dialog.get_selection() == ([first, regular, copied], "Trip", "Call the sitter")
        for control, _tab in dialog.rows:
            if control.get_sensitive():
                control.set_active(False)
        assert not ok.get_sensitive()
    finally:
        dialog.destroy()


def test_resume_can_choose_same_named_groups_and_empty_state():
    from mdviewer.park_dialogs import ResumeWorkDialog
    from gi.repository import Gtk

    groups = [
        SimpleNamespace(id="new", name="Trip", next_step="Book a train",
                        parked_utc="2026-12-10T08:00:00+00:00", member_count=3),
        SimpleNamespace(id="old", name="Trip", next_step="",
                        parked_utc="2026-12-09T08:00:00+00:00", member_count=1),
    ]
    dialog = ResumeWorkDialog(None, groups)
    try:
        assert dialog.get_selected_id() == "new"
        assert [row[1] for row in dialog.model] == ["Trip", "Trip"]
        assert dialog.model[0][2] == "Book a train"
        assert dialog.model[0][3] == datetime.fromisoformat(groups[0].parked_utc).astimezone().strftime("%Y-%m-%d %H:%M")
        dialog.list.get_selection().select_path(1)
        assert dialog.get_selected_id() == "old"
    finally:
        dialog.destroy()
    dialog = ResumeWorkDialog(None, [])
    try:
        assert not dialog.get_widget_for_response(Gtk.ResponseType.ACCEPT).get_sensitive()
        assert dialog.get_selected_id() is None
        assert named(dialog, "No parked work yet.")
    finally:
        dialog.destroy()


def test_launcher_opens_resume_work_without_open_documents(tmp_path):
    from mdviewer.dialogs import WelcomeView
    actions = []
    welcome = WelcomeView(project_root=tmp_path, on_resume_work=lambda: actions.append("resume"))
    try:
        button = named(welcome, "Resume work…")
        assert button is not None
        button.clicked()
        assert actions == ["resume"]
    finally:
        welcome.destroy()


def test_launcher_inbox_icon_is_available_in_adwaita(tmp_path, monkeypatch):
    from mdviewer.dialogs import WelcomeView
    from gi.repository import Gtk

    monkeypatch.setattr(Gtk.Settings.get_default().props, "gtk_icon_theme_name", "Adwaita")
    welcome = WelcomeView(project_root=tmp_path)
    try:
        content = named(welcome, "Inbox").get_child()
        image = next(child for child in content if isinstance(child, Gtk.Image))
        icon, _ = image.get_icon_name()
        # GTK's has_icon() omits loose symbolic assets on custom search
        # paths. Loading verifies both discoverability and actual SVG parsing.
        pixbuf = Gtk.IconTheme.get_default().load_icon(icon, 22, Gtk.IconLookupFlags.FORCE_SYMBOLIC)
        assert pixbuf.get_width() > 0 and pixbuf.get_height() > 0, icon
    finally:
        welcome.destroy()


def test_modal_choosers_confirm_and_cancel():
    from mdviewer.park_dialogs import (ParkDocumentsDialog, ResumeWorkDialog, choose_park_documents,
                                       choose_resume_work)
    from gi.repository import GLib, Gtk

    document = tab("plan.md", path="/home/test/plan.md")
    def answer_park():
        dialog = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, ParkDocumentsDialog))
        dialog.group_name.set_text("Friday")
        dialog.next_step.set_text("Read line 2")
        dialog.response(Gtk.ResponseType.ACCEPT)
        return False

    GLib.idle_add(answer_park)
    assert choose_park_documents(None, [document], unavailable_reason=lambda _: None,
                                 save_copy=lambda *_: None) == ([document], "Friday", "Read line 2")

    group = SimpleNamespace(id="friday", name="Friday", next_step="Read line 2",
                            parked_utc="2026-12-10T08:00:00+00:00", member_count=1)
    for response, expected in ((Gtk.ResponseType.ACCEPT, group.id), (Gtk.ResponseType.CANCEL, None)):
        def answer_resume():
            dialog = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, ResumeWorkDialog))
            dialog.response(response)
            return False
        GLib.idle_add(answer_resume)
        assert choose_resume_work(None, [group]) == expected
