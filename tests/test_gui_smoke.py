"""Real GTK3 + WebKit2 GUI smoke and regression tests for Markveil."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable
from uuid import uuid4

import pytest

from mdviewer.themes import THEME_ORDER

try:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    for _gtksource_ver in ("300", "3.0", "4"):
        try:
            gi.require_version("GtkSource", _gtksource_ver)
            break
        except ValueError:
            continue
    else:
        gi.require_version("GtkSource", "3.0")
    from gi.repository import Gdk, Gio, GLib, Gtk

    _GTK_AVAILABLE = bool(Gtk.init_check([])[0])
except Exception:  # pragma: no cover
    _GTK_AVAILABLE = False

pytestmark = pytest.mark.skipif(
    not _GTK_AVAILABLE,
    reason="GTK3 display unavailable (Gtk.init_check failed)",
)


def _pump_events(duration_s: float = 0.12) -> None:
    """Drain pending GLib/GTK main-loop events for duration_s seconds."""
    ctx = GLib.MainContext.default()
    deadline = time.monotonic() + duration_s
    while time.monotonic() < deadline:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.015)
    while ctx.pending():
        ctx.iteration(False)


def _run_app_scenario(app, scenario: Callable[[object], None]) -> None:
    """Run MarkdownViewerApp through its real app.run() lifecycle and execute scenario."""
    errors: list[BaseException] = []
    orig_excepthook = sys.excepthook

    def _capture_hook(exc_type, exc_value, exc_tb) -> None:
        errors.append(exc_value)
        orig_excepthook(exc_type, exc_value, exc_tb)

    def _runner() -> bool:
        try:
            _pump_events(0.25)
            scenario(app)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            try:
                for tab in list(app.get_all_tabs()):
                    tab.cleanup()
                if app.window is not None:
                    app.window.destroy()
            finally:
                app.quit()
        return False

    def _on_activate(_app) -> None:
        GLib.idle_add(_runner)

    app.connect_after("activate", _on_activate)
    sys.excepthook = _capture_hook
    try:
        app.run(["md-viewer"])
    finally:
        sys.excepthook = orig_excepthook

    if errors:
        raise errors[0]


def _widgets(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from _widgets(child)


def _relative_luminance(r: float, g: float, b: float) -> float:
    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _blend_rgba(fg: Gdk.RGBA, bg: tuple[float, float, float]) -> tuple[float, float, float]:
    a = max(0.0, min(1.0, float(fg.alpha)))
    return (
        fg.red * a + bg[0] * (1.0 - a),
        fg.green * a + bg[1] * (1.0 - a),
        fg.blue * a + bg[2] * (1.0 - a),
    )


def _contrast_ratio(
    fg_rgb: tuple[float, float, float], bg_rgb: tuple[float, float, float]
) -> float:
    l1 = _relative_luminance(*fg_rgb)
    l2 = _relative_luminance(*bg_rgb)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    cleaned = hex_color.lstrip("#")
    return (
        int(cleaned[0:2], 16) / 255.0,
        int(cleaned[2:4], 16) / 255.0,
        int(cleaned[4:6], 16) / 255.0,
    )


def _sample_markdown() -> str:
    return """\
---
title: Smoke Studio Document
tags: [gtk3, webkit2, watch-mode]
---

# Smoke Studio

Introductory paragraph for **Markveil** verification.

## Task & Table

| Feature | Status |
| --- | --- |
| Multi-tab | Ready |
| Watch Mode | Active |

- [ ] First unchecked task
- [x] Completed task

## Math & Diagrams

Inline math $E = mc^2$ and block math:

$$
\\int_0^1 x\\,dx = \\frac{1}{2}
$$

```mermaid
graph LR
    A[Agent] --> B[Watch Mode]
    B --> C[Live Preview]
```

## Security Fence

