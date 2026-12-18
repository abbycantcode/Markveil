"""Regression checks for reload, save and preview edits on real file tabs."""

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(not Gtk.init_check([])[0], reason="GTK display unavailable")


@pytest.fixture
def document(tmp_path, monkeypatch):
    from mdviewer.tab import DocumentTab

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "PLAN.md"
    path.write_text("# Plan\n\n- [ ] Check\n")
    tab = DocumentTab(file_path=str(path), view_mode="edit")
    try:
        yield tab, path
    finally:
        tab.cleanup()
        tab.destroy()


def test_reload_compare_cancel_and_discard(document):
    tab, path = document
    original = path.read_text()
    tab.source_buffer.insert_at_cursor("Local edit")
    edited = tab.get_text()
    tab.reload_from_disk()
    assert tab._cancel_reload_btn.get_visible() and not tab._keep_edits_btn.get_visible()
    tab._conflict_infobar.response(2)
    assert tab.diff_active and tab.get_text() == edited and tab.dirty
    tab._cancel_reload_btn.clicked()
    assert not tab._conflict_infobar.get_visible() and not tab.diff_active
    assert tab.source_buffer.can_undo()
    tab.source_buffer.undo()
    assert tab.get_text() == original

    tab.source_buffer.insert_at_cursor("Another edit")
    tab.reload_from_disk()
    tab._conflict_infobar.response(1)
    assert tab.get_text() == original and not tab.dirty
    assert not tab._conflict_infobar.get_visible()


def test_save_conflict_replaces_reload_prompt_and_save_as_returns_to_editor(document):
    tab, path = document
    tab.source_buffer.insert_at_cursor("Keep my work")
    draft = tab.get_text()
    tab.reload_from_disk()
    tab._conflict_infobar.response(2)
    path.write_text("Another editor")
    assert not tab.save()
    assert tab._keep_edits_btn.get_visible() and not tab.diff_active
    tab._conflict_infobar.response(2)
    assert tab.diff_active
    copy = path.with_name("copy.md")
    assert tab.save(str(copy))
    assert not tab.diff_active and not tab._conflict_infobar.get_visible()
    assert copy.read_text() == draft and path.read_text() == "Another editor"


def test_missing_file_keeps_buffer_and_undo_including_after_confirmation(document):
    tab, path = document
    original = tab.get_text()
    path.unlink()
    tab.reload_from_disk()
    assert tab.get_text() == original and not tab.dirty
    assert tab._notice_infobar.get_visible()

    path.write_text(original)
    tab.source_buffer.insert_at_cursor("Keep this draft")
    draft = tab.get_text()
    tab.reload_from_disk()
    path.unlink()
    tab._conflict_infobar.response(1)
    assert not tab.save() and not path.exists()
    assert tab.dirty and tab.get_text() == draft and tab.source_buffer.can_undo()

    copy = path.with_name("rescue.md")
    assert tab.save(str(copy))
    assert copy.read_text() == draft


def test_save_requires_consent_for_the_current_version_even_with_watch_off(document):
    tab, path = document
    assert not tab.watch_enabled
    tab.source_buffer.insert_at_cursor("Local draft")
    draft = tab.get_text()
    path.write_text("First external update")
    assert not tab.save()
    assert tab._conflict_infobar.get_visible() and tab._keep_edits_btn.get_visible()
    tab._conflict_infobar.response(2)
    path.write_text("Second external update")
    tab._keep_edits_btn.clicked()
    assert tab._conflict_infobar.get_visible()
    assert not tab.save()
    assert tab.get_text() == draft and path.read_text() == "Second external update"

    tab._keep_edits_btn.clicked()
    assert not tab._conflict_infobar.get_visible()
    assert path.read_text() == "Second external update"
    path.write_text("Third external update")
    assert not tab.save() and path.read_text() == "Third external update"
    tab._keep_edits_btn.clicked()
    assert tab.save() and path.read_text() == draft and not tab.dirty


@pytest.mark.parametrize("kind", ["same", "symlink", "hardlink"])
def test_save_as_cannot_bypass_external_changes(document, kind):
    tab, path = document
    alias = path.with_name("alias.md")
    if kind == "same":
        alias = path
    elif kind == "symlink":
        alias.symlink_to(path)
    else:
        alias.hardlink_to(path)
    tab.source_buffer.insert_at_cursor("Local draft")
    path.write_text("Changed")
    assert not tab.save(str(alias))
    assert tab.dirty and alias.read_text() == path.read_text() == "Changed"


def test_checkbox_on_stale_preview_keeps_both_versions_while_watch_paused(document):
    tab, path = document
    original = tab.get_text()
    tab.set_watch_enabled(True)
    tab._watch_pause_btn.clicked()
    path.write_text(original + "Another writer\n")
    tab._handle_checkbox_toggle({"index": 0, "line": 3, "checked": True})
    assert path.read_text() == original + "Another writer\n"
    assert "[x]" in tab.get_text() and tab.dirty
    assert tab._conflict_infobar.get_visible()
    assert not tab.save()
    tab.source_buffer.undo()
    assert tab.get_text() == original


def test_checkbox_saves_clean_files_and_preserves_existing_undo_history(document):
    tab, path = document
    path.chmod(0o640)
    tab._handle_checkbox_toggle({"index": 0, "line": 3, "checked": True})
    saved = path.read_text()
    assert "[x]" in saved and not tab.dirty
    assert path.stat().st_mode & 0o777 == 0o640

    tab.source_buffer.insert_at_cursor("Local edit")
    draft = tab.get_text()
    tab._handle_checkbox_toggle({"index": 0, "checked": False})
    assert tab.dirty and path.read_text() == saved
    tab.source_buffer.undo()
    assert tab.get_text() == draft
    tab.source_buffer.undo()
    assert tab.get_text() == saved


