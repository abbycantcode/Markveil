"""Exercise source-only edits through the GTK editor and the real inspector."""

import pytest
from test_gui_smoke import _GTK_AVAILABLE, _pump_events, _run_app_scenario, _wait_for

pytestmark = pytest.mark.skipif(not _GTK_AVAILABLE, reason="GTK display unavailable")


@pytest.fixture
def studio(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for kind in ("CONFIG", "STATE", "DATA"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / kind))
    app = MarkdownViewerApp()
    app.config.sidebar_visible = True
    return app


def test_typing_updates_position_outline_and_context_without_rendering(studio, monkeypatch):
    def check(app):
        app.action_new_tab()
        tab, sidebar = app.get_active_tab(), app.sidebar
        renders = tab.render_count
        sidebar.set_active_tab("outline")
        _pump_events()
        reads = []
        read = tab.get_text

        def capture():
            reads.append(True)
            return read()

        monkeypatch.setattr(tab, "get_text", capture)
        for chunk in ("# Start\n\n", "```\n# Example\n```\n\n", "## End\n\n", "Café"):
            tab.source_view.emit("insert-at-cursor", chunk)
        assert app._cursor_lbl.get_text() == "Ln 9, Col 5"
        tab.source_view.emit("backspace")
        assert app._cursor_lbl.get_text() == "Ln 9, Col 4"
        assert not reads
        _wait_for(lambda: len(tab.headings) == 2, "Edit did not refresh the outline")
        assert len(reads) == 1 and tab._context_report is None
        assert [h.text for h in sidebar._shown_headings] == ["Start", "End"]
        assert tab.active_heading_slug == sidebar._active_slug == "end"
        assert app.window.get_focus() is tab.source_view
        app._on_sidebar_heading_clicked(tab.headings[0])
        assert app._cursor_lbl.get_text() == "Ln 1, Col 1"
        assert sidebar._active_slug == "start"
        sidebar.set_active_tab("context")
        tab.source_view.emit("insert-at-cursor", "More words.\n")
        _wait_for(lambda: sidebar._shown_report and sidebar._shown_report.chars == len(read()),
                  "Context did not pick up the source edit")
        assert sidebar._shown_report.sections[-1].line == 8
        assert tab.render_count == renders
        assert tab.dirty and tab.snapshot().text == read()

    _run_app_scenario(studio, check)


def test_private_draft_has_metadata_before_any_preview(studio, tmp_path):
    def check(app):
        tab = app.open_text_tab(text="# Private draft", mode="edit", clipboard_mode=True)
        assert tab.headings[0].text == "Private draft"
        assert tab.context_report.chars == len(tab.get_text())
        tab.load_clipboard_payload("# Replacement", record_history=False)
        assert tab.headings[0].text == "Replacement"
        assert tab.save(str(tmp_path / "example.txt"))
        assert not tab.headings and not app.sidebar._shown_headings
        assert tab.render_count == 0

    _run_app_scenario(studio, check)


def test_immediate_review_uses_current_heading_and_preserves_selection(studio, monkeypatch):
    from gi.repository import Gtk

    from mdviewer.dialogs import CommentEditorDialog

    prompts = []

    def cancel(dialog):
        prompts.append((dialog.get_heading(), dialog.get_quote()))
        return Gtk.ResponseType.CANCEL

    monkeypatch.setattr(CommentEditorDialog, "run", cancel)

    def check(app):
        app.action_new_tab()
        tab = app.get_active_tab()
        renders = tab.render_count
        tab.source_view.emit("insert-at-cursor", "# First\n\n## Second\n\nA passage")
        buf = tab.source_buffer
        buf.select_range(buf.get_end_iter(), buf.get_iter_at_line(4))
        before = tab.snapshot()
        tab.request_add_comment()
        assert prompts == [("Second", "A passage")]
        assert tab.snapshot() == before and buf.get_has_selection()
        assert (before.cursor_line, before.cursor_column) == (5, 9)
        assert not tab.review_session.list() and tab.render_count == renders

    _run_app_scenario(studio, check)


def test_pending_edits_follow_the_visible_mode(studio, tmp_path):
    path = tmp_path / "example.py"
    path.write_text("# A code comment\n")

    def check(app):
        app.action_new_tab()
        tab = app.get_active_tab()
        before = tab.render_count
        tab.source_view.emit("insert-at-cursor", "# Original\n")
        tab.set_view_mode("split")
        _pump_events(.4)
        assert tab.render_count == before + 1
        tab.source_view.emit("insert-at-cursor", "\n## Added\n")
        tab.set_view_mode("edit")
        _wait_for(lambda: len(tab.headings) == 2, "Last split edit was lost")
        assert tab.render_count == before + 1
        tab.set_view_mode("preview")
        _pump_events(.4)
        assert "Added" in tab.last_render_result.body_markup
        assert tab.render_count == before + 2
        code = app.open_file(str(path), mode="edit")
        code.source_view.emit("insert-at-cursor", "# More comments\n")
        _wait_for(lambda: code.context_report.lines == 2, "Code metrics stayed stale")
        assert not code.headings and not app.sidebar._shown_headings

    _run_app_scenario(studio, check)