```html
<script>alert("xss-in-code-fence")</script>
```
"""


def test_gui_studio_full_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify window, rendering, themes, modes, search, sidebar, watch reload, diff, and clean quit."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    doc = tmp_path / "studio_smoke.md"
    doc.write_text(_sample_markdown(), encoding="utf-8")

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.tab import DocumentTab

    opts = LaunchOptions(files=[str(doc)], watch=True)
    app = MarkdownViewerApp(launch_options=opts)

    def _verify(a: MarkdownViewerApp) -> None:
        assert a.window is not None
        assert a.notebook is not None
        assert a._content_stack.get_visible_child_name() == "tabs"
        assert a.notebook.get_n_pages() == 1
        assert not a.notebook.get_show_tabs()

        tab = a.get_active_tab()
        assert isinstance(tab, DocumentTab)
        assert tab.current_file == str(doc.resolve())
        assert tab.watch_enabled is True
        assert tab.dirty is False
        # P1-2: Opening a tab must render exactly once (not 3x!)
        assert tab.render_count == 1

        # Verify extracted headings & safe code fence rendering
        heading_texts = [h.text for h in tab.headings]
        assert heading_texts == [
            "Smoke Studio",
            "Task & Table",
            "Math & Diagrams",
            "Security Fence",
        ]
        assert tab.last_render_result is not None
        rendered_html = tab.last_render_result.html
        assert '<script>alert("xss-in-code-fence")</script>' not in rendered_html
        assert "xss-in-code-fence" in rendered_html

        # Theme switching across all curated themes
        for theme_id in THEME_ORDER:
            a.set_theme(theme_id)
            _pump_events(0.06)
            assert a.resolved_theme == theme_id
            assert tab.theme_id == theme_id

        # View mode switching: preview -> split -> edit -> preview
        for mode in ("split", "edit", "preview"):
            a._mode_selector.set_active_id(mode)
            _pump_events(0.06)
            assert tab.view_mode == mode

        # Search bar open, query, and close
        tab.open_search(replace=False)
        _pump_events(0.05)
        assert tab.is_search_open() is True
        tab._search_entry.set_text("Watch Mode")
        _pump_events(0.06)
        tab.close_search()
        _pump_events(0.05)
        assert tab.is_search_open() is False

        # Sidebar toggle & tab cycling (all 4 tabs including Agentic Env)
        assert a.sidebar is not None
        a.action_toggle_sidebar()
        _pump_events(0.05)
        for stab in ("outline", "context", "comments", "env"):
            a.sidebar.set_active_tab(stab)
            _pump_events(0.04)
            assert a.sidebar.get_active_tab() == stab
        assert tab.context_report is not None
        assert tab.context_report.words > 20
        assert tab.context_report.est_tokens > 20

        # Watch Mode reload on external disk modification
        initial_rev = tab.revision_count
        updated_text = (
            _sample_markdown()
            + "\n## Live Agent Update\n\nAppended cleanly by agent.\n"
        )
        doc.write_text(updated_text, encoding="utf-8")

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and tab.revision_count <= initial_rev:
            _pump_events(0.08)

        assert tab.revision_count >= initial_rev + 1
        assert "Live Agent Update" in tab.get_text()
        assert tab.dirty is False

        # Visual Diff overlay & return to document
        tab.show_last_revision_diff(mode="unified")
        _pump_events(0.06)
        assert tab.diff_active is True
        assert not a._mode_selector.get_visible()
        tab._diff_split_btn.set_active(True)
        assert tab._diff_mode == "split"
        render_count = tab.render_count
        tab.hide_diff_overlay()
        _pump_events(0.06)
        assert tab.diff_active is False
        assert tab.render_count == render_count + 1
        assert a._mode_selector.get_visible()

        # Resuming with a queued disk change must surface a conflict if the editor is dirty.
        tab._watch_pause_btn.clicked()
        assert tab.watch_paused
        tab.source_buffer.insert_at_cursor("Unsaved draft")
        draft = tab.get_text()
        doc.write_text(updated_text + "\nAnother disk update.\n", encoding="utf-8")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not tab.pending_updates:
            _pump_events(0.08)
        assert tab.pending_updates > 0
        tab._watch_pause_btn.clicked()
        assert not tab.watch_paused
        assert tab._conflict_infobar.get_visible()
        assert tab.dirty and tab.get_text() == draft

    _run_app_scenario(app, _verify)


def test_mode_switch_reuses_only_a_current_preview(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "guide.md"
    path.write_text("# Guide\n")
    app = MarkdownViewerApp(launch_options=LaunchOptions(files=[str(path)]))

    def verify(a):
        tab = a.get_active_tab()
        tab.set_view_mode("edit")
        tab.set_view_mode("split")
        tab.set_view_mode("preview")
        assert tab.render_count == 1

        tab.set_view_mode("split")
        tab.source_buffer.insert_at_cursor("New text\n\n")
        tab.set_view_mode("preview")
        tab.set_view_mode("split")
        _pump_events(0.4)
        assert tab.render_count == 2
        assert "New text" in tab.last_render_result.html

        tab.set_view_mode("edit")
        assert tab.save(str(tmp_path / "guide.txt"))
        tab.set_view_mode("preview")
        assert tab.get_file_kind() == "text"

        tab.set_view_mode("edit")
        tab.set_view_mode("preview")
        assert tab.render_count == 3

    _run_app_scenario(app, verify)


def test_changing_palette_preserves_reading_state_and_diff_snapshot(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.diff_engine import diff_texts

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "guide.md"
    path.write_text("---\nowner: Mira\n---\n# Pilot\n\nRead this first.\n\n"
                    "![blocked](https://example.org/img)\n\n" + "Next paragraph.\n\n" * 90)

    def verify(a):
        tab = a.get_active_tab()

        def evaluate(script):
            result = []
            tab._eval_js(script, result.append)
            _wait_for(lambda: bool(result), "No response from WebKit")
            return result[0]

        def wait_for_page(selector):
            _wait_for(lambda: not tab.webview.is_loading()
                      and evaluate(f"!!document.querySelector('{selector}')") == "true", selector)

        wait_for_page("details.front-matter-card")
        original = tab.last_render_result
        count = tab.render_count
        assert evaluate("""(() => {
            document.querySelector('details').open = true;
            window.saved = document.querySelector('p');
            const range = document.createRange();
            range.selectNodeContents(window.saved);
            window.getSelection().removeAllRanges();
            window.getSelection().addRange(range);
            window.scrollTo(0, 450);
            return window.getSelection().toString();
        })()""") == "Read this first."
        _pump_events()
        for theme in ("tokyo-night", "rose-pine", "folio"):
            a.set_theme(theme)
            _wait_for(lambda: evaluate("document.documentElement.dataset.theme") == theme, theme)
            assert evaluate("document.querySelector('details').open") == "true"
            assert evaluate("window.saved === document.querySelector('p')") == "true"
            assert evaluate("window.getSelection().toString()") == "Read this first."
            assert evaluate("window.scrollY") == "450"
            assert tab.render_count == count
            result = tab.last_render_result
            assert f'data-theme="{theme}"' in result.html
            assert result.body_markup == original.body_markup
            assert result.blocked_remote_images == 1 and result.nonce == original.nonce
            assert f"'nonce-{result.nonce}'" in result.html

        tab.set_view_mode("edit")
        tab.source_buffer.insert_at_cursor("Draft edit.\n\n")
        a.set_theme("kanagawa")
        _pump_events(.25)
        assert tab.render_count == count and tab.dirty
        tab.set_view_mode("split")
        _wait_for(lambda: evaluate("document.body.innerText.includes('Draft edit.')") == "true",
                  "The edited buffer did not reach the preview")
        assert evaluate("document.documentElement.dataset.theme") == "kanagawa"

        calls = []

        def compare(mode):
            calls.append(mode)
            return diff_texts("First", "Second", mode=mode)

        tab.show_diff_report(compare("split"), mode="split", regenerate_fn=compare)
        wait_for_page(".diff-split ins.diff-word")
        a.set_theme("nord")
        _wait_for(lambda: evaluate("document.documentElement.dataset.theme") == "nord", "Nord diff")
        assert evaluate("document.querySelector('.diff-split ins.diff-word')?.textContent === 'Second'") == "true"
        assert calls == ["split"] and tab.diff_active and tab._diff_mode == "split"
        tab.hide_diff_overlay()
        wait_for_page("#pilot")
        assert evaluate("document.documentElement.dataset.theme") == "nord"

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(path)], theme="folio")), verify)


def test_live_paragraph_edit_and_structural_fallback(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "guide.md"
    path.write_text("# Guide\n\nInitial paragraph.\n")
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))

    def verify(a):
        tab = a.get_active_tab()

        def evaluate(script):
            result = []
            tab._eval_js(script, result.append)
            _wait_for(lambda: bool(result), "WebKit did not answer")
            return result[0]

        _wait_for(lambda: evaluate("!!window.__mdv") == "true", "Preview did not open")
        assert evaluate("!!(window.savedHeading = document.querySelector('#guide'))") == "true"
        tab.set_view_mode("split")
        tab.source_buffer.insert(tab.source_buffer.get_iter_at_line(2), "Edited **twice**. ")
        tab.source_buffer.insert(tab.source_buffer.get_iter_at_line(2), "Again. ")
        # A palette change during a pending edit must preserve both operations.
        a.set_theme("tokyo-night")
        _wait_for(lambda: evaluate("document.querySelector('p strong')?.textContent") == "twice",
                  "Formatted paragraph edit did not reach the DOM")
        assert evaluate("document.documentElement.dataset.theme") == "tokyo-night"
        assert evaluate("window.savedHeading === document.querySelector('#guide')") == "true"
        assert evaluate("document.querySelector('p').textContent") == "Again. Edited twice. Initial paragraph."
        assert tab.context_report.words == len(tab.get_text().split())

        tab.source_buffer.insert(tab.source_buffer.get_end_iter(), "\n## Second\n\n![remote](https://example.org/a)")
        _wait_for(lambda: evaluate("!!document.querySelector('#second .heading-anchor')") == "true",
                  "New heading did not get its anchor")
        assert tab.last_render_result.blocked_remote_images == 1
        assert evaluate("document.querySelector('.blocked-remote-img').hasAttribute('src')") == "false"
        assert tab.headings[-1].line == 5

        links, headings = [], []
        sidebar = a.sidebar
        monkeypatch.setattr("mdviewer.sidebar.write_clipboard_text", lambda ref: links.append(ref) or True)
        monkeypatch.setattr(sidebar, "_on_heading_clicked", headings.append)
        row = Gtk.TreePath.new_from_indices([1])
        sidebar._outline_list.row_activated(row, sidebar._outline_list.get_column(0))
        sidebar._outline_list.row_activated(row, sidebar._copy_column)
        assert headings == [tab.headings[-1]]
        assert links == ["guide.md#second"]

    _run_app_scenario(app, verify)


def test_split_typing_coalesces_updates_and_preserves_document_state(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    path = tmp_path / "notes.md"
    path.write_text("# Start\n\nOriginal.\n\n## End\n\nFinish.")
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))

    def verify(a):
        tab = a.get_active_tab()
        _wait_for(lambda: tab.active_heading_slug == "start", "initial preview did not load")
        tab.set_view_mode("split")
        sidebar = a.sidebar
        sidebar.set_active_tab("context")
        _wait_for(lambda: sidebar._shown_report is not None, "missing initial context report")

        syncs = []
        sync = a._sync_ui_for_active_tab

        def track_sync():
            syncs.append(True)
            sync()

        monkeypatch.setattr(a, "_sync_ui_for_active_tab", track_sync)
        before = tab.render_count
        for prefix in ("Now ", "Two ", "One "):
            tab.source_buffer.insert(tab.source_buffer.get_iter_at_line(2), prefix)
        _wait_for(lambda: tab.render_count > before, "live update stalled")
        assert tab.render_count == before + 1
        assert tab.dirty and "unsaved" in a.window.get_title()
        assert "One Two Now Original." in tab.last_render_result.body_markup

        tab.source_buffer.insert(tab.source_buffer.get_iter_at_line(2), "Extra line.\n")
        _wait_for(lambda: sidebar._shown_headings[-1].line == 6, "outline positions are stale")
        _wait_for(lambda: sidebar._shown_report.words == len(tab.get_text().split()),
                  "context did not catch up with split edits")
        assert len(syncs) == 1  # Clean to dirty is the only change to the window controls.
        assert tab._reading_words is None
        tab.set_view_mode("preview")
        assert tab.reading_words == len(tab.get_text().split())
        assert a._reading_stats.get_text().startswith(f"{tab.reading_words} words")
        assert tab.render_count == before + 2

    _run_app_scenario(app, verify)


def test_gui_multi_tab_and_readonly_quick_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify multi-tab notebook visibility, readonly enforcement, Save As sync, and quick mode."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    file_a = tmp_path / "a.md"
    file_b = tmp_path / "b.md"
    file_a.write_text("# Doc A\n\nAlpha content.\n", encoding="utf-8")
    file_b.write_text("# Doc B\n\nBeta content.\n", encoding="utf-8")

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    opts = LaunchOptions(files=[str(file_a)], quick=True, readonly=True)
    app = MarkdownViewerApp(launch_options=opts)

    def _verify(a: MarkdownViewerApp) -> None:
        assert a.notebook is not None
        assert a.notebook.get_n_pages() == 1
        assert not a.notebook.get_show_tabs()
        assert a.quick_mode is True
        assert a._menu_save_as.get_sensitive() is False
        assert a._agent_btn.get_sensitive() is False

        tab_a = a.get_active_tab()
        assert tab_a is not None
        assert tab_a.readonly is True
        assert a._location.get_text() == "a.md (read-only)"
        assert tab_a.render_count == 1
        tab_a.set_view_mode("edit")
        assert tab_a.view_mode == "preview"

        # Opening second tab reveals tab bar
        tab_b = a.open_file(str(file_b), readonly=True)
        _pump_events(0.1)
        assert tab_b is not None
        assert tab_b.render_count == 1
        assert a.notebook.get_n_pages() == 2
        assert a.notebook.get_show_tabs() is True

        # Closing second tab hides tab bar again
        assert a.close_tab(tab_b, force=True) is True
        _pump_events(0.08)
        assert a.notebook.get_n_pages() == 1
        assert a.notebook.get_show_tabs() is False

    _run_app_scenario(app, _verify)


def test_closing_document_releases_preview_and_still_allows_reopen(tmp_path):
    import gc
    import weakref

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    path = tmp_path / "plan.md"
    path.write_text("# Pilot plan\n\nCheck the timeline.")

    def verify(studio):
        _wait_for(lambda: not studio.get_active_tab().webview.is_loading(), "initial preview did not finish")
        tab = studio.get_active_tab()
        closed = weakref.ref(tab)
        preview = weakref.ref(tab.webview)
        assert studio.close_tab(tab)
        del tab

        def released():
            gc.collect()
            return closed() is None and preview() is None

        _wait_for(released, "a closed document still owns the preview")
        studio.action_reopen_tab()
        restored = studio.get_active_tab()
        assert restored.current_file == str(path)
        assert restored.get_text() == path.read_text()
        _wait_for(lambda: restored.webview.get_mapped() and not restored.webview.is_loading(),
                  "reopened preview did not finish")

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(path)])), verify)


def test_hot_exit_restores_open_tabs_and_unsaved_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    state_dir = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state_dir))
    state_dir.touch()  # Make the first snapshot write fail.

    edited = tmp_path / "edited.md"
    clean = tmp_path / "clean.md"
    missing = tmp_path / "missing.md"
    inaccessible = tmp_path / "inaccessible.md"
    for path in (edited, clean, missing, inaccessible):
        path.write_text("# Original\n", encoding="utf-8")

    def edit_and_quit(app: MarkdownViewerApp) -> None:
        def reject_prompt(*_args, **_kwargs):
            pytest.fail("Quitting prompted to save an individual tab")

        monkeypatch.setattr(app, "_confirm_leave_tab", reject_prompt)
        edited_tab = app.get_active_tab()
        edited_tab.source_buffer.set_text("# Edited draft\n")
        edited_tab.review_session.add("Edited draft", "", "Check this.", line=1)
        app.open_file(str(clean), readonly=True)
        lost_tab = app.open_file(str(missing))
        lost_tab.source_buffer.set_text("")
        inaccessible_tab = app.open_file(str(inaccessible))
        inaccessible_tab.source_buffer.set_text("# Recovered draft\n")
        app.action_new_tab()
        untitled = app.get_active_tab()
        untitled.source_buffer.set_text("# Untitled draft\n")
        app.notebook.reorder_child(untitled, 1)
        app.notebook.set_current_page(0)

        app.window.close()
        _pump_events()
        assert app.get_windows() == [app.window]
        assert edited_tab.dirty and edited_tab.get_text() == "# Edited draft\n"
        assert "Could not save the session" in app._toast_lbl.get_text()

        state_dir.unlink()
        shortcut = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        shortcut.keyval = Gdk.KEY_q
        shortcut.state = Gdk.ModifierType.CONTROL_MASK
        assert app._on_key_press(app.window, shortcut)
        _pump_events()
        assert not app.get_windows()

    _run_app_scenario(
        MarkdownViewerApp(LaunchOptions(files=[str(edited)], mode="split", watch=True)),
        edit_and_quit,
    )
    assert edited.read_text(encoding="utf-8") == "# Original\n"
    edited.write_text("# Changed on disk\n", encoding="utf-8")
    clean.write_text("# Fresh disk content\n", encoding="utf-8")
    missing.unlink()

    original_stat = os.stat

    def stat_with_inaccessible_file(path, *args, **kwargs):
        if path in (inaccessible, str(inaccessible)):
            raise PermissionError("File is inaccessible")
        return original_stat(path, *args, **kwargs)

    def verify_and_close(app: MarkdownViewerApp) -> None:
        draft, untitled, reader, recovered, inaccessible_draft = app.get_all_tabs()
        assert app.get_active_tab() is draft
        assert draft.current_file == str(edited)
        assert draft.get_text() == "# Edited draft\n"
        assert draft.dirty and draft.source_buffer.get_modified()
        assert draft.view_mode == "split" and draft.watch_enabled
        assert draft._conflict_infobar.get_visible()
        assert draft.has_unexported_comments()
        [comment] = draft.review_session.list()
        assert (comment.feedback, comment.line) == ("Check this.", 1)

        assert untitled.current_file is None and untitled.dirty
        assert untitled.get_text() == "# Untitled draft\n"
        assert reader.current_file == str(clean) and reader.readonly and not reader.dirty
        assert reader.get_text() == "# Fresh disk content\n"
        assert recovered.current_file is None and recovered.dirty
        assert recovered.display_name == missing.name and recovered.get_text() == ""
        assert inaccessible_draft.current_file is None and inaccessible_draft.dirty
        assert inaccessible_draft.get_text() == "# Recovered draft\n"

        prompts = []

        def cancel_close(tab, *, closing):
            assert closing
            prompts.append(tab)
            return False

        monkeypatch.setattr(app, "_confirm_leave_tab", cancel_close)
        assert not app.close_tab(untitled)
        assert prompts == [untitled]
        for tab in app.get_all_tabs():
            assert app.close_tab(tab, force=True)
        app.window.close()
        _pump_events()
        assert not app.get_windows()

    with monkeypatch.context() as inaccessible_file:
        inaccessible_file.setattr(os, "stat", stat_with_inaccessible_file)
        _run_app_scenario(MarkdownViewerApp(), verify_and_close)

    def verify_empty(app: MarkdownViewerApp) -> None:
        assert app.get_all_tabs() == []
        assert app._content_stack.get_visible_child_name() == "welcome"

    _run_app_scenario(MarkdownViewerApp(), verify_empty)


def test_folio_document_navigation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    source = tmp_path / "notes.md"
    source.write_text("# Field notes", encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(source)]))

    def verify(a: MarkdownViewerApp) -> None:
        first = a.get_active_tab()
        assert a.welcome_view is None  # Direct launches skip the hidden library.
        assert a.resolved_theme == "folio"
        assert first.render_count == 1
        assert first.view_mode == "preview"
        assert first.source_buffer.get_style_scheme().get_id() == "markveil-folio"
        assert a._menu_save_as.get_sensitive() is True

        a.action_new_tab()
        draft = a.get_active_tab()
        assert draft is not None
        assert draft.view_mode == "edit"
        assert draft.get_text() == ""
        assert draft._source_scrolled.get_visible()
        assert not draft._preview_scrolled.get_visible()
        assert a.window.get_focus() is draft.source_view
        assert draft.render_count == 1
        rail = a.sidebar.documents
        assert rail.get_selected_row().document is draft
        assert not a.notebook.get_show_tabs()
        draft.source_buffer.insert_at_cursor(" changed")
        assert draft.dirty
        assert all(dot.get_visible() for _, dot in a._tab_labels[draft])

        rail.emit("row-activated", rail.get_row_at_index(0))
        assert a.get_active_tab() is first
        assert rail.get_selected_row().document is first
        assert a._location.get_tooltip_text() == str(source)
        a.action_toggle_sidebar()
        assert a.notebook.get_show_tabs()
        a.notebook.reorder_child(draft, 0)
        a.action_toggle_sidebar()
        assert rail.get_row_at_index(0).document is draft
        assert rail.get_selected_row().document is first

        a.close_tab(first, force=True)
        assert rail.get_selected_row().document is draft
        assert a._location.get_tooltip_text() is None
        a.close_tab(draft, force=True)
        assert a._content_stack.get_visible_child_name() == "welcome"
        assert a.welcome_view._recent_list.get_row_at_index(0).file_path == str(source)
        assert not a.sidebar.get_visible()
        assert not a._statusbar.get_visible()

    _run_app_scenario(app, verify)


def test_new_document_without_sidebar(tmp_path):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    source = tmp_path / "commands.md"
    source.write_text("# Commands", encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(source)]))
    app.config.sidebar_visible = False
    app.config.window_width = 1200

    def verify(a):
        add = a.notebook.get_action_widget(Gtk.PackType.END)
        assert add is not None
        assert not add.get_mapped() and a._new_btn.get_mapped()
        a._new_btn.clicked()
        _pump_events()
        assert add.get_mapped() and not a._new_btn.get_mapped()
        assert add.get_accessible().get_name() == "New document"
        assert a.notebook.get_n_pages() == 2
        assert not a.sidebar.get_visible()
        a.action_toggle_sidebar()
        _pump_events()
        assert a.sidebar.get_mapped() and not add.get_mapped() and not a._new_btn.get_mapped()

        a.window.resize(400, 640)
        _wait_for(add.get_mapped, "New document missing from compact tabs")
        add.grab_focus()
        assert a.window.get_focus() is add
        add.clicked()
        _pump_events()
        assert a.notebook.get_n_pages() == 3
        assert not a.sidebar.get_visible() and add.get_mapped()
        draft = a.get_active_tab()
        assert draft.view_mode == "edit" and draft.get_text() == ""
        assert a.window.get_focus() is draft.source_view

    _run_app_scenario(app, verify)


def test_editor_preserves_command_spacing():
    from mdviewer.app import MarkdownViewerApp

    def verify(a):
        tab = a.open_text_tab(text="python3 ", mode="edit")
        buf = tab.source_buffer
        buf.place_cursor(buf.get_end_iter())
        for char in "--file test.txt":
            buf.insert_at_cursor(char)
        _pump_events()
        assert tab.get_text() == "python3 --file test.txt"

        # A ligature can swallow a column without changing the underlying text.
        def width(offset):
            return tab.source_view.get_iter_location(buf.get_iter_at_offset(offset)).width

        assert width(0) > 0
        assert all(width(i) == width(0) for i in range(len(tab.get_text())))
        extra = "\nπ -> value != 0"
        buf.begin_user_action()
        buf.insert_at_cursor(extra)
        buf.end_user_action()
        buf.undo()
        assert tab.get_text() == "python3 --file test.txt"
        buf.redo()
        _pump_events()
        assert tab.get_text() == "python3 --file test.txt" + extra
        for operator in ("->", "!="):
            start = tab.get_text().index(operator)
            assert width(start) == width(start + 1) == width(0)

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_sidebar_moves_tabs_without_opening_the_dragged_draft(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mdviewer.app import MarkdownViewerApp

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))

    def verify(a):
        for name in ("First", "Second", "Third"):
            a.open_text_tab(text=name, display_name=f"{name}.md", mode="edit")
        _pump_events(.2)
        first, second, third = a.get_all_tabs()
        first.source_buffer.insert_at_cursor("Change ")
        rail = a.sidebar.documents
        source, target = rail.get_row_at_index(0), rail.get_row_at_index(2)
        finishes = []
        monkeypatch.setattr(Gtk, "drag_get_source_widget", lambda ctx: source.get_child() if ctx else None)
        monkeypatch.setattr(Gtk, "drag_finish", lambda *args: finishes.append(args))
        assert not target._drop(target, None, 0, 0, 42)  # Keep external file drops on the window.
        assert target._drop(target, "move", 0, target.get_allocated_height() - 1, 43)
        assert finishes == [("move", True, False, 43)]
        assert a.get_all_tabs() == [second, third, first]
        assert rail.get_row_at_index(2) is source
        source.grab_focus()
        up = SimpleNamespace(state=Gdk.ModifierType.MOD1_MASK, keyval=Gdk.KEY_Up)
        assert source._key(source, up)
        assert a.get_all_tabs() == [second, first, third]
        assert a.get_active_tab() is third and rail.get_selected_row().document is third
        assert source._key(source, up) and source._key(source, up)
        assert a.get_all_tabs() == [first, second, third]
        assert first.dirty and "Change " in first.get_text()

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_home_keeps_open_tabs_focus_and_drafts(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    doc = tmp_path / "pilot.md"
    doc.write_text("# Pilot\n\nOpening section.")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)], mode="edit"))

    def verify(a):
        def key(keyval, state=0):
            assert a._on_key_press(a.window, SimpleNamespace(keyval=keyval, state=state))
            _pump_events()

        first = a.get_active_tab()
        a.action_new_tab()
        draft = a.get_active_tab()
        draft.source_buffer.insert_at_cursor("Unfinished")
        _pump_events()
        key(Gdk.KEY_Home, Gdk.ModifierType.MOD1_MASK)
        assert a.welcome_view.get_mapped() and not a.notebook.get_mapped()
        assert a.get_all_tabs() == [first, draft] and a._return_button.get_mapped()
        assert a._menu_home.get_visible() and not a._tool_actions.get_mapped()
        a.set_theme("nord")
        assert a.welcome_view.horizon.theme_id == "nord"
        key(Gdk.KEY_Escape)
        assert a.get_active_tab() is draft and draft.get_mapped()
        assert a.window.get_focus() is draft.source_view
        assert draft.get_text() == "Unfinished" and draft.dirty
        a._workspace_tabs._buttons["home"].clicked()
        _pump_events()
        assert a.welcome_view.get_mapped()
        # Opening a recent file activates the existing tab.
        assert a.open_file(str(doc)) is first
        assert a.get_active_tab() is first and a.get_all_tabs() == [first, draft]
        assert a.notebook.get_mapped()
        key(Gdk.KEY_Home, Gdk.ModifierType.MOD1_MASK)
        a.window.resize(345, 610)
        _pump_events()
        assert not a._rail.get_visible() and a._return_button.get_mapped()
        a._return_button.clicked()
        _pump_events()
        assert a._workspace == "documents"
        assert a.get_active_tab() is first and a.notebook.get_mapped()
        assert draft.dirty

    _run_app_scenario(app, verify)


def test_launcher_resizes_and_reopens_recent_files(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    app = MarkdownViewerApp()

    def verify(a):
        launcher = a.welcome_view
        assert all(hint.get_mapped() for hint in launcher._shortcut_hints)
        a.window.resize(400, 580)
        _pump_events()
        assert a.window.get_size()[0] <= 400
        assert not any(hint.get_visible() for hint in launcher._shortcut_hints)
        actions = {"Open file…", "New document", "Open clipboard", "Resume work…", "Find Notes", "Inbox"}
        assert actions <= {label.get_text() for label in _widgets(launcher)
                           if isinstance(label, Gtk.Label) and label.get_mapped()
                           and not label.get_layout().is_ellipsized()}
        a.window.resize(980, 650)
        _pump_events()
        assert all(hint.get_mapped() for hint in launcher._shortcut_hints)
        # A transient size below the persistence threshold must still update
        # the layout in both directions.
        a.window.resize(380, 580)
        _pump_events()
        assert not any(hint.get_visible() for hint in launcher._shortcut_hints)
        a.window.resize(980, 650)
        _pump_events()
        assert all(hint.get_mapped() for hint in launcher._shortcut_hints)
        path = tmp_path / "station.md"
        path.write_text("# Station\n")
        tab = a.open_file(str(path))
        assert not launcher._recent_list.get_children()
        a.close_tab(tab, force=True)
        row = launcher._recent_list.get_row_at_index(0)
        launcher._recent_list.emit("row-activated", row)
        assert a.get_active_tab().current_file == str(path)

    _run_app_scenario(app, verify)


@pytest.mark.parametrize("custom_css", ["", "#stop-50 { display: none }"])
def test_preview_scroll_only_updates_outline(tmp_path, monkeypatch, custom_css):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    source = tmp_path / "walk.md"
    source.write_text(
        "# Walk\n\n" + "One step.\n\n" * 5
        + "".join(f"## Stop {i}\n\nOne step.\n\n" for i in range(100))
        + "## Bridge\n\n" + "More.\n\n" * 50
    )
    app = MarkdownViewerApp(LaunchOptions(files=[str(source)]))
    app.custom_css = custom_css

    def verify(a):
        tab = a.get_active_tab()
        _wait_for(lambda: tab.active_heading_slug == "walk", "first heading never became active")
        changes = []
        monkeypatch.setattr(a, "_sync_ui_for_active_tab", lambda: changes.append(True))
        tab._eval_js("document.querySelector('#bridge').scrollIntoView()")
        _wait_for(lambda: tab.active_heading_slug == "bridge", "scroll did not reach Bridge")
        model, selected = a.sidebar._outline_list.get_selection().get_selected()
        assert model.get_value(selected, 0) == "Bridge"
        tree = a.sidebar._outline_list
        visible = tree.get_visible_range
        _wait_for(lambda: visible() and visible()[1].compare(model.get_path(selected)) >= 0,
                  "Active outline row stayed below the viewport")
        tab._eval_js("document.querySelector('#stop-4').scrollIntoView()")
        _wait_for(lambda: tab.active_heading_slug == "stop-4", "upward scroll missed Stop 4")
        _, selected = tree.get_selection().get_selected()
        _wait_for(lambda: visible() and visible()[0].compare(model.get_path(selected)) <= 0,
                  "Active outline row stayed above the viewport")
        copied = []
        monkeypatch.setattr("mdviewer.tab.write_clipboard_text", lambda ref: copied.append(ref) or True)
        tab._eval_js("document.querySelector('#stop-4 .heading-anchor').click()")
        _wait_for(lambda: copied, "heading button did not copy a link")
        assert copied == ["walk.md#stop-4"]
        assert not changes
        assert tab.render_count == 1

    _run_app_scenario(app, verify)


def test_watch_and_search_fit_in_a_narrow_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    source = tmp_path / ("long-review-document-name-" * 3 + ".md")
    source.write_text("# Review\n\nRelease checklist.", encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(source)], watch=True))
    app.config.window_width = 540
    app.config.window_height = 640

    def verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        assert a.sidebar.get_visible()
        assert a.window.get_size()[0] <= 540

        tab.open_search()
        source.write_text("# Review\n\nNew search target.", encoding="utf-8")
        tab.reload_from_disk()
        tab._search_entry.set_text("search target")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and tab._search_match_label.get_text() != "1":
            _pump_events(0.08)
        assert tab._search_match_label.get_text() == "1"
        assert tab._search_match_label.get_tooltip_text() == "1 match"
        assert a.window.get_size()[0] <= 540
        assert tab._search_entry.get_allocated_width() >= 100
        assert tab._preview_scrolled.get_allocated_width() >= 240
        tab.close_search()
        tab.mark_reviewed()
        tab.show_since_reviewed("split")
        _pump_events(0.08)
        assert a.window.get_size()[0] <= 540
        assert tab._diff_bar.get_visible() and not tab._watch_bar.get_visible()
        assert tab._diff_layout.get_popover() is not None
        assert not a.sidebar._add_comment_btn.get_sensitive()
        tab.hide_diff_overlay()
        assert tab._watch_bar.get_visible() and not tab._diff_bar.get_visible()

    _run_app_scenario(app, verify)


def test_action_feedback_is_visible_without_the_status_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    app = MarkdownViewerApp(LaunchOptions(files=[]))
    app.config.status_bar_visible = False

    def verify(a: MarkdownViewerApp) -> None:
        a.open_file(str(tmp_path / "missing.md"))
        assert a._toast_lbl.get_mapped()
        assert "File not found" in a._toast_lbl.get_text()
        assert not a._zoom_reset_btn.get_mapped()
        GLib.source_remove(a._status_toast_timer)
        a._clear_status_toast()
        assert not a._statusbar.get_mapped()

    _run_app_scenario(app, verify)


@pytest.mark.parametrize("dpi", (96, 144))
def test_application_menu_recent_files_and_disabled_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dpi: int
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    from mdviewer.app import MarkdownViewerApp

    files = [tmp_path / folder / "notes.md" for folder in ("first", "second")]
    for path in files:
        path.parent.mkdir()
        path.write_text(f"# {path.parent.name}", encoding="utf-8")
    app = MarkdownViewerApp()
    app.config.recent_files = [str(path) for path in files]
    actions = {
        "notes": ("Find Notes", "action_find_notes"),
        "clipboard": ("Clipboard history", "action_clipboard_history"),
        "workspace": ("Resume work…", "action_resume_work"),
        "review": ("Message Boards…", "action_boards"),
    }
    calls = []
    for _, method in actions.values():
        monkeypatch.setattr(app, method, lambda name=method: calls.append(name))

    def find_submenu(widget: Gtk.Widget, name: str) -> Gtk.ModelButton | None:
        if isinstance(widget, Gtk.ModelButton) and widget.get_property("menu-name") == name:
            return widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                if button := find_submenu(child, name):
                    return button
        return None

    def verify(a: MarkdownViewerApp) -> None:
        menu = a._menu_popover
        a._menu_btn.set_active(True)
        _pump_events(0.12)
        assert menu.get_property("visible-submenu") == "main"
        assert not a._menu_save_as.get_sensitive()
        assert not a._menu_copy_path.get_sensitive()
        assert not a._menu_recent_box.get_mapped()
        assert a._menu_btn.get_tooltip_text() is None

        def assert_title_fits(button: Gtk.Button) -> None:
            title_box = button.get_child().get_children()[0]
            title = title_box.get_children()[0]
            layout = title.get_layout()
            assert title.get_mapped()
            assert not layout.is_ellipsized(), title.get_text()
            assert layout.get_pixel_size()[0] <= title.get_allocated_width()

        assert_title_fits(a._menu_copy_path)

        for page, (title, method) in actions.items():
            find_submenu(menu, page).clicked()
            _pump_events(0.2)
            assert menu.get_property("visible-submenu") == page
            pane = next(c for c in menu.get_children() if menu.child_get_property(c, "submenu") == page)
            buttons = pane.get_child().get_child().get_children()
            action = next(b for b in buttons if b.get_accessible().get_name() == title)
            assert_title_fits(action)
            action.clicked()
            assert calls.pop() == method
            assert not menu.get_visible()
            a._menu_btn.set_active(True)
            _pump_events(0.2)

        review = find_submenu(menu, "review")
        assert review is not None
        review.clicked()
        _pump_events(0.2)
        assert_title_fits(a._menu_add_comment)
        assert_title_fits(a._agent_btn)
        menu.set_property("visible-submenu", "main")
        _pump_events(0.2)

        recent = find_submenu(menu, "recent")
        assert recent is not None
        recent.clicked()
        _pump_events(0.2)
        assert menu.get_property("visible-submenu") == "recent"
        first, second = a._menu_recent_box.get_children()
        assert first.get_accessible().get_name() == second.get_accessible().get_name() == "notes.md"
        assert first.get_accessible().get_description().endswith("/first")
        assert second.get_accessible().get_description().endswith("/second")
        second.clicked()
        _pump_events(0.2)
        assert a.get_active_tab().current_file == str(files[1])
        assert a.get_active_tab().view_mode == "preview"
        assert not menu.get_visible()
        assert a._menu_btn.get_tooltip_text() == "Application menu"
        assert a._menu_copy_path.get_sensitive()

    settings = Gtk.Settings.get_default()
    previous_dpi = settings.get_property("gtk-xft-dpi")
    settings.set_property("gtk-xft-dpi", dpi * 1024)
    try:
        _run_app_scenario(app, verify)
    finally:
        settings.set_property("gtk-xft-dpi", previous_dpi)


def test_editor_uses_readable_workspace_schemes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.themes import THEMES

    doc = tmp_path / "contrast.md"
    doc.write_text(
        "# Editor contrast\n\nPlain text and a [link](https://example.org).\n", encoding="utf-8"
    )
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)], theme="folio"))

    def style_colors(scheme, name: str):
        tag = Gtk.TextTag()
        scheme.get_style(name).apply(tag)
        return tag.props.foreground_rgba, tag.props.background_rgba

    def verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        tab.set_view_mode("edit")
        for theme_id in THEME_ORDER:
            if a.resolved_theme != theme_id:
                a.set_theme(theme_id)
            scheme = tab.source_buffer.get_style_scheme()
            assert scheme.get_id() == f"markveil-{theme_id}"

            ink, background = style_colors(scheme, "text")
            _, current_line = style_colors(scheme, "current-line")
            link, _ = style_colors(scheme, "markdown:link-text")
            assert background != current_line
            assert _blend_rgba(background, (0, 0, 0)) != _hex_to_rgb(THEMES[theme_id].surface)
            for field in (background, current_line):
                field_rgb = _blend_rgba(field, (0, 0, 0))
                for fg in (ink, link):
                    assert _contrast_ratio(_blend_rgba(fg, field_rgb), field_rgb) >= 4.5

            for style in ("line-numbers", "selection", "search-match"):
                fg, bg = style_colors(scheme, style)
                bg_rgb = _blend_rgba(bg, (0, 0, 0))
                assert _contrast_ratio(_blend_rgba(fg, bg_rgb), bg_rgb) >= 4.5, f"{theme_id}: {style}"

    _run_app_scenario(app, verify)


def test_dark_user_css_override_contrast_all_themes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-1: Hostile dark PRIORITY_USER gtk.css must never create invisible sidebar buttons."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    hostile_css = b"""
    button { background-color: #111827; color: #ffffff; }
    button:disabled, button:disabled label { color: rgba(255, 255, 255, 0.5); }
    button:checked { background-color: #38bdf8; color: #ffffff; }
    row:selected, row:selected label { background-color: #0f172a; color: #ffffff; }
    """
    screen = Gdk.Screen.get_default()
    assert screen is not None
    hostile_provider = Gtk.CssProvider()
    hostile_provider.load_from_data(hostile_css)
    Gtk.StyleContext.add_provider_for_screen(
        screen, hostile_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
    )

    doc = tmp_path / "contrast.md"
    doc.write_text("# Contrast Test\n\nBody text.\n", encoding="utf-8")

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.themes import THEMES

    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)]))

    def _verify(a: MarkdownViewerApp) -> None:
        assert a.sidebar is not None
        a.sidebar.set_active_tab("comments")
        _pump_events(0.08)

        export_btn = a.sidebar._export_review_btn
        copy_btn = a.sidebar._copy_review_btn
        add_btn = a.sidebar._add_comment_btn

        for theme_id in THEME_ORDER:
            a.set_theme(theme_id)
            _pump_events(0.08)
            spec = THEMES[theme_id]
            surface_rgb = _hex_to_rgb(spec.surface)
            bg_rgb = _hex_to_rgb(spec.bg)

            # Disabled state for Export… and Copy (no comments yet)
            assert export_btn.get_sensitive() is False
            assert copy_btn.get_sensitive() is False
            for btn in (export_btn, copy_btn):
                lbl = btn.get_child()
                assert lbl is not None
                fg = lbl.get_style_context().get_color(Gtk.StateFlags.INSENSITIVE)
                fg_rgb = _blend_rgba(fg, surface_rgb)
                ratio = _contrast_ratio(fg_rgb, surface_rgb)
                assert ratio >= 3.0, (
                    f"{theme_id} disabled {btn.get_label()!r} contrast {ratio:.2f} < 3.0"
                )

            # Enabled state for Export… and Copy
            export_btn.set_sensitive(True)
            copy_btn.set_sensitive(True)
            _pump_events(0.04)
            for btn in (export_btn, copy_btn):
                lbl = btn.get_child()
                assert lbl is not None
                fg = lbl.get_style_context().get_color(Gtk.StateFlags.NORMAL)
                fg_rgb = _blend_rgba(fg, bg_rgb)
                ratio = _contrast_ratio(fg_rgb, bg_rgb)
                assert ratio >= 4.5, (
                    f"{theme_id} enabled {btn.get_label()!r} contrast {ratio:.2f} < 4.5"
                )
            export_btn.set_sensitive(False)
            copy_btn.set_sensitive(False)

            # Flat Add icon contrast on the actual sidebar surface
            add_lbl = add_btn.get_child()
            assert add_lbl is not None
            add_fg = add_lbl.get_style_context().get_color(Gtk.StateFlags.NORMAL)
            add_ratio = _contrast_ratio(_blend_rgba(add_fg, surface_rgb), surface_rgb)
            assert add_ratio >= 4.5, (
                f"{theme_id} Add button contrast {add_ratio:.2f} < 4.5"
            )

    try:
        _run_app_scenario(app, _verify)
    finally:
        Gtk.StyleContext.remove_provider_for_screen(screen, hostile_provider)


def test_comments_flow_dialog_validation_and_dirty_nav_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-2 & P0-5: Verify + Add button, CommentEditorDialog validation, and dirty navigate guard."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    doc_a = tmp_path / "doc_a.md"
    doc_b = tmp_path / "doc_b.md"
    doc_a.write_text("# Doc A\n\n## Details\n\nOriginal A.\n", encoding="utf-8")
    doc_b.write_text("# Doc B\n\nTarget B.\n", encoding="utf-8")

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.dialogs import CommentEditorDialog, PreferencesDialog

    app = MarkdownViewerApp(LaunchOptions(files=[str(doc_a)]))

    def _verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        assert tab is not None
        assert a.sidebar is not None

        # Comments sidebar + Add button exists and is enabled for active doc
        a.sidebar.set_active_tab("comments")
        _pump_events(0.05)
        assert a.sidebar._add_comment_btn.get_visible() is True
        assert a.sidebar._add_comment_btn.get_sensitive() is True

        # CommentEditorDialog validation: empty feedback disables Save, non-empty enables it
        dlg = CommentEditorDialog(
            a.window, heading="Details", quote="Original A.", initial_feedback=""
        )
        try:
            assert dlg._save_btn is not None
            assert dlg._save_btn.get_sensitive() is False
            assert dlg._validation_lbl.get_visible() is True
            dlg._heading_entry.set_text("Updated Details")
            dlg._textview.get_buffer().set_text("Clarify edge case.")
            _pump_events(0.04)
            assert dlg._save_btn.get_sensitive() is True
            assert dlg._validation_lbl.get_visible() is False
            assert dlg.get_heading() == "Updated Details"
            assert dlg.get_quote() == "Original A."
            assert dlg.get_feedback() == "Clarify edge case."
        finally:
            dlg.destroy()

        # PreferencesDialog includes preferred_agent
        prefs = PreferencesDialog(a.window, a.config)
        try:
            vals = prefs.get_values()
            assert "preferred_agent" in vals
            assert vals["preferred_agent"] == "auto"
        finally:
            prefs.destroy()

        # Add a comment and verify unexported tracking + sidebar updates
        tab.review_session.add(
            heading="Details", quote="Original A.", feedback="Tighten wording."
        )
        tab._local_comments_dirty = True
        tab._notify_state_changed()
        _pump_events(0.05)
        assert tab.has_unexported_comments() is True
        assert a.sidebar._export_review_btn.get_sensitive() is True
        assert a.sidebar._copy_review_btn.get_sensitive() is True
        assert a.sidebar._comments_count_label.get_text() == "1 comment"

        # Dirty-navigation guard: if confirm returns False, edits & comments stay intact!
        tab.source_buffer.insert_at_cursor("\nUnsaved edit")
        assert tab.dirty is True
        prompted = []

        def _deny_leave(_t):
            prompted.append(True)
            return False

        tab._on_confirm_leave = _deny_leave
        nav_ok = tab.navigate_to_file(str(doc_b))
        assert nav_ok is False
        assert prompted == [True]
        assert tab.current_file == str(doc_a.resolve())
        assert "Unsaved edit" in tab.get_text()
        assert len(tab.review_session) == 1

        # When leave is confirmed, navigation succeeds, resets review_session, and updates recents
        tab._on_confirm_leave = lambda _t: True
        nav_ok = tab.navigate_to_file(str(doc_b))
        assert nav_ok is True
        assert tab.current_file == str(doc_b.resolve())
        assert len(tab.review_session) == 0
        assert str(doc_b.resolve()) in a.config.recent_files

    _run_app_scenario(app, _verify)


def test_agentic_env_sidebar_filtering_and_empty_clipboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Browse same-named agent files by environment and reject stale scans."""
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    from mdviewer.agentic_env import AgenticArtifact, AgenticCatalog
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.clipboard import ClipboardPayload

    monkeypatch.setattr("mdviewer.history_ipc.share_entry", lambda *_args, **_kwargs: None)
    pending: list[Callable[[AgenticCatalog], None]] = []

    def _deferred_scan(callback, **_kwargs):
        pending.append(callback)

    monkeypatch.setattr("mdviewer.env_browser.discover_agentic_catalog_async", _deferred_scan)
    monkeypatch.setattr(
        "mdviewer.app.read_clipboard_smart",
        lambda prefer_html_convert=True, **_kwargs: ClipboardPayload(text="", was_html=False),
    )

    rule_file = tmp_path / "AGENTS.md"
    rule_file.write_text("# Project rules", encoding="utf-8")
    rule = AgenticArtifact(
        str(rule_file), rule_file.name, "project", "project", "rule", rule_file.name, ""
    )
    agents = []
    for index in range(36):
        relative = Path(f"skills/skill-{index:02d}/agents/openai.yaml")
        path = isolated_home / relative
        path.parent.mkdir(parents=True)
        path.write_text("interface:\n  display_name: Example", encoding="utf-8")
        agents.append(AgenticArtifact(
            str(path), str(relative), "agents", "global", "agent", "openai", "interface:"
        ))
    catalog = AgenticCatalog((rule, *agents), str(tmp_path), 0)
    app = MarkdownViewerApp(LaunchOptions(files=[]))
    app.config.window_width = 400

    def _verify(a: MarkdownViewerApp) -> None:
        welcome = a.welcome_view.env_browser
        library = welcome.get_parent()
        assert a.window.get_size()[0] <= 400
        assert library.get_visible_child_name() == "recent"
        assert not pending
        library.set_visible_child(welcome)
        _pump_events(0.05)
        assert pending
        assert a.window.get_size()[0] <= 400
        welcome.set_catalog(catalog)
        assert len(welcome._list.get_children()) == 2

        a.open_file(str(rule_file))
        a.sidebar.set_active_tab("env")
        _pump_events(0.05)
        assert len(pending) == 2
        browser = a.sidebar.env_browser
        browser.set_catalog(catalog)
        for callback in pending:
            callback(AgenticCatalog((), None, 0))
        _pump_events(0.08)
        assert welcome._count.get_text() == browser._count.get_text() == "37 files"

        cards = browser._list.get_children()
        assert {row.environment for row in cards} == {"agents", "project"}
        shared = next(row for row in cards if row.environment == "agents")
        browser._list.emit("row-activated", shared)
        assert browser._title.get_text() == "Shared agents"
        rows = browser._list.get_children()
        assert agents[0].path == rows[0].file_path
        assert "skill-00" in rows[0].get_accessible().get_name()
        assert "skill-01" in rows[1].get_accessible().get_name()
        assert rows[-1].get_accessible().get_name() == "Show 1 more"
        browser._list.emit("row-activated", rows[-1])
        last = browser._list.get_children()[-1]
        assert last.file_path == agents[-1].path
        browser._list.emit("row-activated", last)
        assert a.get_active_tab().current_file == agents[-1].path
        assert a.get_active_tab().view_mode == "preview"
        # A compact navigator gives the page the full window on activation.
        # Discovery for the new project is deferred until we reopen it.
        assert not a.sidebar.get_visible()
        a.action_toggle_sidebar()
        _pump_events(0.06)
        assert browser.get_mapped()
        pending[-1](catalog)
        _pump_events(0.06)

        browser._back.clicked()
        browser._scope.set_active_id("project")
        assert browser._count.get_text() == "1 file"
        assert browser._list.get_row_at_index(0).environment == "project"
        browser._scope.set_active_id("all")
        browser._search.set_text("skill-12")
        _pump_events(0.24)
        assert browser._count.get_text() == "1 file"
        assert browser._list.get_row_at_index(0).environment == "agents"

        a.action_open_clipboard()
        _pump_events(0.06)
        clip_tab = a.get_active_tab()
        assert clip_tab.clipboard_mode
        assert clip_tab.view_mode == "edit"
        assert clip_tab._notice_infobar.get_visible()

        clip_tab.load_clipboard_payload("# Captured\n\nFrom clipboard.", was_html=False)
        _pump_events(0.05)
        assert not clip_tab._notice_infobar.get_visible()
        assert "Captured" in clip_tab.get_text()

    _run_app_scenario(app, _verify)


def test_preview_selection_request_add_comment_prefills_dialog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R2-P0-1: Selecting preview text in WebKit2 must prefill exact quote and heading."""
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    doc = tmp_path / "selection_test.md"
    doc.write_text(
        "# Overview\n\nIntro paragraph.\n\n## Architecture\n\n"
        "Markveil preserves exact preview selection quotes cleanly.\n",
        encoding="utf-8",
    )

    import mdviewer.tab as tab_mod
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.dialogs import CommentEditorDialog

    captured: list[tuple[str, str]] = []

    class _CapturingCommentDialog(CommentEditorDialog):
        def run(self) -> int:
            captured.append((self.get_heading(), self.get_quote()))
            return Gtk.ResponseType.CANCEL

    monkeypatch.setattr(tab_mod, "CommentEditorDialog", _CapturingCommentDialog)

    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)]))

    def _verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        assert tab is not None

        # Wait until WebKit2 finishes loading the rendered preview and JS bridge
        ready: list[bool] = []
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and not ready:
            done_flag: list[str | None] = []
            tab._eval_js(
                "typeof window.__markveilGetSelectionPayload === 'function' ? 'ok' : ''",
                callback=lambda val: done_flag.append(val),
            )
            _pump_events(0.08)
            if done_flag and done_flag[0] == "ok":
                ready.append(True)
        assert ready, "WebKit2 preview JS bridge did not initialize in time"

        # Select the exact paragraph text inside .markdown-container under ## Architecture
        selected_text: list[str | None] = []
        tab._eval_js(
            "(function(){"
            "var ps = document.querySelectorAll('.markdown-container p');"
            "var target = null;"
            "for (var i = 0; i < ps.length; i++) {"
            "  if (ps[i].textContent.indexOf('Markveil preserves exact preview selection') !== -1) {"
            "    target = ps[i]; break;"
            "  }"
            "}"
            "if (!target) return '';"
            "var range = document.createRange();"
            "range.selectNodeContents(target);"
            "var sel = window.getSelection();"
            "sel.removeAllRanges();"
            "sel.addRange(range);"
            "return sel.toString().trim();"
            "})();",
            callback=lambda val: selected_text.append(val),
        )
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not selected_text:
            _pump_events(0.05)
        assert selected_text == [
            "Markveil preserves exact preview selection quotes cleanly."
        ]

        tab.request_add_comment()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not captured:
            _pump_events(0.05)

        assert captured == [
            (
                "Architecture",
                "Markveil preserves exact preview selection quotes cleanly.",
            )
        ]

    _run_app_scenario(app, _verify)
    stderr = capsys.readouterr().err
    assert "Failed to parse selection payload" not in stderr


def test_html_clipboard_history_badge_rendering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R2-P1-1: HTML clipboard captures record cleanly and display [HTML → MD] in popovers."""
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "inbox-data"))

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.clipboard import ClipboardPayload, get_clipboard_history

    get_clipboard_history().clear()
    monkeypatch.setattr("mdviewer.history_ipc.share_entry", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        "mdviewer.app.read_clipboard_smart",
        lambda prefer_html_convert=True, **_kwargs: ClipboardPayload(text="", was_html=False),
    )

    app = MarkdownViewerApp(LaunchOptions(files=[]))

    def _verify(a: MarkdownViewerApp) -> None:
        a.action_open_clipboard()
        _pump_events(0.05)
        clip_tab = a.get_active_tab()
        assert clip_tab is not None
        assert a.welcome_view is not None

        clip_tab.load_clipboard_payload("Plain snippet line", was_html=False, record_history=True)
        clip_tab.load_clipboard_payload(
            "# Converted Heading\n\nRich HTML body.", was_html=True, record_history=True
        )
        _pump_events(0.05)

        entries = get_clipboard_history().entries()
        assert len(entries) == 2
        assert entries[0].source == "html"
        assert entries[1].source == "text"

        for view in (clip_tab, a.welcome_view):
            popover = view._clip_history_btn.get_popover()
            popover.emit("show")
            labels = [
                child.get_label()
                for child in _widgets(popover)
                if isinstance(child, Gtk.ModelButton)
            ]
            assert "[HTML → MD] # Converted Heading" in labels
            assert "[Text] Plain snippet line" in labels
        assert not a.note_store.list_recent()

    _run_app_scenario(app, _verify)
    get_clipboard_history().clear()
    stderr = capsys.readouterr().err
    assert "Failed to record clipboard history" not in stderr


def test_context_inspector_agentic_card_sibling_links_and_live_meta_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-P2-1 & R2-P2-2: Context Inspector shows AgenticArtifact card, clickable siblings, & live meta sync."""
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    repo = tmp_path / "demo_repo"
    (repo / ".git").mkdir(parents=True)
    skill_dir = repo / "skills" / "demo-skill"
    refs_dir = skill_dir / "references"
    scripts_dir = skill_dir / "scripts"
    refs_dir.mkdir(parents=True)
    scripts_dir.mkdir(parents=True)

    guide_file = refs_dir / "guide.md"
    guide_file.write_text("# Sibling Guide\n\nHelpful reference.\n", encoding="utf-8")
    script_file = scripts_dir / "check.py"
    script_file.write_text("print('ok')\n", encoding="utf-8")

    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(
        "---\n"
        "name: demo-skill\n"
        "description: Initial skill summary\n"
        "triggers: [deploy, audit]\n"
        'globs: ["**/*.py"]\n'
        "alwaysApply: true\n"
        "---\n\n"
        "# Demo Skill\n\n"
        "Follow these verification instructions carefully.\n",
        encoding="utf-8",
    )

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    def _collect_label_texts(widget: Gtk.Widget) -> list[str]:
        texts: list[str] = []
        if isinstance(widget, Gtk.Label):
            texts.append(widget.get_text())
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                texts.extend(_collect_label_texts(child))
        return texts

    app = MarkdownViewerApp(LaunchOptions(files=[str(skill_file)]))

    def _verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        assert tab is not None
        assert a.sidebar is not None
        assert tab.context_report is not None
        assert tab.context_report.agentic_artifact is not None

        # R2-P2-2: Initial token_estimate synced with ContextReport.est_tokens
        assert tab._agentic_meta is not None
        assert tab._agentic_meta["token_estimate"] == tab.context_report.est_tokens
        assert tab.last_render_result is not None
        assert f"~{tab.context_report.est_tokens:,} tok" in tab.last_render_result.html

        # R2-P2-1: Context Inspector renders Agentic Artifact card with metadata & sibling links
        a.sidebar.set_active_tab("context")
        _pump_events(0.05)
        assert a.sidebar._agentic_context_card is not None
        card_texts = _collect_label_texts(a.sidebar._agentic_context_card)
        joined_card = " | ".join(card_texts)
        assert "project" in joined_card
        assert "skill" in joined_card
        assert "Always apply" in card_texts
        assert "Yes" in card_texts
        assert "deploy, audit" in joined_card
        assert "**/*.py" in joined_card

        sibling_labels = [btn.get_label() for btn in a.sidebar._context_sibling_buttons]
        assert "references/guide.md" in sibling_labels
        assert "scripts/check.py" in sibling_labels

        # Clicking a sibling link button opens the sibling file directly in a tab
        guide_btn = next(
            btn
            for btn in a.sidebar._context_sibling_buttons
            if btn.get_label() == "references/guide.md"
        )
        guide_btn.clicked()
        _pump_events(0.08)
        opened = a.get_active_tab()
        assert opened is not None
        assert opened.current_file == str(guide_file.resolve())

        # Switch back to SKILL.md tab and verify live in-memory frontmatter + token sync
        a.open_file(str(skill_file))
        _pump_events(0.05)
        skill_tab = a.get_active_tab()
        assert skill_tab is tab

        updated_buffer = (
            "---\n"
            "name: live-renamed-skill\n"
            "description: Live edited description\n"
            "triggers: [live-trigger]\n"
            'globs: ["src/*.ts"]\n'
            "alwaysApply: false\n"
            "---\n\n"
            "# Demo Skill\n\n"
            + ("Expanded live documentation body text. " * 25)
            + "\n"
        )
        skill_tab.source_buffer.set_text(updated_buffer)
        skill_tab.render_preview()
        _pump_events(0.06)

        assert skill_tab.context_report is not None
        assert skill_tab._agentic_meta is not None
        assert skill_tab._agentic_meta["token_estimate"] == skill_tab.context_report.est_tokens
        assert skill_tab._agentic_meta["name"] == "live-renamed-skill"
        assert skill_tab._agentic_meta["description"] == "Live edited description"
        assert skill_tab._agentic_meta["triggers"] == ["live-trigger"]
        assert skill_tab._agentic_meta["globs"] == ["src/*.ts"]
        assert skill_tab._agentic_meta["always_apply"] is False
        assert skill_tab.last_render_result is not None
        assert "live-renamed-skill" in skill_tab.last_render_result.html
        assert f"~{skill_tab.context_report.est_tokens:,} tok" in skill_tab.last_render_result.html

    _run_app_scenario(app, _verify)


def test_cold_gi_imports_require_gdk3() -> None:
    """Importing GUI modules in a fresh interpreter must bind Gdk 3.0 without GTK4 conflicts."""
    import subprocess

    for mod in ("mdviewer.app", "mdviewer.tab", "mdviewer.dialogs", "mdviewer.clipboard"):
        proc = subprocess.run(
            [sys.executable, "-W", "error::Warning", "-c", f"import {mod}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0, f"Cold import of {mod} failed: {proc.stderr}"


def test_history_draft_stays_out_of_hot_exit(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    marker = "synthetic-transient-clipboard-marker-83d2351f"
    source = f"{marker}\n\n![fixture](https://example.invalid/history.png)"
    options = LaunchOptions(files=[], clipboard_history_draft=True, stdin_text=source)

    def verify(app):
        tab = app.get_active_tab()
        assert tab.clipboard_mode and tab.view_mode == "edit"
        assert tab.get_text() == source
        assert tab.render_count == 0 and not tab.allow_remote_images
        tab.set_view_mode("preview")
        assert tab.last_render_result.blocked_remote_images == 1
        app.action_new_tab()
        app.get_active_tab().source_buffer.set_text("ordinary recoverable draft")
        app.window.close()
        _pump_events()
        assert not app.get_windows()

    app = MarkdownViewerApp(options)
    app.config.allow_remote_images = True
    _run_app_scenario(app, verify)
    session = tmp_path / "state" / "markveil" / "sessions.sqlite3"
    assert session.is_file()
    assert marker.encode() not in session.read_bytes()
    assert b"ordinary recoverable draft" in session.read_bytes()


_PROJECT_TOKEN = "4acf0aed0b69fbf5966b7fe7c5b302fa"
_DOCUMENT_PATH = "/dev/abby/markveil/ProjectDocument"
_DOCUMENT_INTERFACE = "dev.abby.markveil.ProjectDocument"


def _wait_for(condition, description: str, *, timeout: float = 4) -> None:
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        _pump_events(0.02)
    assert condition(), description


@pytest.fixture
def project_service(tmp_path, monkeypatch, request):
    from mdviewer import history
    from mdviewer.history_ipc import INTERFACE, object_path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    name = f"dev.abby.markveil.HistoryTest.p{uuid4().hex}"
    monkeypatch.setattr(history, "picker_id", lambda: name)
    try:
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                 | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
        history_bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        other_bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
    except GLib.Error as exc:
        pytest.skip(f"Session D-Bus unavailable: {exc}")

    xml = f"""
    <node>
      <interface name="{INTERFACE}">
        <method name="AttachProject">
          <arg type="s" direction="in"/><arg type="s" direction="out"/>
        </method>
        <method name="ReadyProject"><arg type="s" direction="in"/></method>
        <method name="ReleaseProject"><arg type="s" direction="in"/></method>
      </interface>
    </node>
    """
    node = Gio.DBusNodeInfo.new_for_xml(xml)
    calls = []
    acquired = []

    def project_method(_bus, sender, _path, _interface, method, args, invocation):
        calls.append((method, sender, args.unpack()))
        if method == "AttachProject":
            if getattr(request, "param", None) == "detach before attach reply":
                def detached(error):
                    calls.append(("Detach", sender, (error,)))
                    invocation.return_value(GLib.Variant("(s)", ("Example.md",)))

                _request_project(history_bus, sender, "Detach", None, detached)
                return
            invocation.return_value(GLib.Variant("(s)", ("Example.md",)))
        else:
            invocation.return_value(GLib.Variant("()", ()))

    registration = history_bus.register_object(object_path(name), node.interfaces[0], project_method)
    owner = Gio.bus_own_name_on_connection(
        history_bus, name, Gio.BusNameOwnerFlags.NONE,
        lambda *_args: acquired.append(True), None,
    )
    _wait_for(lambda: acquired, "test history service did not take its D-Bus name")
    try:
        yield history_bus, other_bus, calls
    finally:
        Gio.bus_unown_name(owner)
        history_bus.unregister_object(registration)
        if not history_bus.is_closed():
            history_bus.close_sync(None)
        other_bus.close_sync(None)


def _request_project(bus, sender, method, text, on_result):
    def finish(connection, result):
        try:
            connection.call_finish(result)
        except GLib.Error as exc:
            on_result(Gio.DBusError.get_remote_error(exc))
        else:
            on_result(None)

    bus.call(
        sender, _DOCUMENT_PATH, _DOCUMENT_INTERFACE, method,
        GLib.Variant("(s)", (text,)) if text is not None else None,
        GLib.VariantType.new("()"), Gio.DBusCallFlags.NO_AUTO_START, 1200, None, finish,
    )


def _call_project(bus, sender, method="Append", text=None):
    completed = []
    _request_project(bus, sender, method, text, completed.append)
    _wait_for(lambda: completed, f"{method} had no D-Bus result")
    return completed[0]


def test_project_append_preserves_the_tab_through_edits_saving_and_recovery(
    project_service, tmp_path,
):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.session import SessionStore

    history_bus, other_bus, calls = project_service
    studio = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))
    studio.config.allow_remote_images = True
    first = "*.foo.example\n*.bar.example\nhttps://*.api.example/\n\n"
    second = "\n![fixture](https://example.invalid/project.png)\r\n"

    def verify(app):
        _wait_for(lambda: len(calls) >= 2, "Studio did not attach and become ready")
        assert [(method, args) for method, _sender, args in calls] == [
            ("AttachProject", (_PROJECT_TOKEN,)), ("ReadyProject", (_PROJECT_TOKEN,)),
        ]
        _, sender, _ = calls[-1]
        tab = app.get_active_tab()
        assert tab.display_name == "Example.md"
        assert tab.view_mode == "preview" and not tab.readonly and not tab.clipboard_mode
        assert _call_project(other_bus, sender, text="unrelated bus peer") == (
            "org.freedesktop.DBus.Error.AccessDenied"
        )
        assert not tab.get_text()
        assert _call_project(history_bus, sender, text=first) is None
        assert tab.get_text() == first
        assert not app.note_store.list_recent()
        preview = []

        def scope_list_visible():
            if preview and "*.foo.example" in (preview[-1] or ""):
                return True
            tab._eval_js("document.querySelector('.markdown-container')?.innerText", preview.append)
            return False

        _wait_for(scope_list_visible, "could not read the rendered scope list")
        assert preview[-1].splitlines()[:3] == [
            "*.foo.example", "*.bar.example", "https://*.api.example/",
        ]

        target = tmp_path / "Renamed.md"
        assert tab.save(str(target))
        assert target.read_bytes() == first.encode()
        tab.set_view_mode("edit")
        tab.source_buffer.insert(tab.source_buffer.get_end_iter(), "local edit")
        app.action_new_tab()
        other_tab = app.get_active_tab()
        focus = app.window.get_focus()
        assert _call_project(history_bus, sender, text=second) is None
        assert tab.get_text() == first + "local edit" + second
        assert app.get_active_tab() is other_tab
        assert app.window.get_focus() is focus
        assert tab.dirty
        tab.source_buffer.undo()
        assert tab.get_text() == first + "local edit"
        tab.source_buffer.redo()
        expected = first + "local edit" + second
        assert tab.get_text() == expected
        assert _call_project(history_bus, sender, text="trailing fixture") is None
        assert tab.get_text() == expected + "trailing fixture"
        tab.source_buffer.undo()
        assert tab.get_text() == expected
        tab.set_view_mode("preview")
        assert tab.last_render_result.blocked_remote_images == 1
        tab._remote_img_infobar.response(1)
        assert not tab.allow_remote_images
        assert _call_project(history_bus, sender, method="Present") is None
        assert app.get_active_tab() is tab
        app.window.close()
        _wait_for(lambda: len(calls) == 3, "Studio did not release the project on exit")
        assert calls[-1] == ("ReleaseProject", sender, (_PROJECT_TOKEN,))

    _run_app_scenario(studio, verify)
    store = SessionStore()
    try:
        (snapshot,) = store.restore()
    finally:
        store.close()
    restored = snapshot.tabs[0]
    assert restored.display_name == "Renamed.md"
    assert restored.text == first + "local edit" + second
    assert restored.dirty
    session = tmp_path / "state" / "markveil" / "sessions.sqlite3"
    assert _PROJECT_TOKEN.encode() not in session.read_bytes()


def test_saved_project_preserves_line_endings_through_restore_reload_and_watch(
    project_service, tmp_path,
):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    history_bus, _other_bus, calls = project_service
    target = tmp_path / "Mixed line endings.md"
    original = "café\r\nsecond line\rthird line\nlast line\r\n"

    studio = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))

    def save_project(app):
        _wait_for(lambda: len(calls) >= 2, "Studio did not start the project")
        assert _call_project(history_bus, calls[-1][1], text=original) is None
        tab = app.get_active_tab()
        assert tab.save(str(target))
        assert target.read_bytes() == original.encode()
        app.window.close()
        _wait_for(lambda: len(calls) == 3, "Studio did not release the saved project")

    _run_app_scenario(studio, save_project)

    def verify_restored_project(app):
        tab = app.get_active_tab()
        assert tab is not None
        assert tab.clipboard_project and not tab.dirty
        assert tab.get_text() == original

        reloaded = original + "manual edit\r\n"
        target.write_bytes(reloaded.encode())
        app.action_reload()
        assert tab.get_text() == reloaded

        tab.set_watch_enabled(True)
        watched = reloaded + "watched edit\r"
        target.write_bytes(watched.encode())
        _wait_for(
            lambda: tab.get_text().splitlines() == watched.splitlines(),
            "Watch did not load the project document change",
        )
        assert tab.get_text() == watched
        assert tab.save()
        assert target.read_bytes() == watched.encode()

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[])), verify_restored_project)


@pytest.mark.parametrize("reason", ["navigation", "close", "detach", "owner loss"])
def test_project_route_is_removed_when_the_binding_ends(project_service, tmp_path, reason):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    history_bus, other_bus, calls = project_service
    studio = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))

    def verify(app):
        _wait_for(lambda: len(calls) >= 2, "Studio did not attach and become ready")
        _, sender, _ = calls[-1]
        tab = app.get_active_tab()
        assert _call_project(history_bus, sender, text="fixture clip") is None
        if reason == "navigation":
            other = tmp_path / "other.md"
            other.write_text("unrelated document", encoding="utf-8")
            assert tab.navigate_to_file(str(other), force=True)
            assert tab.get_text() == "unrelated document"
        elif reason == "close":
            assert app.close_tab(tab, force=True)
        elif reason == "detach":
            assert _call_project(history_bus, sender, method="Detach") is None
            assert tab.get_text() == "fixture clip" and tab.dirty
        else:
            history_bus.close_sync(None)
            _pump_events(0.06)
            assert tab.get_text() == "fixture clip" and tab.dirty

        assert _call_project(other_bus, sender, text="late clip") == (
            "org.freedesktop.DBus.Error.UnknownMethod"
        )
        release = [(method, args) for method, _sender, args in calls[2:]]
        assert release == (
            [("ReleaseProject", (_PROJECT_TOKEN,))] if reason in {"navigation", "close"} else []
        )

    _run_app_scenario(studio, verify)


@pytest.mark.parametrize("project_service", ["detach before attach reply"], indirect=True)
def test_project_cancelled_during_attach_does_not_open_a_stale_tab(project_service):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    _history_bus, _other_bus, calls = project_service
    studio = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))

    def verify(app):
        _wait_for(lambda: len(calls) >= 2, "test history service did not ask Studio to detach")
        _pump_events(0.06)
        assert [(method, args) for method, _sender, args in calls] == [
            ("AttachProject", (_PROJECT_TOKEN,)), ("Detach", (None,)),
        ]
        assert not app.get_all_tabs()

    _run_app_scenario(studio, verify)


def test_project_saves_fifty_copies_as_fifty_lines(project_service, tmp_path):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    history_bus, _other_bus, calls = project_service
    studio = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))
    clips = [f"*.fixture-{index % 11}.example" for index in range(50)]
    expected = "\n".join(clips)

    def verify(app):
        _wait_for(lambda: len(calls) >= 2, "Studio did not start the project")
        _, sender, _ = calls[-1]
        tab = app.get_active_tab()
        tab.set_view_mode("edit")
        for clip in clips:
            assert _call_project(history_bus, sender, text=clip) is None
        assert tab.get_text() == expected
        tab.source_buffer.undo()
        assert tab.get_text() == "\n".join(clips[:-1])
        tab.source_buffer.redo()
        target = tmp_path / "Scope.md"
        assert tab.save(str(target))
        assert target.read_bytes() == expected.encode()

    _run_app_scenario(studio, verify)


def test_vim_editing_preference_applies_to_open_and_new_editors(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.dialogs import PreferencesDialog

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    app = MarkdownViewerApp(LaunchOptions(files=[]))
    app.config.vim_navigation = False

    def verify(a):
        tab = a.open_text_tab(text="alpha beta", mode="edit")
        assert tab.source_view.get_editable()
        assert "NORMAL" not in a._cursor_lbl.get_text()

        def toggle_editor_preference(dialog):
            switch = dialog._vim_editing_switch
            switch.set_active(not switch.get_active())
            return Gtk.ResponseType.ACCEPT

        monkeypatch.setattr(PreferencesDialog, "run", toggle_editor_preference)
        a.action_preferences()
        assert a.config.vim_editing and not a.config.vim_navigation
        assert a._cursor_lbl.get_text().startswith("NORMAL")
        assert not tab.dirty

        key = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        key.keyval = Gdk.KEY_i
        key.state = Gdk.ModifierType(0)
        assert tab.source_view.emit("key-press-event", key)
        assert a._cursor_lbl.get_text().startswith("INSERT")
        tab.set_view_mode("preview")
        assert not a._cursor_lbl.get_visible()
        tab.set_view_mode("split")
        assert a._cursor_lbl.get_text().startswith("NORMAL")

        other = a.open_text_tab(text="another", mode="edit")
        assert other.vim_editor.mode == "normal"
        reader = a.open_text_tab(text="read only", readonly=True)
        assert reader.vim_editor.mode is None and not reader.source_view.get_editable()
        a.action_preferences()
        assert not a.config.vim_editing and not a.config.vim_navigation
        assert tab.vim_editor.mode is None and tab.source_view.get_editable()
        assert other.source_view.get_editable() and not reader.source_view.get_editable()

    _run_app_scenario(app, verify)


def test_clip_arriving_during_vim_insert_has_its_own_undo_step(project_service):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    history_bus, _other_bus, calls = project_service
    app = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))
    app.config.vim_editing = True

    def verify(studio):
        _wait_for(lambda: len(calls) >= 2, "Studio did not start the project")
        _, sender, _ = calls[-1]
        tab = studio.get_active_tab()
        tab.set_view_mode("edit")
        view = tab.source_view
        _wait_for(view.get_mapped, "Project source view did not open")

        def press(name):
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.window = Gtk.Widget.get_window(view)
            event.send_event = True
            event.keyval = Gdk.keyval_from_name(name)
            event.state = Gdk.ModifierType(0)
            event.set_device(view.get_display().get_default_seat().get_keyboard())
            view.event(event)

        press("i")
        press("a")
        assert _call_project(history_bus, sender, text="captured") is None
        assert tab.vim_editor.mode == "insert"
        press("b")
        press("Escape")
        assert tab.get_text() == "ab\ncaptured"
        press("u")
        assert tab.get_text() == "a\ncaptured"
        press("u")
        assert tab.get_text() == "a"
        press("u")
        assert tab.get_text() == ""

    _run_app_scenario(app, verify)


def test_project_window_save_preserves_other_windows_preferences(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.config import load_config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    studio = MarkdownViewerApp()
    project = MarkdownViewerApp(LaunchOptions(files=[], clipboard_project=_PROJECT_TOKEN))

    studio.config.vim_editing = True
    studio._save_config_safe()
    project.config.window_width = 1500
    project._save_config_safe()
    assert load_config().vim_editing is True
    assert load_config().window_width == 1500

    studio.config.vim_editing = False
    studio._save_config_safe()
    assert load_config().vim_editing is False
    assert load_config().window_width == 1500


def test_inbox_keep_export_close_and_restore(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    studio = MarkdownViewerApp()
    original = "# Café\n\tobserved\n"
    target = tmp_path / "Export.md"
    identity = []

    def verify(app):
        app._open_clipboard_history_entry("private", False)
        assert not app.note_store.list_recent()
        draft = app.open_text_tab(text=original, mode="edit")
        assert app.action_keep_in_inbox()
        tab = app.get_active_tab()
        note_id = tab.note_binding.note_id
        identity.append(note_id)
        assert app.open_note(note_id) is tab
        assert app.note_store.get(note_id).body == original
        assert draft is not tab
        assert app.close_tab(draft, force=True)

        assert tab.save(str(target))
        assert target.read_bytes() == original.encode()
        tab.source_buffer.insert_at_cursor("another")
        edited = tab.get_text()
        assert app._save_tab(tab)
        assert tab.current_file is None
        assert app.note_store.get(note_id).body == edited
        assert target.read_bytes() == original.encode()
        tab.review_session.add("Header", "observed", "keep my comment")
        tab.source_buffer.insert_at_cursor("!")
        assert not app._on_window_delete(app.window, None)
        note = app.note_store.get(note_id)
        assert note.body == tab.get_text()
        assert tab.snapshot().text is None

    _run_app_scenario(studio, verify)

    def restored(app):
        tab = app.get_active_tab()
        assert tab.note_binding.note_id == identity[0]
        assert tab.review_session.list()[0].feedback == "keep my comment"
        assert tab.get_text() == "newer version in another window"
        app.note_store.delete(identity[0], tab.note_binding.revision)
        assert not app._on_window_delete(app.window, None)

    store = studio.note_store
    note = store.get(identity[0])
    store.update(identity[0], note.revision, "newer version in another window")
    _run_app_scenario(MarkdownViewerApp(), restored)

    def deleted(app):
        tab = app.get_active_tab()
        assert tab.note_binding is None and tab.get_text() == ""
        assert tab.review_session.list()[0].feedback == "keep my comment"
        assert not app.note_store.list_recent()

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[])), deleted)


def test_inbox_two_studios_conflict_and_recovery(tmp_path, monkeypatch):
    import subprocess
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    studio = MarkdownViewerApp()
    note = studio.note_store.create(str(uuid4()), "original")
    target = tmp_path / "ordinary.txt"
    target.write_text("file contents", encoding="utf-8")
    child = """
import sys
from mdviewer.app import MarkdownViewerApp
from gi.repository import GLib

app = MarkdownViewerApp()
def edit():
    tab = app.open_note(sys.argv[1])
    tab.source_buffer.set_text("second Studio")
    assert app.close_tab(tab)
    app.window.close()
    return False
app.connect_after("activate", lambda _app: GLib.idle_add(edit))
app.run(["mdv"])
"""

    def verify(app):
        tab = app.open_note(note.id)
        subprocess.run([sys.executable, "-c", child, note.id], check=True, timeout=15)
        assert app.note_store.get(note.id).body == "second Studio"
        tab.source_buffer.set_text("first Studio edits")
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda dlg: Gtk.ResponseType.CANCEL)
        assert not app.close_tab(tab)
        assert not tab.navigate_to_file(str(target), force=True)
        assert app._on_window_delete(app.window, None)
        assert tab.get_text() == "first Studio edits"
        assert app.note_store.get(note.id).body == "second Studio"
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda dlg: Gtk.ResponseType.ACCEPT)
        assert app._save_tab(tab)
        copy_id = tab.note_binding.note_id
        assert copy_id != note.id
        assert app.note_store.get(copy_id).body == "first Studio edits"

        other = app.open_note(note.id)
        app.note_store.update(note.id, other.note_binding.revision, "newer stored version")
        # Deletion must compare revisions, even for a clean tab.
        monkeypatch.setattr(Gtk.MessageDialog, "run", lambda dlg: (
            Gtk.ResponseType.ACCEPT if dlg.get_property("message-type") == Gtk.MessageType.QUESTION
            else Gtk.ResponseType.APPLY
        ))
        assert not app.action_delete_note()
        assert other.get_text() == "newer stored version"
        assert app.action_delete_note()
        assert app.note_store.get(note.id) is None
        assert app.get_active_tab() is tab

        tab.source_buffer.set_text("save before navigation")
        assert tab.navigate_to_file(str(target), force=True)
        assert app.note_store.get(copy_id).body == "save before navigation"
        assert tab.note_binding is None and tab.get_text() == "file contents"
        other_file = tmp_path / "regular Save As.md"
        tab.set_watch_enabled(True)
        assert tab.save(str(other_file))
        assert tab.watch_enabled and tab.current_file == str(other_file)

    _run_app_scenario(studio, verify)


def test_inbox_reverting_an_inflight_edit_stays_dirty_until_committed(tmp_path, monkeypatch):
    from threading import Event
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    studio = MarkdownViewerApp()
    note = studio.note_store.create(str(uuid4()), "initial")
    started, release = Event(), Event()
    update = studio.note_store.update

    def wait_to_commit(*args):
        started.set()
        assert release.wait(5)
        return update(*args)

    monkeypatch.setattr(studio.note_store, "update", wait_to_commit)

    def verify(app):
        tab = app.open_note(note.id)
        tab.source_buffer.set_text("pending")
        try:
            _wait_for(started.is_set, "Studio did not start its debounced write")
            tab.source_buffer.set_text("initial")
            assert tab.dirty
        finally:
            release.set()
        assert tab.note_binding.flush()
        assert not tab.dirty
        assert app.note_store.get(note.id).body == "initial"
        assert app.note_store.get(note.id).revision == 3

    _run_app_scenario(studio, verify)


def test_inbox_failed_write_and_review_prompt_leave_the_tab_open(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    studio = MarkdownViewerApp()
    note = studio.note_store.create(str(uuid4()), "# Saved\n")

    def verify(app):
        tab = app.open_note(note.id)
        tab.source_buffer.set_text("# Updated\n")
        destination = tmp_path / "local.md"
        destination.write_text("another file", encoding="utf-8")

        def fail(*args):
            raise OSError("simulated full disk")

        with monkeypatch.context() as blocked:
            blocked.setattr(app.note_store, "update", fail)
            assert not app._save_tab(tab)
            assert not app.close_tab(tab)
            assert not tab.navigate_to_file(str(destination), force=True)
            assert app._on_window_delete(app.window, None)
            assert tab.get_text() == "# Updated\n"
            assert tab.dirty
        assert app._save_tab(tab)
        assert app.note_store.get(note.id).body == "# Updated\n"

        tab.review_session.add("Updated", "text", "unexported review")
        monkeypatch.setattr("mdviewer.app.prompt_discard_changes", lambda *args: Gtk.ResponseType.CANCEL)
        assert not app.action_delete_note()
        assert not app.close_tab(tab)
        assert not tab.navigate_to_file(str(destination))
        assert app.get_active_tab() is tab and tab.has_unexported_comments()

    _run_app_scenario(studio, verify)


def test_inbox_reload_reads_the_revision_present_when_confirmed(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    app = MarkdownViewerApp()
    note = app.note_store.create(str(uuid4()), "one")

    def verify(studio):
        tab = studio.open_note(note.id)
        tab.source_buffer.set_text("my draft")
        newer = studio.note_store.update(note.id, note.revision, "two")

        def choose_reload(_dialog):
            studio.note_store.update(note.id, newer.revision, "three")
            return Gtk.ResponseType.APPLY

        monkeypatch.setattr(Gtk.MessageDialog, "run", choose_reload)
        assert studio._save_tab(tab)
        assert tab.get_text() == "three"

    _run_app_scenario(app, verify)


def test_save_a_parkable_copy_of_a_transient_tab(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    target = tmp_path / "kept.md"

    def verify(app):
        clip = app.open_text_tab(text="one\r\n\ttwo\n", clipboard_mode=True, mode="edit")
        clip.review_session.add("One", "two", "check this")
        assert app._park_unavailable(clip)
        monkeypatch.setattr(Gtk.FileChooserNative, "run", lambda _: Gtk.ResponseType.ACCEPT)
        monkeypatch.setattr(Gtk.FileChooserNative, "get_filename", lambda _: str(target))
        copy = app._save_park_copy(clip, app.window)
        assert copy.current_file == str(target) and not app._park_unavailable(copy)
        assert target.read_bytes() == clip.get_text().encode() == copy.get_text().encode()
        assert copy.review_session.list()[0].feedback == "check this"
        assert copy.member_id != clip.member_id
        assert clip.current_file is None and clip.clipboard_mode
        assert app._save_park_copy(clip, app.window) is None

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_park_exit_and_resume_mixed_documents(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    path = tmp_path / "Review.md"
    path.write_text("# On disk\n", encoding="utf-8")
    parked = []
    identities = []
    step = "Check the second observation."

    def park(app):
        unrelated = app.open_text_tab(text="leave open", display_name="Other", mode="edit")
        file = app.open_file(str(path), mode="split", watch=True)
        file.source_buffer.set_text("# Working\n\nreview me\n")
        file.review_session.add("Working", "review me", "still unexported", 3)
        note = app.note_store.create(str(uuid4()), "Inbox body")
        managed = app.open_note(note.id)
        managed.source_buffer.set_text("saved when parked")
        draft = app.open_text_tab(text="first\nこんにちは\n", mode="edit")
        draft.restore_cursor(2, 3)
        identities.extend([file.member_id, managed.member_id, draft.member_id])
        group = app.park_documents([draft, managed, file], "Research", step)
        assert group and app.get_all_tabs() == [unrelated]
        assert app.note_store.get(note.id).body == "saved when parked"
        parked.append(group.id)
        assert not app._on_window_delete(app.window, None)

    _run_app_scenario(MarkdownViewerApp(), park)
    assert path.read_text(encoding="utf-8") == "# On disk\n"

    def resume(app):
        unrelated, = app.get_all_tabs()
        assert unrelated.get_text() == "leave open"
        assert app.resume_work(parked[0])
        assert app.get_all_tabs()[0] is unrelated
        file, managed, draft = app.get_all_tabs()[1:]
        assert [t.member_id for t in (file, managed, draft)] == identities
        assert file.current_file == str(path) and file.watch_enabled
        assert file.view_mode == "split" and file.dirty
        assert file.get_text() == "# Working\n\nreview me\n"
        assert file.review_session.list()[0].feedback == "still unexported"
        assert managed.note_binding and managed.get_text() == "saved when parked"
        assert draft.get_text() == "first\nこんにちは\n" and app.get_active_tab() is draft
        assert (draft.snapshot().cursor_line, draft.snapshot().cursor_column) == (2, 3)
        assert step in draft._next_step_label.get_text()
        app.notebook.set_current_page(0)
        assert app.resume_work(parked[0])
        assert app.get_active_tab() is draft and len(app.get_all_tabs()) == 4
        assert not app._on_window_delete(app.window, None)
        assert app.parked_work.list_groups() == []
    _run_app_scenario(MarkdownViewerApp(), resume)


def test_parking_commit_failure_and_changed_comment(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    def verify(app):
        first = app.open_text_tab(text="first")
        second = app.open_text_tab(text="second")
        comment = first.review_session.add("Heading", "q", "before commit")
        original = app.parked_work.park

        def fail(*args):
            raise OSError("no space")
        monkeypatch.setattr(app.parked_work, "park", fail)
        assert app.park_documents([first, second], "Pair") is None
        assert app.get_all_tabs() == [first, second]
        assert app.parked_work.list_groups() == []

        def commit_then_edit(*args):
            group = original(*args)
            first.review_session.update(comment.id, feedback="during commit")
            return group
        monkeypatch.setattr(app.parked_work, "park", commit_then_edit)
        group = app.park_documents([first, second], "Pair")
        assert app.get_all_tabs() == [first]
        assert first.review_session.list()[0].feedback == "during commit"
        assert app.resume_work(group.id)
        assert len(app.get_all_tabs()) == 3
        assert app.get_all_tabs()[1].review_session.list()[0].feedback == "before commit"
    _run_app_scenario(MarkdownViewerApp(), verify)


def test_resume_preserves_diverging_and_missing_file_versions(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    changed, conflict, missing, missing_dirty = [tmp_path / name for name in (
        "changed.md", "conflict.md", "missing.md", "missing-dirty.md",
    )]
    for path in (changed, conflict, missing, missing_dirty):
        path.write_text("original", encoding="utf-8")

    def verify(app):
        parked_edit = app.open_file(str(changed), mode="edit")
        parked_edit.source_buffer.set_text("parked edit")
        changed_on_disk = app.open_file(str(conflict), mode="edit")
        changed_on_disk.source_buffer.set_text("parked conflict")
        clean = app.open_file(str(missing))
        edits = app.open_file(str(missing_dirty), mode="split", watch=True)
        edits.source_buffer.set_text("recovered text")
        edits.review_session.add("Missing", "recovered", "keep this review")
        group = app.park_documents([parked_edit, changed_on_disk, clean, edits], "Files")
        conflict.write_text("external edit", encoding="utf-8")
        missing.unlink()
        missing_dirty.unlink()
        live = app.open_file(str(changed), mode="edit")
        live.source_buffer.set_text("live edit")

        assert app.resume_work(group.id)
        _, recovered, restored_conflict, unavailable, recovered_missing = app.get_all_tabs()
        assert live.current_file == str(changed) and live.get_text() == "live edit"
        assert recovered.current_file is None and recovered.get_text() == "parked edit"
        assert recovered.dirty and str(changed) in recovered.recovery_notice
        assert restored_conflict.current_file == str(conflict)
        assert restored_conflict.get_text() == "parked conflict" and restored_conflict.dirty
        assert restored_conflict._conflict_infobar.get_visible()
        assert conflict.read_text(encoding="utf-8") == "external edit"
        assert unavailable.readonly and not unavailable.dirty
        assert str(missing) in unavailable._notice_label.get_text()
        assert recovered_missing.current_file is None and not recovered_missing.watch_enabled
        assert recovered_missing.get_text() == "recovered text" and recovered_missing.dirty
        assert recovered_missing.review_session.list()[0].feedback == "keep this review"
        assert app.get_active_tab() is recovered_missing

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_partial_resume_reuses_member_and_keeps_claim_until_session_commit(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.parked_work import ParkedWork

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    parked = []

    def partial(app):
        first = app.open_text_tab(text="first")
        second = app.open_text_tab(text="second")
        group = app.park_documents([first, second], "Pair")
        parked.append(group.id)
        create = app._create_document_tab

        def fail_second(**options):
            if options["restored"].text == "second":
                raise OSError("second document unavailable")
            return create(**options)

        with monkeypatch.context() as patch:
            patch.setattr(app, "_create_document_tab", fail_second)
            assert not app.resume_work(group.id)
        first_restored, = app.get_all_tabs()
        first_restored.source_buffer.set_text("edited after partial resume")
        assert not app._on_window_delete(app.window, None)
        assert len(app.parked_work.list_groups()) == 1

    def retry(app):
        group_id, = parked
        first, = app.get_all_tabs()
        assert app.resume_work(group_id)
        assert app.get_all_tabs()[0] is first
        assert [tab.get_text() for tab in app.get_all_tabs()] == [
            "edited after partial resume", "second",
        ]
        competitor = ParkedWork(app.note_store)
        with pytest.raises(BlockingIOError):
            competitor.claim(group_id)

        def fail(_snapshot):
            raise OSError("session unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(app._session_store, "save", fail)
            assert app._on_window_delete(app.window, None)
            assert [group.id for group in competitor.list_groups()] == [group_id]
        assert not app._on_window_delete(app.window, None)
        assert competitor.list_groups() == []

    _run_app_scenario(MarkdownViewerApp(), partial)
    _run_app_scenario(MarkdownViewerApp(), retry)


def test_committed_park_reuses_surviving_member_after_restart(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.session import SessionSnapshot

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    parked = []

    def interrupt(app):
        first = app.open_text_tab(text="survives in previous session")
        second = app.open_text_tab(text="parked only")
        app._session_store.save(SessionSnapshot([first.snapshot()], 0))

        def interrupted(_tab):
            raise InterruptedError("window stopped after commit")

        with monkeypatch.context() as patch:
            patch.setattr(app, "_remove_tab", interrupted)
            with pytest.raises(InterruptedError):
                app.park_documents([first, second], "Interrupted")
        group, = app.parked_work.list_groups()
        parked.append(group.id)

    def resume(app):
        first, = app.get_all_tabs()
        assert app.resume_work(parked[0])
        assert app.get_all_tabs()[0] is first
        assert [tab.get_text() for tab in app.get_all_tabs()] == [
            "survives in previous session", "parked only",
        ]

    _run_app_scenario(MarkdownViewerApp(), interrupt)
    _run_app_scenario(MarkdownViewerApp(), resume)


def test_excerpt_selection_preserves_source_range_and_split_provenance():
    from gi.repository import WebKit2

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.tab import DocumentTab

    app = MarkdownViewerApp(LaunchOptions(files=[]))
    captured = []

    def verify(studio):
        tab = studio._add_tab(DocumentTab(
            initial_text="# Section\n\n\tα  \n\n    β  \n\nLast line\n",
            display_name="My draft",
            view_mode="split",
            on_add_excerpt=captured.append,
        ))
        ready = []
        _wait_for(lambda: not tab.webview.is_loading(), "preview did not finish loading")
        tab._eval_js("typeof window.__markveilGetSelectionPayload", ready.append)
        _wait_for(lambda: ready == ["function"], "preview selection bridge did not load")

        tab.source_view.grab_focus()
        buffer = tab.source_buffer
        # Keep both selections alive even under X11 PRIMARY ownership changes.
        primary = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY)
        buffer.remove_selection_clipboard(primary)
        try:
            buffer.select_range(buffer.get_iter_at_line(5), buffer.get_iter_at_line(2))
            menu = Gtk.Menu()
            tab.source_view.emit("populate-popup", menu)
            item, = [
                child for child in menu.get_children()
                if child.get_label() == "Add selection to note…"
            ]
            item.activate()
            assert len(captured) == 1
            source = captured.pop()
            assert source.quote == "\tα  \n\n    β  \n"
            assert (source.start_line, source.end_line) == (3, 5)
            assert source.source_label == "My draft"
            assert source.source_path is None

            tab.webview.grab_focus()
            selected = []
            tab._eval_js(
                """(() => {
                    const range = document.createRange();
                    range.selectNodeContents(document.querySelector('.markdown-container code'));
                    window.getSelection().addRange(range);
                    return window.getSelection().toString();
                })()""",
                selected.append,
            )
            _wait_for(lambda: selected, "WebKit did not return the selected code")
            assert selected[0].startswith("α") and selected[0].endswith("\n")
            assert buffer.get_has_selection()
            studio.window.set_focus(None)
            tab.request_add_excerpt()
            _wait_for(lambda: captured, "menu action did not use the preview selection")
            preview = captured.pop()
            assert preview.quote == selected[0]
            assert preview.heading == "Section"
            assert preview.start_line is preview.end_line is None

            menu = WebKit2.ContextMenu.new()
            hit_test = WebKit2.HitTestResult(context=WebKit2.HitTestResultContext.SELECTION)
            event = Gdk.Event.new(Gdk.EventType.BUTTON_PRESS)
            tab.webview.emit("context-menu", menu, event, hit_test)
            item, = [
                child for child in menu.get_items()
                if child.get_gaction() is not None
                and child.get_gaction().get_name() == "add-selection-to-note"
            ]
            item.get_gaction().activate(None)
            _wait_for(lambda: captured, "preview context-menu action did not collect the quote")
            assert captured.pop() == preview
        finally:
            # GtkTextView balances its own registration when it unrealizes.
            buffer.add_selection_clipboard(primary)

    _run_app_scenario(app, verify)


def test_exported_excerpt_source_link_opens_encoded_path_at_range(tmp_path):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    from mdviewer.note_excerpts import Excerpt

    source = tmp_path / "original # draft.txt"
    source.write_text("First\n\nSelected\n\nEnd of selection\n\nOutside range\n")
    exported = tmp_path / "exported.md"
    excerpt = Excerpt(
        "Selected\n\nEnd of selection", source.name, str(source), start_line=3, end_line=5,
    )
    exported.write_text(excerpt.markdown(new_note=True))
    app = MarkdownViewerApp(LaunchOptions(files=[str(exported)]))

    def verify(studio):
        tab = studio.get_active_tab()
        assert tab is not None
        _wait_for(lambda: not tab.webview.is_loading(), "exported excerpt did not load")
        activated = []
        tab._eval_js(
            """(() => {
                const link = document.querySelector('.markdown-container a');
                if (!link) return false;
                link.click();
                return true;
            })()""",
            activated.append,
        )
        _wait_for(lambda: activated == ["true"], "exported source link was not activated")
        _wait_for(lambda: tab.current_file == str(source), "encoded source path did not open")
        assert tab.cursor_line == 3
        assert tab.source_buffer.get_text(*tab.source_buffer.get_selection_bounds(), True) == (
            "Selected\n\nEnd of selection\n"
        )

        highlighted = []
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            highlighted.clear()
            tab._eval_js(
                """Array.from(document.querySelectorAll('.mdv-line-highlight'))
                    .map(el => el.textContent.trim()).join('|')""",
                highlighted.append,
            )
            # Allow only one outstanding query while WebKit loads the source.
            while not highlighted and time.monotonic() < deadline:
                _pump_events(0.05)
            if highlighted and highlighted[0]:
                break
        assert highlighted == ["Selected||End of selection"]

    _run_app_scenario(app, verify)


@pytest.mark.parametrize("filename", ["field notes.md", "field notes.unlisted"])
def test_excerpt_link_to_open_markdown_reveals_source_and_managed_reference(tmp_path, filename):
    from uuid import uuid4

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.note_excerpts import Excerpt

    path = tmp_path / filename
    path.write_text("# Log\n\nFirst paragraph\n\nThe cited passage.\nNext line.\n")
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))

    def verify(studio):
        source = studio.get_active_tab()
        sample = Excerpt("The cited passage.", path.name, str(path), start_line=5, end_line=6)
        note = studio.note_store.append_excerpt(str(uuid4()), str(uuid4()), None, sample)
        note_tab = studio.open_note(note.id)
        note_tab.set_view_mode("preview")
        _wait_for(lambda: not note_tab.webview.is_loading(), "excerpt preview did not load")
        note_tab._eval_js("document.querySelector('.markdown-container a').click()")
        _wait_for(lambda: studio.get_active_tab() is source, "file reference did not focus its tab")
        if path.suffix == ".md":
            _wait_for(lambda: source._source_scrolled.get_visible(), "cited Markdown lines stayed hidden")
        assert source.cursor_line == 5
        assert source.source_buffer.get_text(*source.source_buffer.get_selection_bounds(), True) == (
            "The cited passage.\nNext line.\n"
        )

        exported = tmp_path / "managed reference.md"
        exported.write_text(Excerpt("Note quote", note.title, source_note_id=note.id).markdown())
        ref_tab = studio.open_file(str(exported))
        _wait_for(lambda: not ref_tab.webview.is_loading(), "reference preview did not load")
        ref_tab._eval_js("document.querySelector('.markdown-container a').click()")
        _wait_for(lambda: studio.get_active_tab() is note_tab, "managed source reference did not open")

    _run_app_scenario(app, verify)


@pytest.mark.skipif(os.environ.get("MARKVEIL_TEST_X11") != "1", reason="requires a disposable session bus")
def test_file_manager_launch_reuses_studio_and_preserves_dirty_tab(tmp_path, monkeypatch):
    import subprocess

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    starter = tmp_path / "first.md"
    starter.write_text("On disk\n")
    second = tmp_path / "field #2.md"
    second.write_text("First line\nSecond line\n")
    third = tmp_path / "résumé.md"
    third.write_text("# Three")
    launcher = Path(__file__).resolve().parents[1] / "md_viewer.py"

    from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot

    SessionStore().save(SessionSnapshot([TabSnapshot("Recovered draft", text="pending edits", dirty=True)], 0))

    def launch(*args):
        child = subprocess.Popen([sys.executable, str(launcher), *args], cwd=tmp_path,
                                 stdin=subprocess.DEVNULL)
        try:
            _wait_for(lambda: child.poll() is not None, "file launch started a separate Studio")
            assert child.returncode == 0
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)

    def verify(app):
        draft, first = app.get_all_tabs()
        assert draft.get_text() == "pending edits" and app.get_active_tab() is first
        first.source_buffer.set_text("Unsaved local edit")
        launch(second.name, third.name)
        assert [tab.current_file for tab in app.get_all_tabs()] == [None, str(starter), str(second), str(third)]
        assert app.get_active_tab().current_file == str(third)
        extra = tmp_path / "-extra.md"
        extra.write_text("New tab\nJump here\n")
        launch("--edit", "--line", "2", "--", extra.name)
        assert app.get_active_tab().view_mode == "edit"
        assert app.get_active_tab().cursor_line == 2
        launch(starter.name)
        assert app.get_active_tab() is first and first.get_text() == "Unsaved local edit"
        assert len(app.get_all_tabs()) == 5
        assert starter.read_text() == "On disk\n"

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(starter)]), share_files=True), verify)


def test_offline_math_and_diagram_render_in_webkit(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "offline.md"
    path.write_text(_sample_markdown() + '\n[Guide](guide.md "Cost $n$")\n')
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))

    def verify(studio):
        tab = studio.get_active_tab()

        def evaluate(script):
            result = []
            tab._eval_js(script, result.append)
            _wait_for(lambda: bool(result), "WebKit did not answer")
            return result[0]

        _wait_for(
            lambda: evaluate("!!document.querySelector('.mermaid.rendered svg')") == "true",
            "Mermaid did not render an offline SVG",
            timeout=15,
        )
        assert evaluate("document.querySelector('.mermaid svg').textContent.includes('Agent')") == "true"
        assert evaluate("!!document.querySelector('.katex-inline-math .katex')") == "true"
        assert evaluate("!!document.querySelector('.katex-display-math .katex-display')") == "true"
        assert evaluate("document.querySelector('a[href=\"guide.md\"]').title") == "Cost $n$"

    _run_app_scenario(app, verify)


def test_wide_diagram_reaches_its_native_scale_and_resets_after_resize(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    diagram = " --> ".join(f"N{i}[Step {i}]" for i in range(12))
    path = tmp_path / "plan.md"
    path.write_text(f"# Long diagram\n\n```mermaid\ngraph LR\n{diagram}\n```\n")
    app = MarkdownViewerApp(LaunchOptions(files=[str(path)]))
    app.config.window_width = 410
    app.config.sidebar_visible = False

    def verify(studio):
        tab = studio.get_active_tab()

        def evaluate(script):
            result = []
            tab._eval_js(script, result.append)
            _wait_for(lambda: bool(result), "No diagram evaluation")
            return result[0]

        _wait_for(lambda: evaluate("!!document.querySelector('.mermaid-toolbar')") == "true",
                  "Diagram controls were not attached", timeout=15)
        assert evaluate("""(() => {
            const svg = document.querySelector('.mermaid svg');
            const area = document.querySelector('.mermaid-viewport');
            const buttons = document.querySelectorAll('.mermaid-toolbar-btn');
            if (area.scrollWidth > area.clientWidth + 1 || svg.viewBox.baseVal.width < innerWidth * 3) return false;
            for (let i = 0; i < 20; ++i) buttons[2].click();
            return Math.abs(svg.getBoundingClientRect().width / svg.viewBox.baseVal.width - 2.5) < .01
                && buttons[2].disabled && area.tabIndex === 0 && area.scrollWidth > area.clientWidth
                && document.documentElement.scrollWidth <= innerWidth + 1;
        })()""") == "true"
        studio.window.resize(780, 620)
        _pump_events(.25)
        assert evaluate("""(() => {
            document.querySelectorAll('.mermaid-toolbar-btn')[1].click();
            const area = document.querySelector('.mermaid-viewport');
            return area.clientWidth > 500 && area.scrollWidth <= area.clientWidth + 1 && area.tabIndex < 0;
        })()""") == "true"

    _run_app_scenario(app, verify)


def test_distinct_tab_paths_and_reopen_saved_files(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    paths = [tmp_path / name / "README.md" for name in ("api/src", "web/src", "docs")]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text("# Title\n\nLast paragraph\n")

    def verify(studio):
        a = studio.get_active_tab()
        b = studio.open_file(str(paths[1]), mode="split")
        c = studio.open_file(str(paths[2]), readonly=True)
        for tab, title in zip((a, b, c), ("api/src/README.md", "web/src/README.md", "docs/README.md")):
            assert all(label.get_text() == title for label, _ in studio._tab_labels[tab])
            assert studio._document_rows[tab].get_accessible().get_name() == title
        b.source_buffer.insert_at_cursor("discard me")
        b.restore_cursor(3, 4)
        assert studio.close_tab(b, force=True)
        assert studio._document_rows[a].get_accessible().get_name() == "src/README.md"
        assert studio.close_tab(c)
        assert studio._location.get_text() == "README.md"
        assert studio._menu_reopen.get_sensitive()
        studio._menu_reopen.clicked()
        reopened = studio.get_active_tab()
        assert reopened.current_file == str(paths[2]) and reopened.readonly
        draft = studio.open_text_tab(text="temporary", clipboard_mode=True)
        assert studio.close_tab(draft, force=True)
        paths[1].write_text("# Replacement\n\nUpdated on disk\n")
        shortcut = SimpleNamespace(
            keyval=Gdk.KEY_T, state=Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK,
        )
        assert studio._on_key_press(studio.window, shortcut)
        restored = studio.get_active_tab()
        assert restored.current_file == str(paths[1]) and restored.view_mode == "split"
        assert restored.get_text() == paths[1].read_text() and not restored.dirty
        assert (restored.cursor_line, restored.cursor_col) == (3, 5)
        assert not studio._menu_reopen.get_sensitive()
        assert restored.save(str(tmp_path / "new.md"))
        assert studio._document_rows[a].get_accessible().get_name() == "src/README.md"
        assert studio.close_tab(reopened)
        assert studio._document_rows[a].get_accessible().get_name() == "README.md"

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(paths[0])])), verify)


def test_reopen_inbox_skips_missing_and_already_open_documents(tmp_path, monkeypatch):
    from uuid import uuid4
    from mdviewer.app import MarkdownViewerApp

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    def verify(studio):
        saved = studio.note_store.create(str(uuid4()), "# Keep\n\nLast line")
        tab = studio.open_note(saved.id)
        tab.set_view_mode("split")
        tab.restore_cursor(3, 2)
        assert studio.close_tab(tab)
        gone = studio.note_store.create(str(uuid4()), "Remove")
        assert studio.close_tab(studio.open_note(gone.id))
        studio.note_store.delete(gone.id, gone.revision)
        path = tmp_path / "file.md"
        path.write_text("# Disappears")
        assert studio.close_tab(studio.open_file(str(path)))
        path.unlink()
        studio.action_reopen_tab()
        restored = studio.get_active_tab()
        assert restored.note_binding.note_id == saved.id
        assert restored.view_mode == "split"
        assert (restored.cursor_line, restored.cursor_col) == (3, 3)
        assert studio.close_tab(restored)
        already = studio.open_note(saved.id)
        studio.action_reopen_tab()
        assert studio.get_all_tabs() == [already] and not studio._closed_tabs

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_review_resolution_copy_and_reattach(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer import sidebar

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    copied = []
    monkeypatch.setattr(sidebar, "write_clipboard_text", lambda text: copied.append(text) or True)
    path = tmp_path / "review.md"
    path.write_text("# Plan\n\nRepeated\n\nUnique sentence\n\nRepeated\n")

    def verify(studio):
        tab = studio.get_active_tab()
        tab.set_view_mode("edit")
        first = tab.review_session.add("Plan", "Repeated", "Clarify", line=3)
        second = tab.review_session.add("Plan", "Unique sentence", "Check date", line=1)
        tab.review_session.mark_exported()
        tab._notify_state_changed()
        panel = studio.sidebar
        panel.set_active_tab("comments")

        def click(label):
            row = panel._comments_list.get_row_at_index(0)
            header, *body = row.get_child().get_children()
            assert all(isinstance(child, Gtk.Label) for child in body)
            menu, = [child for child in header if isinstance(child, Gtk.MenuButton)]
            menu.set_active(True)
            buttons = menu.get_popover().get_child().get_children()
            next(btn for btn in buttons if btn.get_label() == label).clicked()

        click("Resolve")
        assert first.resolved and tab.snapshot().comments[0].resolved
        assert panel._copy_open_btn.get_visible()
        panel._copy_open_btn.clicked()
        assert "Check date" in copied[-1] and "Clarify" not in copied[-1]
        panel._copy_review_btn.clicked()
        assert "Clarify" in copied[-1] and "Resolved" in copied[-1]
        assert "markveil-comment" not in copied[-1] and tab.has_unexported_comments()
        click("Reopen")
        assert not first.resolved and not panel._copy_open_btn.get_visible()
        tab.scroll_to_comment(second)
        assert tab.cursor_line == 5
        tab.scroll_to_comment(first)
        assert tab._notice_infobar.get_visible() and tab.cursor_line == 5
        click("Reattach")
        assert first.line == 5 and first.quote == "Unique sentence"
        assert not tab._notice_infobar.get_visible() and not first.resolved
        tab.restore_cursor(1, 0)
        click("Reattach")
        assert first.line == 5 and first.quote == "Unique sentence"

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(path)])), verify)


@pytest.mark.skipif(os.getenv("MARKVEIL_TEST_X11") != "1", reason="needs an isolated display and session bus")
def test_workspace_tabs_share_window_and_recording_service(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.boards import BoardStore, Sender
    from mdviewer.history_ipc import send_entry
    from mdviewer import live_clipboard

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    monkeypatch.setenv("XDG_SEAT", "test-" + uuid4().hex)
    store = BoardStore()
    board = store.create("Sample", "Search")
    store.post(board, Sender("Writer", "studio"), "Checking the results", state="working")
    app = MarkdownViewerApp()
    app.config.window_width = 1150

    def switch(number):
        event = SimpleNamespace(keyval=Gdk.KEY_1 + number - 1, state=Gdk.ModifierType.MOD1_MASK)
        assert app._on_key_press(app.window, event)

    def verify(studio):
        # The test runner and test service are Python scripts outside the installed
        # launcher. Only admit this fixture's unique session bus name.
        peer = studio.get_dbus_connection().get_unique_name()
        service = subprocess.Popen([sys.executable, "-c", """
from mdviewer import history_app, history_studio
import sys
history_studio.markveil_peer = lambda bus, name: name == sys.argv[1]
sys.exit(history_app.run_picker(attach=True))
""", peer])
        monkeypatch.setattr(live_clipboard, "markveil_peer", lambda bus, sender: True)
        monkeypatch.setattr(live_clipboard, "launch", lambda args: None)
        try:
            studio.action_new_tab()
            draft = studio.get_active_tab()
            draft.source_buffer.set_text("Do not lose this edit")
            studio._workspace_tabs._buttons["boards"].clicked()
            page = studio._tools["boards"]
            _wait_for(lambda: page.team.get_mapped() and page.rows, "team or messages missing")
            assert page.get_toplevel() is studio.window and page.timer
            page.buffer.set_text("Unsent reply")
            studio.action_clipboard_history()
            clips = studio._tools["clipboard"]
            _wait_for(lambda: not clips.app.locked, "clipboard did not attach")
            assert not page.timer and not clips.app.preferences.enabled
            assert send_entry("A synthetic clip", False, explicit=True)
            _wait_for(lambda: clips.detail.get_mapped(), "live preview missing")
            assert clips._selected().text == "A synthetic clip"
            clips.history_panes.set_position(1)
            _pump_events()
            assert studio.config.clipboard_list_width == clips.history_panes.get_position() >= 230
            clips.history_panes.set_position(5000)
            _pump_events()
            assert studio.config.clipboard_list_width == clips.history_panes.get_position()
            assert clips.detail.get_allocated_width() >= 275
            clips.history_panes.set_position(348)
            _pump_events()
            assert studio.config.clipboard_list_width == 348
            clips._restore_selected()
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            _wait_for(lambda: clipboard.wait_for_text() == "A synthetic clip", "restore failed")
            _pump_events(0.2)
            studio.window.resize(540, 650)
            _wait_for(lambda: studio.window.get_size()[0] == 540 and not clips.detail.get_mapped(),
                      "clipboard detail did not collapse")
            panes = clips.history_panes
            _wait_for(lambda: panes.get_child1().get_allocated_width() == panes.get_allocated_width(),
                      "clipboard list did not fill the narrow workspace")
            # The type filter shares the search row. Both controls must fit
            # edge to edge, with just the inter-control gap between them.
            spans = []
            for control in (clips.search, clips.filter_menu):
                assert control.get_mapped()
                left = control.translate_coordinates(panes, 0, 0)[0]
                spans.append((left, left + control.get_allocated_width()))
            (start, first_end), (second_start, end) = sorted(spans)
            assert start == 0 and end == panes.get_allocated_width()
            assert 0 < second_start - first_end <= 12
            studio.window.resize(1150, 650)
            _wait_for(lambda: clips.detail.get_mapped(), "clipboard detail did not expand")
            _wait_for(lambda: clips.history_panes.get_position() == 348, "lost the dragged clip list width")
            assert studio.config.clipboard_list_width == 348
            switch(1)
            assert len(clips.rows) == 0 and not clips.app.history.entries
            assert studio.get_active_tab() is draft and draft.get_text() == "Do not lose this edit"
            switch(2)
            assert page._text() == "Unsent reply" and page.timer
            studio.window.resize(540, 650)
            _wait_for(lambda: not page.team.get_mapped(), "team did not collapse")
            assert studio.window.get_size()[0] <= 540
            switch(3)
            _wait_for(lambda: len(clips.rows) > 0, "history did not reconnect")
            assert not clips.detail.get_mapped()
            assert clips.app.create_project("Field notes")
            _wait_for(lambda: studio._workspace == "documents", "project did not open")
            project = studio.get_active_tab()
            assert project.clipboard_project and project is not draft
            switch(3)
            _wait_for(lambda: clips.app.observing, "project never started")
            clipboard.set_text("First observation", -1)
            _wait_for(lambda: "First observation" in project.get_text(), "capture not routed")
            assert len(clips.rows) == 1  # Project-only clips stay out of history.
            first = clips.app.active_project
            assert clips.app.create_project("Second project")
            _wait_for(lambda: studio._workspace == "documents", "second project did not open")
            second = studio.get_active_tab()
            switch(3)
            _wait_for(lambda: clips.app.observing and clips.app.active_project != first, "route did not switch")
            clipboard.set_text("Second observation", -1)
            _wait_for(lambda: "Second observation" in second.get_text(), "second clip not routed")
            assert "Second observation" not in project.get_text()
            clips.app.project_action(clips.app.active_project, "close")
            _wait_for(lambda: len(studio._project_documents) == 1, "project did not detach")
            assert second in studio.get_all_tabs()
            clips._project_rows[first].open.clicked()
            _wait_for(lambda: studio._workspace == "documents", "project did not activate")
            assert studio.get_windows() == [studio.window]
            assert studio.get_active_tab() is project
        finally:
            service.terminate()
            service.wait(timeout=5)

    _run_app_scenario(app, verify)


def test_boards_restore_reading_position_and_keyboard_focus(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.boards import BoardStore, Sender
    from mdviewer.cli import LaunchOptions

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    store = BoardStore()
    board = store.create("Review", "Search")
    agent = Sender("Writer", "studio")
    for index in range(18):
        store.post(board, agent, f"{index} · Test keyboard navigation. " * 3)

    def verify(studio):
        page = studio._tools["boards"]
        adj = page.history.get_vadjustment()
        assert adj.get_upper() - adj.get_page_size() > 300
        page.editor.grab_focus()
        adj.set_value(210)
        studio._show_workspace("documents")
        newest = store.post(board, agent, "While hidden")
        studio._show_workspace("boards")
        _wait_for(lambda: page.latest.get_mapped(), "unread indicator missing")
        assert adj.get_value() == 210 and page.seen[board] < newest["id"]
        assert studio.window.get_focus() is page.editor
        page.panes.right_handle.grab_focus()
        studio._show_workspace("documents")
        studio._show_workspace("boards")
        _pump_events()
        assert studio.window.get_focus() is page.panes.right_handle
        assert adj.get_value() == 210

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[], workspace="boards")), verify)


def test_document_switch_reveals_the_selected_row_without_taking_focus(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    app = MarkdownViewerApp()
    app.config.sidebar_visible = True

    def verify(a):
        a.window.resize(900, 560)
        for index in range(9):
            a.open_text_tab(text=f"Notes {index}", display_name=f"Part {index}.md",
                            clipboard_mode=True, mode="edit")
        rail = a.sidebar.documents
        page = a.sidebar._files_scroll

        def in_view():
            selected = rail.get_selected_row()
            rect = selected.get_allocation()
            return (selected.document is a.get_active_tab() and
                    page.get_value() <= rect.y and
                    rect.y + rect.height <= page.get_value() + page.get_page_size())

        _pump_events()
        assert page.get_upper() > page.get_page_size()
        assert in_view()
        a.notebook.set_current_page(0)
        _wait_for(in_view, "First tab stayed offscreen")
        a.action_toggle_sidebar()
        a.notebook.set_current_page(-1)
        editor = a.get_active_tab().source_view
        editor.grab_focus()
        a.action_toggle_sidebar()
        _wait_for(in_view, "Last tab stayed offscreen after showing the sidebar")
        assert a.window.get_focus() is editor

    _run_app_scenario(app, verify)


def test_inspectors_keep_the_reading_column_still_at_large_text(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    app = MarkdownViewerApp()
    app.config.sidebar_visible = True
    app.config.sidebar_width = 180
    app.config.window_width = 1100

    def verify(studio):
        settings = studio.window.get_settings()
        dpi = settings.get_property("gtk-xft-dpi")
        try:
            settings.set_property("gtk-xft-dpi", 144 * 1024)
            studio.action_new_tab()
            _pump_events(.2)
            sidebar = studio.sidebar
            initial = sidebar.get_allocated_width()
            assert initial >= 180
            for inspector in ("context", "env", "comments", "outline"):
                sidebar.set_active_tab(inspector)
                _pump_events(.18)
                assert sidebar.get_allocated_width() == initial
                assert studio.config.sidebar_width == 180
        finally:
            settings.set_property("gtk-xft-dpi", dpi)

    _run_app_scenario(app, verify)


def test_document_split_remembers_drag_across_compact_navigation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nText\n" * 35, encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)], mode="split"))
    app.config.sidebar_width = 284
    app.config.sidebar_visible = True
    app.config.window_width = 1250

    def verify(a):
        tab = a.get_active_tab()
        assert tab.source_buffer.props.cursor_position == 0
        assert tab._paned.get_orientation() == Gtk.Orientation.HORIZONTAL
        tab._paned.set_position(0)
        _pump_events()
        assert tab._source_scrolled.get_allocated_width() >= 165
        tab._paned.set_position(2000)
        _pump_events()
        assert tab._preview_scrolled.get_allocated_width() >= 165
        near_edge = a.config.split_ratio
        a.window.resize(400, 510)
        _pump_events(.2)
        assert tab._preview_scrolled.get_allocated_height() >= 105
        assert a.config.split_ratio == pytest.approx(near_edge)
        tab._paned.set_position(0)
        _pump_events()
        assert tab._source_scrolled.get_allocated_height() >= 105
        a.window.resize(1250, 740)
        _pump_events(.2)
        tab._paned.set_position(328)
        _pump_events()
        saved = a.config.split_ratio
        assert .3 < saved < .43
        assert a.config.sidebar_width == 284
        assert tab._source_scrolled.get_allocated_width() == 328

        def assert_ratio(dimension):
            first = dimension(tab._source_scrolled)
            second = dimension(tab._preview_scrolled)
            assert first / (first + second) == pytest.approx(saved, abs=.01)
            assert a.config.split_ratio == pytest.approx(saved)
            assert a.config.sidebar_width == 284

        a.window.resize(540, 670)
        _pump_events(.2)
        assert tab._paned.get_orientation() == Gtk.Orientation.VERTICAL
        assert_ratio(Gtk.Widget.get_allocated_height)
        a.window.resize(400, 640)
        _pump_events(.2)
        assert a.window.get_size()[0] <= 400
        assert not a.sidebar.get_visible() and a.config.sidebar_visible
        title, _ = a._tab_labels[tab][0]
        assert title.get_mapped() and title.get_text() == "plan.md"
        assert_ratio(Gtk.Widget.get_allocated_height)
        # A visible notebook strip can expose the desktop theme through an
        # unpainted split. Sample the space beside the grip on both desktops.
        from mdviewer.themes import THEMES
        for theme in ("nord", "folio"):
            a.set_theme(theme)
            _pump_events(.25)
            source = tab._source_scrolled
            x, y = source.translate_coordinates(a.window, 40, source.get_allocated_height() + 2)
            sample = Gdk.pixbuf_get_from_window(a.window.get_window(), x, y, 1, 1)
            assert sample.get_pixels()[:3] == bytes.fromhex(THEMES[theme].editor_bg[1:])
        a.action_toggle_sidebar()
        _pump_events()
        assert a.sidebar.get_mapped()
        assert not tab.get_mapped()
        a.action_open_search()
        _pump_events()
        assert tab.get_mapped() and not a.sidebar.get_mapped()
        a.action_toggle_sidebar()
        a.open_file(str(doc))
        _pump_events()
        assert tab.get_mapped() and not a.sidebar.get_mapped()
        a.window.resize(1250, 740)
        _pump_events(.2)
        assert a.sidebar.get_mapped() and a.sidebar.get_allocated_width() == 284
        assert tab._paned.get_orientation() == Gtk.Orientation.HORIZONTAL
        assert_ratio(Gtk.Widget.get_allocated_width)
        for mode in ("preview", "edit", "split"):
            tab.set_view_mode(mode)
            _pump_events()
        assert_ratio(Gtk.Widget.get_allocated_width)

    _run_app_scenario(app, verify)


def test_secondary_tools_do_not_lock_the_window_size(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    doc = tmp_path / "revision.md"
    doc.write_text("# Review\n")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)], mode="split", watch=True))
    app.config.sidebar_visible = True
    app.config.window_width = 1200

    def verify(a):
        def resize(width):
            a.window.resize(width, 635)
            _pump_events(.22)
            assert a.window.get_size()[0] <= width
            assert a.window.get_size()[1] <= 640
            assert a.config.sidebar_width == 324

        tab = a.get_active_tab()
        a._main_paned.set_position(324)
        tab.open_search(replace=True)
        resize(400)
        assert tab._search_entry.get_allocated_width() >= 100
        assert tab._replace_row.get_mapped()
        tab.source_buffer.insert_at_cursor("Local edit\n")
        doc.write_text("# Changed on disk\n")
        _wait_for(tab._keep_edits_btn.get_mapped, "Watch did not surface the incoming revision")
        assert tab._conflict_infobar.get_mapped()
        tab.reload_from_disk()
        _pump_events(.12)
        assert tab._cancel_reload_btn.get_mapped()
        resize(1200)
        assert a.sidebar.get_allocated_width() == 324
        clip = a.open_text_tab(text="# Clip", display_name="Clipboard.md", clipboard_mode=True,
                               clipboard_was_html=True)
        resize(540)
        assert clip._keep_markdown.get_mapped() and clip._clip_history_btn.get_mapped()
        assert not clip._clipboard_status_lbl.get_layout().is_ellipsized()
        remote = a.open_text_tab(text="![Photo](https://example.org/remote.png)", display_name="Remote.md")
        resize(400)
        assert remote._remote_img_infobar.get_mapped()
        assert all(button.get_mapped() for button in remote._remote_img_allow_buttons)
        resize(1260)
        assert a.sidebar.get_allocated_width() == 324
        assert tab.dirty and tab._conflict_infobar.get_visible()

    _run_app_scenario(app, verify)


def test_larger_text_reflows_dense_controls_and_clip_history(tmp_path, monkeypatch):
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.clipboard import get_clipboard_history

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    doc = tmp_path / "changes.md"
    doc.write_text("# Review\n")
    history = get_clipboard_history()
    settings = Gtk.Settings.get_default()
    previous = settings.get_property("gtk-xft-dpi")

    def verify(app):
        def resize(width):
            app.window.resize(width, 640)
            _pump_events(.2)
            assert app.window.get_size()[0] <= width

        def assert_buttons_fit(bar):
            bounds = []
            for widget in _widgets(bar):
                if not isinstance(widget, Gtk.Button) or not widget.get_mapped():
                    continue
                x, y = widget.translate_coordinates(app.window, 0, 0)
                right, bottom = x + widget.get_allocated_width(), y + widget.get_allocated_height()
                assert 0 <= x < right <= app.window.get_allocated_width()
                # Centered view buttons can overlap taller neighbors even
                # when their top edges sit at different heights.
                for x0, y0, x1, y1 in bounds:
                    assert right <= x0 or x1 <= x or bottom <= y0 or y1 <= y
                bounds.append((x, y, right, bottom))

        resize(400)
        home = app.welcome_view
        assert home._layout.get_orientation() == Gtk.Orientation.VERTICAL
        assert home._layout.get_allocated_width() <= 400
        tab = app.open_file(str(doc))
        tab.set_view_mode("split")
        tab.set_watch_enabled(True)
        tab.source_buffer.insert_at_cursor("editing ")
        header = app.window.get_titlebar()
        header.set_decoration_layout("icon:minimize,maximize,close")
        for width in (320, 330, 370, 400, 340):
            resize(width)
            assert_buttons_fit(header)
        assert app._menu_watch.get_visible() and app._menu_find.get_visible()
        assert app._save_btn.get_mapped()
        doc.write_text("# Updated\n")
        _wait_for(tab._keep_edits_btn.get_mapped, "No external change notice")
        _pump_events(.2)
        notice = tab._conflict_infobar
        assert_buttons_fit(notice)
        # Simulate a desktop with wider text buttons. Include the close
        # button and keep every action available while resizing both ways.
        for button in notice.actions.get_children():
            button.set_size_request(98, -1)
        resize(320)
        assert_buttons_fit(notice)
        assert notice.actions.get_orientation() == Gtk.Orientation.VERTICAL
        assert tab._keep_edits_btn.get_mapped()
        resize(540)
        assert not app.sidebar.get_visible()
        assert_buttons_fit(notice)
        assert notice.actions.get_orientation() == Gtk.Orientation.HORIZONTAL
        tab.reload_from_disk()
        resize(320)
        assert tab._cancel_reload_btn.get_mapped()
        assert_buttons_fit(notice)
        tab._cancel_reload_btn.clicked()
        assert tab.dirty and not notice.get_visible()
        clip = app.open_text_tab(text="Draft", display_name="Clipboard.md", clipboard_mode=True,
                                 clipboard_was_html=True)
        resize(400)
        assert_buttons_fit(clip._clipboard_bar)
        assert clip._preview_scrolled.get_allocated_width() <= 400
        for index in range(10):
            history.record(f"Review {index} " + "A long caption " * 15, was_html=index % 2 == 0)
        clip._clip_history_btn.set_active(True)
        _pump_events(.3)
        popup = clip._clip_history_btn.get_popover()
        assert popup.get_mapped() and popup.get_allocated_width() <= 400
        scroll = popup.get_child()
        assert scroll.get_vadjustment().get_upper() > scroll.get_vadjustment().get_page_size()
        buttons = [child for child in _widgets(popup) if isinstance(child, Gtk.ModelButton)]
        assert len(buttons) == 12 and buttons[-1].get_label() == "Clear History"
        buttons[1].clicked()
        assert clip.get_text().startswith("Review 9 ")
        app._show_workspace("boards")
        resize(320)
        assert_buttons_fit(header)

    desktop = Gtk.CssProvider()
    desktop.load_from_data(
        b"headerbar button.titlebutton { margin: 0 4px; }"
        b"headerbar > box.left, headerbar > box.right { padding: 0 6px; }"
    )
    screen = Gdk.Screen.get_default()
    try:
        Gtk.StyleContext.add_provider_for_screen(screen, desktop, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        history.clear()
        settings.set_property("gtk-xft-dpi", 144 * 1024)
        _run_app_scenario(MarkdownViewerApp(), verify)
    finally:
        Gtk.StyleContext.remove_provider_for_screen(screen, desktop)
        history.clear()
        settings.set_property("gtk-xft-dpi", previous)


def test_compact_studio_dialogs_and_agent_answer_lifecycle(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mdviewer import dialogs
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    agent = SimpleNamespace(id="example", name="Local agent")
    monkeypatch.setattr(dialogs, "detect_installed_agents", lambda: [agent])
    jobs = []
    cancelled = []

    def run_agent(**params):
        jobs.append(params)
        return SimpleNamespace(cancel=lambda: cancelled.append(params["question"]))

    monkeypatch.setattr(dialogs, "run_agent_async", run_agent)
    app = MarkdownViewerApp(LaunchOptions(files=[]))
    app.config.window_width = 400
    app.config.window_height = 680

    def verify(a):
        def fit(dialog):
            _pump_events()
            assert dialog.get_size()[0] <= 400
            assert dialog.get_size()[1] <= 680

        prefs = dialogs.PreferencesDialog(a.window, a.config)
        try:
            fit(prefs)
            for theme in (*THEME_ORDER, "auto"):
                prefs._theme_combo.set_active_id(theme)
                assert prefs.get_values()["theme"] == theme
            assert a.config.theme == "folio"
        finally:
            prefs.destroy()

        keys = dialogs.ShortcutsDialog(a.window)
        try:
            fit(keys)
            keys._filter.set_text("theme")
            shown = [text for _, items in keys._commands for row, text in items if row.get_visible()]
            assert len(shown) == 1 and "ctrl+t" in shown[0]
            keys._filter.set_text("no such shortcut")
            assert keys._empty.get_visible()
        finally:
            keys.destroy()

        comment = dialogs.CommentEditorDialog(a.window, heading="Review", quote="sentence " * 400)
        try:
            fit(comment)
            comment._split.set_position(175)
            comment._textview.get_buffer().set_text("Updated")
            _pump_events()
            assert comment._split.get_position() == 175
            assert comment.get_feedback() == "Updated"
            assert comment.get_quote().count("sentence") == 400
            assert comment._save_btn.get_sensitive() and not comment._validation_lbl.get_visible()
        finally:
            comment.destroy()

        answers = []
        ask = dialogs.AskAgentDialog(a.window, document_text="Example", file_path=None,
                                      theme_id=a.resolved_theme,
                                      on_open_in_tab=lambda name, answer: answers.append((name, answer)))
        try:
            fit(ask)
            ask._question_entry.get_buffer().set_text("Summarize\nthis selection")
            ask._ask_btn.clicked()
            assert jobs[0]["question"] == "Summarize\nthis selection" and ask._cancel_btn.get_visible()
            ask._cancel_btn.clicked()
            assert cancelled == ["Summarize\nthis selection"] and ask._ask_btn.get_visible()
            ask._on_preset_clicked("Review")
            jobs[0]["dispatch"](lambda: jobs[0]["on_done"]("Stale"))
            _pump_events()
            assert not ask._last_answer
            jobs[1]["on_done"]("## Result\n\nComplete")
            a.set_theme("kanagawa")
            assert ask._theme_id == "kanagawa" and ask._new_tab_btn.get_sensitive()
            assert ask._answer_source == ask._last_answer
            ask._new_tab_btn.clicked()
            assert answers == [("document-agent.md", "## Result\n\nComplete")]
        finally:
            ask.destroy()

    _run_app_scenario(app, verify)


def test_ctrl_shift_v_pastes_in_inputs_and_opens_clipboard_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+Shift+V pastes into focused editors/inputs and opens Clipboard Studio elsewhere."""
    from gi.repository import GObject

    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.clipboard import ClipboardPayload

    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    doc = tmp_path / "notes.md"
    doc.write_text("# Notes\n\nOriginal body.\n", encoding="utf-8")

    monkeypatch.setattr(
        "mdviewer.app.read_clipboard_smart",
        lambda prefer_html_convert=True, **_kwargs: ClipboardPayload(text="from clipboard", was_html=False),
    )
    monkeypatch.setattr("mdviewer.history_ipc.share_entry", lambda *_args, **_kwargs: None)

    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)], mode="edit"))

    def verify(a: MarkdownViewerApp) -> None:
        tab = a.get_active_tab()
        assert tab is not None
        pasted: list[Gtk.Widget] = []
        opened: list[int] = []
        handlers: list[tuple[Gtk.Widget, int]] = []

        def watch_paste(widget: Gtk.Widget) -> None:
            if widget.get_mapped():
                pasted.append(widget)
            GObject.signal_stop_emission_by_name(widget, "paste-clipboard")

        orig_open = a.action_open_clipboard

        def track_open() -> None:
            opened.append(len(a.get_all_tabs()))
            orig_open()

        monkeypatch.setattr(a, "action_open_clipboard", track_open)

        def register(widget: Gtk.Widget) -> None:
            handlers.append((widget, widget.connect("paste-clipboard", watch_paste)))

        def press_ctrl_shift_v(keyval: int = Gdk.KEY_V) -> None:
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.window = a.window.get_window()
            event.keyval = keyval
            event.state = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
            assert a.window.emit("key-press-event", event)
            _pump_events()

        register(tab.source_view)
        register(tab._search_entry)
        register(tab._replace_entry)
        register(a.sidebar.env_browser._search)
        try:
            # Edit mode: both KEY_V and KEY_v paste into the editor without opening a new tab.
            tab.source_view.grab_focus()
            _pump_events()
            assert a.window.get_focus() is tab.source_view
            press_ctrl_shift_v(Gdk.KEY_V)
            press_ctrl_shift_v(Gdk.KEY_v)
            assert pasted == [tab.source_view, tab.source_view]
            assert opened == []
            assert a.get_all_tabs() == [tab] and a.get_active_tab() is tab

            # Split mode: editor focus still pastes in place.
            pasted.clear()
            tab.set_view_mode("split")
            tab.source_view.grab_focus()
            _pump_events()
            press_ctrl_shift_v()
            assert pasted == [tab.source_view]
            assert opened == []
            assert a.get_active_tab() is tab

            # Vim editing: Normal mode swallows without pasting or opening Clipboard Studio;
            # Insert mode pastes normally.
            pasted.clear()
            tab.vim_editor.set_enabled(True)
            tab.source_view.grab_focus()
            _pump_events()
            assert tab.vim_editor.mode == "normal" and not tab.source_view.get_editable()
            press_ctrl_shift_v()
            assert pasted == [] and opened == []
            assert tab.vim_editor.mode == "normal" and a.get_active_tab() is tab

            tab.vim_editor._set_mode("insert")
            assert tab.vim_editor.mode == "insert" and tab.source_view.get_editable()
            press_ctrl_shift_v()
            assert pasted == [tab.source_view] and opened == []
            assert tab.vim_editor.mode == "insert" and a.get_active_tab() is tab
            tab.vim_editor.set_enabled(False)

            # Inline Replace entry pastes in place.
            pasted.clear()
            tab.open_search(replace=True)
            tab._replace_entry.grab_focus()
            _pump_events()
            press_ctrl_shift_v()
            assert pasted == [tab._replace_entry] and opened == []
            assert a.get_active_tab() is tab

            # Preview mode with inline Find entry open still pastes into Find.
            pasted.clear()
            tab.set_view_mode("preview")
            tab.open_search(replace=False)
            tab._search_entry.grab_focus()
            _pump_events()
            press_ctrl_shift_v()
            assert pasted == [tab._search_entry] and opened == []
            assert a.get_active_tab() is tab
            tab.close_search()
            _pump_events()

            # Agents sidebar search entry pastes in place.
            pasted.clear()
            a.sidebar.show()
            a.sidebar.set_active_tab("env")
            a.sidebar.env_browser._search.grab_focus()
            _pump_events()
            press_ctrl_shift_v()
            assert pasted == [a.sidebar.env_browser._search] and opened == []
            assert a.get_active_tab() is tab

            # Preview mode (outside text inputs) still opens Clipboard Studio.
            pasted.clear()
            tab.webview.grab_focus()
            _pump_events()
            assert a.window.get_focus() is tab.webview
            press_ctrl_shift_v()
            assert pasted == [] and len(opened) == 1
            clip_tab = a.get_active_tab()
            assert clip_tab is not tab and clip_tab.clipboard_mode

            # Home workspace still opens Clipboard Studio.
            a._show_workspace("home")
            _pump_events()
            press_ctrl_shift_v()
            assert pasted == [] and len(opened) == 2
            assert a.get_active_tab().clipboard_mode
        finally:
            for widget, hid in handlers:
                widget.disconnect(hid)

    _run_app_scenario(app, verify)