def test_reopening_a_conflicting_snapshot_does_not_approve_the_latest_file(document):
    from mdviewer.tab import DocumentTab

    tab, path = document
    tab.source_buffer.insert_at_cursor("Local draft")
    snapshot = tab.snapshot()
    path.write_text("Changed while closed")
    restored = DocumentTab(restored=snapshot)
    try:
        assert restored._conflict_infobar.get_visible()
        assert not restored.save()
        assert restored.snapshot().disk_digest == snapshot.disk_digest
        assert path.read_text() == "Changed while closed"
    finally:
        restored.cleanup()
        restored.destroy()


def test_paste_at_cursor_and_make_link_are_single_undo_actions(document, monkeypatch):
    from mdviewer.clipboard import ClipboardPayload

    tab, path = document
    original = path.read_text()
    reads = []
    payload = ClipboardPayload("**Ready**", was_html=True)

    def read(prefer_html_convert, *, record_history):
        assert not record_history
        reads.append(prefer_html_convert)
        return payload

    monkeypatch.setattr("mdviewer.tab.read_clipboard_smart", read)
    buf = tab.source_buffer
    buf.select_range(buf.get_iter_at_offset(2), buf.get_iter_at_offset(6))
    menu = Gtk.Menu()
    tab.source_view.emit("populate-popup", menu)
    items = {item.get_label(): item for item in menu.get_children()}
    assert not reads
    items["Paste as Markdown here"].activate()
    assert tab.get_text() == original.replace("Plan", "**Ready**")
    buf.undo()
    assert tab.get_text() == original
    buf.select_range(buf.get_iter_at_offset(2), buf.get_iter_at_offset(6))
    payload.text = "not a web link"
    items["Make link from clipboard"].activate()
    assert tab.get_text() == original and buf.get_has_selection()
    payload.text = "https://example.org/a(1)"
    tab.paste_markdown(as_link=True)
    assert tab.get_text() == original.replace("Plan", "[Plan](https://example.org/a%281%29)")
    buf.undo()
    assert tab.get_text() == path.read_text() == original
    tab.set_view_mode("preview")
    tab.paste_markdown()
    assert reads == [True, False, False]


def test_paste_image_only_on_request_creates_private_png_and_one_undo(document, monkeypatch):
    from gi.repository import Gdk, GdkPixbuf
    from mdviewer.image_paste import ImagePasteDialog

    tab, path = document
    original = path.read_text()
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 64, 32)
    image.fill(0x2774EAFF)
    clipboard.set_image(image)
    menu = Gtk.Menu()
    tab.source_view.emit("populate-popup", menu)
    item = next(i for i in menu.get_children() if i.get_label() == "Paste image…")
    assert list(path.parent.glob("*.png")) == []
    monkeypatch.setattr(ImagePasteDialog, "run", lambda dialog: Gtk.ResponseType.CANCEL)
    item.activate()
    assert tab.get_text() == original and not list(path.parent.glob("*.png"))

    def confirm(dialog):
        dialog.alt.set_text("Pilot [25%]")
        return Gtk.ResponseType.ACCEPT

    monkeypatch.setattr(ImagePasteDialog, "run", confirm)
    buf = tab.source_buffer
    buf.select_range(buf.get_iter_at_offset(2), buf.get_iter_at_offset(6))
    item.activate()
    first, = path.parent.glob("*.png")
    assert first.stat().st_mode & 0o777 == 0o600
    assert GdkPixbuf.Pixbuf.new_from_file(str(first)).get_width() == 64
    from mdviewer.markdown_engine import render_document
    assert tab.get_text() == original.replace("Plan", f"![Pilot &#91;25%&#93;]({first.name})")
    assert f'<img alt="Pilot [25%]" src="{first.name}">' in render_document(tab.get_text()).body_markup
    buf.undo()
    assert tab.get_text() == original and first.exists()
    tab.set_view_mode("split")
    tab.paste_image()
    assert len(list(path.parent.glob("*.png"))) == 2
    assert path.read_text() == original
    clipboard.clear()


def test_paste_image_rechecks_target_and_fails_without_partial_file(document, monkeypatch):
    from gi.repository import Gdk, GdkPixbuf
    from mdviewer.image_paste import ImagePasteDialog

    tab, path = document
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text("no image", -1)
    tab.paste_image()
    assert not tab.dirty
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 32, 32)
    image.fill(0x556677FF)
    clipboard.set_image(image)

    def interrupt(dialog):
        tab.source_buffer.insert_at_cursor("newer")
        return Gtk.ResponseType.ACCEPT

    monkeypatch.setattr(ImagePasteDialog, "run", interrupt)
    tab.paste_image()
    assert not list(path.parent.glob("*.png"))
    draft = tab.get_text()
    monkeypatch.setattr(ImagePasteDialog, "run", lambda _: Gtk.ResponseType.ACCEPT)

    def fail(_):
        raise OSError("out of space")

    monkeypatch.setattr("mdviewer.image_paste.os.fsync", fail)
    tab.paste_image()
    assert "out of space" in tab._notice_label.get_text()
    assert tab.get_text() == draft and not list(path.parent.glob("*.png"))
    tab.readonly = True
    assert not tab.can_paste_image
    clipboard.clear()
