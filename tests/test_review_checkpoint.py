"""Review checkpoints track exactly what the reader saw in this file tab."""

import pytest

from mdviewer.diff_engine import diff_texts


@pytest.mark.parametrize("mode", ["unified", "split"])
def test_change_index_includes_deleted_sections_outside_context(mode):
    middle = "\n".join(f"Line {n}" for n in range(10))
    old = f"# Plan\n## Ship\nToday\n{middle}\n\n## Rollback <code>\nRevert release\n"
    new = f"# Plan\n## Ship\nFriday\n{middle}\n"
    report = diff_texts(old, new, mode=mode)
    assert report.hunks_count == 2
    assert '<a href="#diff-change-1">## Ship</a>' in report.html
    assert '<a href="#diff-change-2">## Rollback &lt;code&gt;</a>' in report.html
    assert '<a href="#diff-change-2">Next</a>' in report.html
    assert '<a href="#diff-change-1">Previous</a>' in report.html
    assert 'id="diff-change-2"' in report.html
    assert "Revert release" in report.html


def test_changed_paragraph_before_deleted_section_keeps_heading_order():
    old = "## Launch\nConfirm handoff\n\n## Rollback\nRevert if needed\n"
    report = diff_texts(old, "## Launch\nConfirm with Sam\n")
    assert "## Launch · ## Rollback" in report.html


@pytest.fixture
def document(tmp_path, monkeypatch):
    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    if not Gtk.init_check([])[0]:
        pytest.skip("GTK display unavailable")
    from mdviewer.tab import DocumentTab

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "PLAN.md"
    path.write_text("# Plan\nShip today\n\n## Rollback\nAbort if necessary\n")
    tab = DocumentTab(file_path=str(path), watch_enabled=True)
    try:
        yield tab, path
    finally:
        tab.cleanup()
        tab.destroy()


def test_review_survives_revision_rollover_and_watch_toggle(document):
    tab, path = document
    assert not tab._watch_since_btn.get_sensitive()
    tab._watch_mark_btn.clicked()
    assert tab._watch_since_btn.get_sensitive()
    tab.set_watch_enabled(False)
    tab.set_watch_enabled(True)
    for i in range(30):
        path.write_text(f"# Plan\nShip on day {i}\n")
        tab._handle_watch_debounced()
    assert len(tab.revisions) == 25
    assert all("Rollback" not in text for _, text in tab.revisions)
    tab._watch_since_btn.clicked()
    assert tab.diff_active
    report = tab._diff_regen_fn("unified")
    assert report.old_label == "Reviewed revision 1"
    assert report.new_label == "Revision 31"
    assert "Rollback" in report.html and "Abort if necessary" in report.html
    assert tab.snapshot().text is None


def test_visible_comparison_stays_frozen_until_refresh(document):
    tab, path = document
    tab.mark_reviewed()
    path.write_text("Second version")
    tab._handle_watch_debounced()
    tab.show_since_reviewed()
    assert not tab._review_update.get_visible()
    path.write_text("Third version")
    tab._handle_watch_debounced()
    assert tab._review_update.get_visible()
    tab._diff_split_btn.set_active(True)
    tab.rerender_active_view()
    frozen = tab._diff_regen_fn("split")
    assert "Second" in frozen.html and "Third" not in frozen.html
    assert not tab._watch_bar.get_visible() and tab._diff_bar.get_visible()
    assert tab._review_update.get_visible()
    tab._review_update.clicked()
    assert not tab._review_update.get_visible()
    assert tab._diff_mode == "split"
    assert "Third" in tab._diff_regen_fn("split").html
    path.write_text("Fourth version")
    tab._handle_watch_debounced()
    tab.mark_reviewed()
    assert not tab.diff_active and not tab._review_update.get_visible()
    assert tab._watch_bar.get_visible() and not tab._diff_bar.get_visible()
    assert tab.reviewed_label == "Revision 3"
    tab.show_since_reviewed()
    report = tab._diff_regen_fn("unified")
    assert "Third" in report.html and "Fourth" in report.html


def test_review_does_not_save_or_discard_unsaved_edits(document):
    tab, path = document
    tab.set_watch_enabled(False)
    original = path.read_text()
    tab.source_buffer.insert_at_cursor("Draft")
    tab.mark_reviewed()
    tab.source_buffer.insert_at_cursor(" changes")
    edited = tab.get_text()
    tab.show_since_reviewed()
    report = tab._diff_regen_fn("unified")
    assert "changes" in report.html and report.old_label == "Reviewed unsaved edits"
    tab.hide_diff_overlay()
    assert tab.dirty and tab.get_text() == edited
    assert path.read_text() == original
    assert tab.source_buffer.can_undo()


@pytest.mark.parametrize("replace", ["save_as", "navigate"])
def test_replacing_the_file_clears_checkpoint_and_overlay(document, replace):
    tab, path = document
    tab.set_view_mode("edit")
    tab.mark_reviewed()
    path.write_text("Latest")
    tab.reload_from_disk()
    tab.show_since_reviewed()
    other = path.with_name("other.md")
    if replace == "save_as":
        assert tab.save(str(other))
    else:
        other.write_text("Different")
        assert tab.navigate_to_file(str(other))
    assert tab.reviewed_label is None and tab.revision_count == 1
    assert not tab.diff_active and tab._diff_regen_fn is None
    assert tab._source_scrolled.get_visible()
    assert not tab._watch_since_btn.get_sensitive()
    tab.show_since_reviewed()
    assert not tab.diff_active and "Mark reviewed" in tab._notice_label.get_text()


def test_picker_prefers_checkpoint_only_when_available(document):
    from mdviewer.dialogs import DiffPickerDialog

    tab, path = document
    for pinned in (False, True):
        if pinned:
            tab.mark_reviewed()
        picker = DiffPickerDialog(
            None, has_revisions=True, current_file=str(path), reviewed_label=tab.reviewed_label,
        )
        try:
            assert picker._radio_reviewed.get_sensitive() == pinned
            assert picker.get_selection()["source"] == ("reviewed" if pinned else "revision")
            picker._radio_files.set_active(True)
            assert picker._files_grid.get_sensitive()
        finally:
            picker.destroy()