def test_session_picker_navigation_ranges_and_actions(tmp_path, monkeypatch):
    import json
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.agentic_env import clear_catalog_cache
    from mdviewer.cli import LaunchOptions

    clear_catalog_cache()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    folder = tmp_path / ".codex/sessions/2025/01/02"
    folder.mkdir(parents=True)
    (tmp_path / ".codex/AGENTS.md").write_text("# Project instructions")
    doc = tmp_path / "Plan.md"
    doc.write_text("# Release plan")
    for index, age in enumerate([.1, 2, 12, 35]):
        uid = f"00000000-2222-4444-8888-00000000000{index}"
        path = folder / f"rollout-{uid}.jsonl"
        path.write_text(json.dumps({"type": "event_msg", "payload": {
            "type": "user_message", "message": f"Check stage {index} of the rollout"}}))
        modified = time.time() - age * 86400
        os.utime(path, (modified, modified))

    copied = []
    launched = []
    monkeypatch.setattr("mdviewer.session_browser._copy", copied.append)
    monkeypatch.setattr("mdviewer.session_browser.resume", lambda *a, **kw: launched.append(a))
    app = MarkdownViewerApp(LaunchOptions(files=[], theme="tokyo-night"))
    app.config.window_width = 540

    def verify(a):
        welcome = a.welcome_view.env_browser
        welcome.get_parent().set_visible_child(welcome)
        _wait_for(lambda: welcome._catalog is not None, "agent list")
        welcome._recent.clicked()
        providers = {r.sessions: r for r in welcome._list.get_children()}
        assert {"chatgpt", "t3code", "hermes", "agy", "antigravity"} <= providers.keys()
        welcome._list.emit("row-activated", providers["codex"])
        picker = welcome.sessions
        _wait_for(lambda: picker.count.get_text() == "2 sessions", "session list")
        _pump_events()
        assert a.window.get_size()[0] <= 540
        picker.ranges[1].clicked()
        assert picker.count.get_text() == "1 session"
        picker.ranges[30].clicked()
        assert picker.count.get_text() == "3 sessions"
        picker.search.set_text("stage 2")
        _wait_for(lambda: picker.count.get_text() == "1 session", "search")
        row = picker.list.get_row_at_index(1)
        assert row.entry.id.endswith("002")
        row.grab_focus()
        assert row.has_focus() or a.window.get_focus() == row
        row.activate()
        _wait_for(lambda: row.menu.get_active(), "row menu")
        actions = {b.get_label(): b for b in row.menu.items.get_children()}
        actions["Copy resume command"].clicked()
        assert copied == [f"codex resume {row.entry.id}"]
        actions["Resume in terminal"].clicked()
        _wait_for(lambda: bool(launched), "resume")
        assert launched == [("codex", row.entry)]
        picker.search.set_text("no such session")
        _wait_for(lambda: not picker.list.get_children(), "no results")
        assert picker.empty.get_mapped()
        picker.refresh.clicked()
        assert not picker.refresh.get_sensitive()
        picker.back.clicked()
        _pump_events()
        assert welcome.sessions is None and welcome._history
        welcome._back.clicked()
        a.open_file(str(doc))
        a.sidebar.set_active_tab("env")
        _pump_events()
        browser = a.sidebar.env_browser
        _wait_for(lambda: browser._catalog is not None, "sidebar agents")
        codex = next(r for r in browser._list.get_children() if r.environment == "codex")
        browser._list.emit("row-activated", codex)
        browser._list.emit("row-activated", browser._list.get_row_at_index(0))
        _wait_for(lambda: browser.sessions.count.get_text() == "2 sessions", "sidebar history")
        _pump_events()
        assert browser.sessions.get_mapped()
        assert a.window.get_size()[0] <= 540
        browser.sessions.back.clicked()
        assert browser._environment == "codex" and browser._list.get_mapped()

    _run_app_scenario(app, verify)


