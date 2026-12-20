"""Check review anchors in a live WebKit page and its GTK inspector."""

import pytest
from test_gui_smoke import _GTK_AVAILABLE, _pump_events, _run_app_scenario, _wait_for

pytestmark = pytest.mark.skipif(not _GTK_AVAILABLE, reason="GTK display unavailable")


def _js(tab, script):
    result = []
    tab._eval_js(script, result.append)
    _wait_for(lambda: result, "WebKit did not answer")
    return result[0]


def _markers(tab, numbers):
    def matches():
        return not tab.webview.is_loading() and _js(tab, """Array.from(
            document.querySelectorAll('.mdv-review-marker:not([hidden])'),
            button => button.dataset.number).join(',')""") == numbers

    _wait_for(matches, f"Missing review markers {numbers}")


def test_review_markers_follow_the_passage_without_mutating_the_document(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    for name in ("STATE", "CONFIG", "DATA"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    source = tmp_path / "demo.md"
    text = "# Pilot\n\nStart the **new index** today.\n\nRepeated\n\nRepeated\n\n## Follow-up\n\nConfirm Friday."
    source.write_text(text)
    app = MarkdownViewerApp(LaunchOptions(files=[str(source)]))

    def verify(a):
        tab = a.get_active_tab()
        _wait_for(lambda: not tab.webview.is_loading() and tab.active_heading_slug, "No preview")
        original = _js(tab, "document.querySelector('.markdown-container').innerHTML")
        tab.review_session.add("Pilot", "Repeated", "Ambiguous")
        second = tab.review_session.add("Pilot", "new index", "Private feedback")
        tab.review_session.add("Pilot", "old title", "Missing")
        final = tab.review_session.add("Follow-up", "Confirm Friday", "Ready?")
        tab._notify_state_changed()
        _markers(tab, "2,4")
        assert _js(tab, "document.querySelector('.markdown-container').innerHTML") == original
        assert _js(tab, "document.body.innerHTML.includes('Private feedback')") == "false"
        assert _js(tab, """Array.from(document.querySelectorAll('.mdv-review-marker')).every(el=>
            el.getBoundingClientRect().right <= document.documentElement.clientWidth)""") == "true"
        a.action_toggle_sidebar()
        assert not a.sidebar.get_visible()
        _js(tab, "document.querySelector('.mdv-review-marker').click()")
        _wait_for(lambda: a.sidebar.get_visible() and a.sidebar.get_active_tab() == "comments",
                  "Click did not open Comments")
        panel = a.sidebar._comments_list
        assert panel.get_selected_row().comment_item is second
        a.set_theme("monokai")
        _markers(tab, "2,4")
        a._on_sidebar_toggle_resolved(second)
        _markers(tab, "4")
        tab.scroll_to_comment(final)
        _wait_for(lambda: _js(tab, "document.querySelector('.mdv-review-marker.active')?.dataset.number") == "4",
                  "Target passage did not highlight")
        assert tab.view_mode == "preview" and tab.cursor_line == 11
        assert tab.get_text() == text and not tab.dirty
        a._on_sidebar_toggle_resolved(second)
        _markers(tab, "2,4")
        tab.set_view_mode("split")
        _pump_events()
        tab.source_buffer.insert(tab.source_buffer.get_end_iter(), "\n\nConfirm Friday.")
        _markers(tab, "2")
        tab.source_buffer.insert(tab.source_buffer.get_end_iter(), "\n\nnew index")
        _markers(tab, "")
        assert source.read_text() == text

    _run_app_scenario(app, verify)