def test_live_session_checkpoint_persists_untitled_edits_before_close(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.session import SessionSnapshot

    for name in ("DATA", "CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    db_path = tmp_path / "state" / "markveil" / "sessions.sqlite3"
    transient_marker = "transient-clipboard-must-not-checkpoint-7c31"

    def read_rows():
        if not db_path.is_file():
            return []
        with closing(sqlite3.connect(db_path)) as db:
            return db.execute("SELECT snapshot FROM sessions").fetchall()

    def verify(app):
        app.action_new_tab()
        untitled = app.get_active_tab()
        untitled.source_buffer.set_text("first untitled draft")
        _wait_for(
            lambda: any("first untitled draft" in row[0] for row in read_rows()),
            "initial untitled draft was not checkpointed while window remained open",
        )
        assert untitled.dirty

        # Edits after dirty is already True must also trigger checkpoints.
        untitled.source_buffer.insert_at_cursor("\nsecond pasted line")
        _wait_for(
            lambda: any("second pasted line" in row[0] for row in read_rows()),
            "subsequent untitled edit was not checkpointed while window remained open",
        )

        # Transient clipboard tabs remain excluded from live checkpoints.
        app.open_text_tab(
            text=transient_marker,
            display_name="Clipboard.md",
            mode="edit",
            clipboard_mode=True,
        )
        _wait_for(
            lambda: not app._session_dirty,
            "session checkpoint stayed dirty",
        )
        app._session_store.flush()

        rows = read_rows()
        assert len(rows) == 1
        assert transient_marker not in rows[0][0]
        snap = SessionSnapshot.from_json(rows[0][0])
        assert len(snap.tabs) == 1
        assert snap.tabs[0].display_name == "Untitled.md"
        assert snap.tabs[0].text == "first untitled draft\nsecond pasted line"
        assert snap.tabs[0].dirty

    _run_app_scenario(MarkdownViewerApp(), verify)


def test_sigterm_flushes_unsaved_untitled_buffer_immediately(tmp_path, monkeypatch):
    import os
    import select
    import signal
    import subprocess
    from mdviewer.session import SessionStore

    env = os.environ.copy()
    for name in ("DATA", "CONFIG", "STATE"):
        d = tmp_path / name.lower()
        d.mkdir(parents=True, exist_ok=True)
        env[f"XDG_{name}_HOME"] = str(d)

    script = """
from gi.repository import GLib
from mdviewer.app import MarkdownViewerApp

app = MarkdownViewerApp()
def setup():
    app.action_new_tab()
    tab = app.get_active_tab()
    tab.source_buffer.set_text("typed right before sigterm")
    print("READY", flush=True)
    return False
app.connect_after("activate", lambda _app: GLib.idle_add(setup))
app.run(["mdv"])
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert select.select([proc.stdout], [], [], 10)[0], "app did not become ready"
        assert proc.stdout.readline().strip() == "READY"
        # Send SIGTERM immediately, before the 600ms debounce timer fires.
        proc.send_signal(signal.SIGTERM)
        ret = proc.wait(timeout=10)
        stderr = proc.stderr.read()
        assert ret == 0, f"unexpected exit {ret}: {stderr}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        proc.stdout.close()
        proc.stderr.close()

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = SessionStore()
    try:
        snapshots = store.restore()
    finally:
        store.close()
    assert len(snapshots) == 1
    assert len(snapshots[0].tabs) == 1
    assert snapshots[0].tabs[0].display_name == "Untitled.md"
    assert snapshots[0].tabs[0].text == "typed right before sigterm"
    assert snapshots[0].tabs[0].dirty
