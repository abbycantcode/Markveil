"""Run a single scene in the disposable desktop created by release_media.py."""

from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import NAMESPACE_URL, uuid5

from test_gui_smoke import _pump_events, _run_app_scenario, _wait_for
from gi.repository import Gdk, Gio, GLib
from media_widgets import check_window
from mdviewer.app import MarkdownViewerApp
from mdviewer.cli import LaunchOptions
from mdviewer.note_excerpts import Excerpt

HERO = """# Search rollout

Roll out the search index in stages. Keep the previous index online until sign-off.

## Review flow

```mermaid
flowchart LR
    A[Edit plan] --> B[Watch changes] --> C[Review diff] --> D[Resolve comments]
```

## Launch checklist

- [x] Back up the current index
- [x] Replay last week's queries
- [ ] Confirm the Friday handoff with Sam
- [ ] Complete the [sign-off checklist](Checklist.md)

## Rollback

Restore the previous index if the error rate exceeds 1% for five minutes.
"""

REVIEW = """# Search rollout

Move the library search to the new index in three stages. Keep the previous index online until the last stage passes.

## Pilot group

Start with the support team. Compare the top ten results for each query in the sample set.

| Stage | Audience | Owner |
| --- | --- | --- |
| Pilot | Support | Mira |
| Preview | 10% of readers | Dev |
| Release | Everyone | Priya |

## Launch checklist

- [x] Back up the current index
- [x] Replay last week's queries
- [ ] Confirm the on-call handoff

## Rollback

Restore the previous index if the error rate exceeds 1% for five minutes.
"""

SAMPLES = {
    "Release plan.md": """# Search rollout

Move the library search to the new index in three stages. Keep the previous index online until the last stage passes.

## Pilot group

Start with the support team. Compare the first ten results for each query.

| Stage   | Audience       | Owner |
| ------- | -------------- | ----- |
| Pilot   | Support        | Mira  |
| Preview | 25% of readers | Dev   |
| Release | Everyone       | Priya |

## Launch checklist

- [x] Back up the current index
- [x] Replay last week's queries
- [ ] Confirm the Friday handoff with Sam
""",
    "Checklist.md": "# Sign-off checklist",
    "Architecture.md": "# Search architecture",
    "Pilot feedback.csv": "Team,Queries,Issues\nSupport,100,2\nPreview,250,3\n",
    "Index benchmarks.json": '{"p50": 28, "p95": 87, "unit": "ms"}',
}

SKILL = """---
name: release-review
description: Review a release plan before the pilot starts.
---

# Release review

Check the [sign-off checklist](Checklist.md) before opening the pilot to readers.

## What to verify

1. Find the owner for each stage of the rollout.
2. Compare the pilot results with last week's search results.
3. Check that the rollback plan includes a threshold and a time window.

## Review notes

Quote the exact line that needs attention. Ask one question per comment so the author can resolve each one separately.

> Who takes over if the pilot runs past Friday?
"""

TIMINGS = "Region\tp95\tTarget\nWest\t87 ms\t100 ms\nEast\t81 ms\t100 ms"

CLIPS = (
    "https://example.org/search/preview",
    "SELECT p95 FROM search_latency",
    "## Launch checklist",
    TIMINGS,
    "- Confirm the Friday handoff\n- Compare the top ten results",
    """Search pilot · Friday handoff

Open the preview to 25% of readers after support signs off.

- Confirm the fallback is online.
- Check the first hour of search results.
- Leave a handoff note for Sam.

If errors exceed 1% for five minutes, restore the previous index.""",
)


def prepare_library():
    library = Path.home() / "Library"
    library.mkdir()
    today = datetime.now()
    for age, (name, body) in enumerate(SAMPLES.items()):
        path = library / name
        path.write_text(body)
        changed = (today - timedelta(days=age)).timestamp()
        os.utime(path, (changed, changed))
    agents = {
        ".agents/skills/release-review/SKILL.md": SKILL,
        ".agents/skills/release-review/Checklist.md": "# Sign-off checklist",
        ".agents/skills/release-notes/SKILL.md": "# Release notes",
        ".claude/CLAUDE.md": "# Local instructions",
        ".claude/skills/review/SKILL.md": "# Review",
        ".codex/AGENTS.md": "# Shared rules",
        ".codex/skills/index/SKILL.md": "# Index",
        ".gemini/GEMINI.md": "# Search",
    }
    for name, body in agents.items():
        path = Path.home() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    return library, Path.home() / ".agents/skills/release-review/SKILL.md"


def sample_sessions():
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for days, hour, prompt in (
        (1, 15, "Compare pilot results with last week’s search benchmarks."),
        (1, 10, "Review the rollback threshold and alert window."),
        (3, 9, "Draft the Friday handoff for the support team."),
    ):
        stamp = today - timedelta(days=days) + timedelta(hours=hour)
        uid = str(uuid5(NAMESPACE_URL, f"https://example.org/demo/{days}/{hour}"))
        path = Path.home() / ".codex/sessions" / stamp.strftime("%Y/%m/%d") / f"rollout-{uid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {"type": "session_meta", "payload": {"id": uid, "cwd": "/demo/Search"}}
        event = {"type": "event_msg", "payload": {"type": "user_message", "message": prompt}}
        path.write_text(f"{json.dumps(meta)}\n{json.dumps(event)}\n")
        os.utime(path, (stamp.timestamp(), stamp.timestamp()))


def visible_preview(tab, expression):
    """Wait for WebKit content, including client-side rendering, before capturing."""

    def ready():
        if tab.webview.is_loading():
            return False
        result = []
        tab._eval_js(f"({expression}) && document.fonts.status === 'loaded' && "
                     "Array.from(document.fonts).some(f => f.family.includes('Geist') && "
                     "f.status === 'loaded')", result.append)
        _wait_for(lambda: bool(result), "WebKit did not respond")
        return result[0] == "true"

    _wait_for(ready, expression, timeout=12)
    _pump_events(0.45)


def snapshot(window, directory, name):
    _pump_events(0.35)
    check_window(window)
    surface = window.get_window()
    image = Gdk.pixbuf_get_from_window(surface, 0, 0, surface.get_width(), surface.get_height())
    image.savev(str(directory / f"{name}.png"), "png", [], [])


def clipboard_fixture():
    from mdviewer.history_app import HistoryApplication

    app = HistoryApplication()
    assert app.register(None)
    for text in CLIPS:
        app.history.add(text, "Text")
    app.set_all_paused(True)
    return app


def picker(directory):
    app = clipboard_fixture()
    app.activate()
    assert len(app.picker.rows) == 6 and app.picker.notice.get_text() == "All capture paused."
    assert len({row[3] for row in app.picker.rows}) == len(CLIPS)
    assert app.picker.filter_menu.get_mapped() and not app.picker.filter_menu.kind
    assert app.picker.filter_menu.items[""][1].get_text() == str(len(CLIPS))
    assert app.picker.filter_menu.items["Code"][1].get_text() == "1"
    _wait_for(lambda: app.picker.results.get_allocated_height() > 1, "clipboard results")
    adjustment = app.picker.results.get_property("vadjustment")
    assert adjustment.get_upper() <= adjustment.get_page_size(), "All six sample clips must fit"
    snapshot(app.picker, directory, "clipboard-history")
    app.picker.destroy()
    app.hold()
    GLib.idle_add(app.quit)
    app.run(["markveil", "--service"])


def clipboard_service(studio_name):
    from mdviewer import history_studio

    history_studio.markveil_peer = lambda bus, sender: sender == studio_name
    app = clipboard_fixture()
    app.hold()
    app.run(["markveil", "--service"])


@contextmanager
def live_clipboard(studio):
    from mdviewer import live_clipboard as client
    from mdviewer.history import picker_id

    # These fixture programs run on a private bus outside the installed launcher.
    bus = studio.get_dbus_connection()
    studio_name = bus.get_unique_name()

    def service_owner():
        try:
            return bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                GLib.Variant("(s)", (picker_id(),)), GLib.VariantType.new("(s)"),
                Gio.DBusCallFlags.NO_AUTO_START, 500, None,
            ).unpack()[0]
        except GLib.Error:
            return None

    service = subprocess.Popen([sys.executable, "-s", __file__, "clipboard-service", studio_name])
    try:
        _wait_for(service_owner, "synthetic clipboard service")
        expected_owner = service_owner()
        client.markveil_peer = lambda bus, sender: sender == expected_owner
        studio._workspace_tabs._buttons["clipboard"].clicked()
        page = studio._tools["clipboard"]
        _wait_for(lambda: len(page.rows) == len(CLIPS) and page.detail.get_mapped(), "clipboard clips and preview")
        assert page.notice.get_text() == "All capture paused."
        assert page._selected().text == CLIPS[-1]
        assert page.detail_text.get_buffer().props.text == CLIPS[-1]
        assert page.detail.title.get_text() == "Note"
        assert page.filter_menu.get_mapped() and not page.filter_menu.kind
        assert page.detail.copy_label.get_visible_child_name() == "label"
        assert page.detail_text.get_buffer().get_start_iter().has_tag(page.detail._title_tag)
        assert len({row[3] for row in page.rows}) == len(CLIPS)
        assert page.history_panes.get_position() > 200
        yield page
    finally:
        service.terminate()
        service.wait(timeout=5)


def board_fixture():
    from mdviewer.boards import BoardStore, Sender

    store = BoardStore()
    store.create("Atlas", "Release notes")
    store.create("Research", "Index benchmarks")
    board = store.create("Atlas", "Search rollout")
    lead = Sender("Sam", "studio", kind="human", team="Release")
    reviewer = Sender("Reviewer", "qa-1", team="Release")
    tester = Sender("Tester", "lab-1", team="Quality")
    writer = Sender("Writer", "docs-1", team="Release")
    pilot = store.post(board, lead, "Compare the pilot results before opening the preview group.")
    report = store.post(board, reviewer, "Reviewing the latency report.", state="working", reply_to=pilot["id"])
    checks = store.post(board, tester, "Replayed the sample queries. The fallback passed.", state="done")
    store.post(board, writer, "Waiting for the pilot size before I update the guide.", state="blocked")
    store.post(board, reviewer, "The second run brought p95 down to 87 ms. Writing up the comparison.",
               state="working", reply_to=report["id"])
    store.post(board, lead, "Can you post the pilot timings for both regions?", reply_to=checks["id"])
    return board, checks["id"]


def check_board(studio, fixture):
    from mdviewer.board_team import Activity

    board, reply_to = fixture
    page = studio._tools["boards"]
    # GTK maps the team container before BoardPanes lays out its controls.
    _wait_for(
        lambda: page.active == board and len(page.rows) == 6 and page.team.get_mapped()
        and page.expand.get_mapped() and page.expand.get_allocated_width() > 1,
        "board conversation and team activity controls",
    )
    assert page.rows[-1]["reply_to"] == reply_to
    assert page.panes.left_handle.get_mapped() and page.panes.right_handle.get_mapped()
    assert any(isinstance(child, Activity) and len(child.lanes) == 4 for child in page.panel.get_children())
    assert page.panel.graph.selection == page.rows[-1]["id"]
    assert {key: label.get_text() for key, label in page.panel.counts.items()} == {
        "working": "1", "blocked": "1", "done": "1",
    }
    threads = [line.byline.replies for line in page.feed.get_children() if line.byline.replies]
    assert len(threads) == 3 and all(button.get_label() == "1" for button in threads)
    return page


def review(studio, plan, directory):
    tab = studio.get_active_tab()
    studio._main_paned.set_position(296)
    session = tab.review_session
    session.add("Pilot group", "10% of readers", "How many readers can support handle in the first hour?")
    comment = session.add(
        "Launch checklist", "Confirm the on-call handoff", "Name the engineer taking the Friday shift."
    )
    session.update(comment.id, resolved=True)
    session.add(
        "Rollback",
        "Restore the previous index",
        "Keep this condition in the final plan. Who makes the decision?",
    )
    tab._notify_state_changed()
    studio.sidebar.set_active_tab("comments")
    tab.mark_reviewed()
    second = REVIEW.replace("Confirm the on-call handoff", "Confirm the Friday handoff with Sam")
    plan.write_text(second)
    _wait_for(lambda: tab.revision_count == 2, "first file change")
    visible_preview(tab, "document.body.innerText.includes('Friday handoff with Sam') && "
                    "document.querySelectorAll('.mdv-review-marker:not([hidden])').length === 2")
    tab._eval_js("document.querySelector('.mdv-review-marker').click()")
    _wait_for(lambda: studio.sidebar._comments_list.get_selected_row() is not None,
              "Review marker did not open the comment")
    assert studio.sidebar._comments_list.get_selected_row().comment_item.heading == "Pilot group"
    assert studio.sidebar._comments_count_label.get_text() == "2 open"
    snapshot(studio.window, directory, "rose-pine-review-comments")

    studio.set_theme("kanagawa")
    pilot = studio.note_store.create("pilot", "# Pilot feedback")
    studio.note_store.append_excerpt(
        "pilot-audience", pilot.id, pilot.revision,
        Excerpt("10% of readers", plan.name, str(plan), start_line=12),
    )
    plan.write_text(second.replace("10%", "25%").split("## Rollback")[0].rstrip() + "\n")
    studio.sidebar.set_active_tab("context")
    _wait_for(lambda: tab.revision_count == 3, "second file change")
    visible_preview(tab, "document.body.innerText.includes('25% of readers')")
    _wait_for(
        lambda: studio.sidebar._backlink_card is not None and any(
            row.get_accessible().get_name() == "Pilot feedback · Quote changed"
            for row in studio.sidebar._backlink_card.get_children()
        ),
        "backlink to the earlier pilot size",
    )
    snapshot(studio.window, directory, "kanagawa-context")

    studio.sidebar.set_active_tab("comments")
    studio.set_theme("monokai")
    tab.show_since_reviewed("split")
    visible_preview(
        tab, "!!document.querySelector('.diff-word') && document.body.innerText.includes('Rollback') && "
        "document.querySelectorAll('.diff-sides .diff-labels').length === 2"
    )
    assert tab._diff_mode == "split" and tab.theme_id == "monokai"
    snapshot(studio.window, directory, "visual-diff-review")


def main(scene, directory):
    if not __debug__ or not os.environ.get("MARKVEIL_MEDIA_SESSION"):
        raise RuntimeError("Run scripts/release_media.py with assertions enabled")
    # Xvfb puts the pointer in the middle of the window, which can trigger tooltips.
    Gdk.Display.get_default().get_default_seat().get_pointer().warp(Gdk.Screen.get_default(), 1530, 938)
    if scene == "clipboard-service":
        return clipboard_service(str(directory))
    if scene == "clipboard-history":
        return picker(directory)

    board = board_fixture() if scene in ("message-boards", "demo") else None
    library, skill = prepare_library()
    plan = library / "Release plan.md"
    files = [str(plan)]
    if scene == "documents":
        files = []
    elif scene == "folio-studio":
        plan.write_text(HERO)
        files = [str(library / name) for name in ("Architecture.md", "Checklist.md", plan.name)]
    elif scene == "review":
        plan.write_text(REVIEW)
    elif scene == "agentic-env-folio":
        sample_sessions()
        files = [str(skill)]
    split = scene == "split-tokyo-night-editor"
    theme = {
        "review": "rose-pine", "split-tokyo-night-editor": "tokyo-night",
        "demo": "catppuccin", "message-boards": "nord", "live-clipboard": "catppuccin",
    }.get(scene, "folio")
    app = MarkdownViewerApp(
        LaunchOptions(
            files=files, theme=theme, watch=scene == "review", mode="split" if split else "preview"
        )
    )
    if not files:
        app.config.recent_files = [str(library / f) for f in SAMPLES]
        app.config.pinned_files = [str(plan)]

    def capture(studio):
        studio.window.move(12, 12)
        assert studio.resolved_theme == theme and studio._rail.get_visible()
        if not files:
            studio.window.resize(960, 672)
            assert studio.welcome_view.get_visible()
            rows = studio.welcome_view._recent_list.get_children()
            assert [r.file_path for r in rows] == app.config.recent_files
            assert rows[0].pin.get_style_context().has_class("pinned")
            assert studio._navigate_btn.get_mapped()
        else:
            studio.window.resize(1290, 758)
            if scene in ("live-clipboard", "demo"):
                with live_clipboard(studio) as page:
                    if scene == "live-clipboard":
                        return snapshot(studio.window, directory, scene)
                    from media_demo import record

                    return record(directory, studio, page, lambda: check_board(studio, board), TIMINGS)
            if scene == "message-boards":
                studio._workspace_tabs._buttons["boards"].clicked()
                check_board(studio, board)
                return snapshot(studio.window, directory, scene)
            if scene == "review":
                return review(studio, plan, directory)
            studio._main_paned.set_position(246 if split else 268 if scene == "folio-studio" else 284)
            studio.notebook.set_current_page(len(files) - 1)
            tab = studio.get_active_tab()
            if scene == "agentic-env-folio":
                studio.sidebar.set_active_tab("env")
                browser = studio.sidebar.env_browser
                _wait_for(lambda: len(browser._list.get_children()) == 4, "sample environments")
                codex = next(row for row in browser._list.get_children() if row.environment == "codex")
                browser._list.emit("row-activated", codex)
                browser._list.emit("row-activated", browser._list.get_row_at_index(0))
                picker = browser.sessions
                _wait_for(lambda: picker.count.get_text() == "3 sessions", "recent Codex sessions")
                assert picker.ranges[7].get_active()
                assert "pilot results" in picker.list.get_row_at_index(1).entry.preview
                visible_preview(tab, "document.body.innerText.includes('Release review')")
            else:
                studio.sidebar.set_active_tab("outline")
                if split:
                    assert tab.view_mode == "split"
                    tab.source_view.grab_focus()
                    tab.source_buffer.place_cursor(tab.source_buffer.get_iter_at_line(11))
                    visible_preview(tab, "!!document.querySelector('table') && document.documentElement.dataset.theme === 'tokyo-night'")
                    assert tab.source_buffer.get_style_scheme().get_id() == "markveil-tokyo-night"
                    assert min(tab._source_scrolled.get_allocated_width(),
                               tab._preview_scrolled.get_allocated_width()) > 410
                else:
                    visible_preview(tab, "!!document.querySelector('.mermaid.rendered svg')")
        snapshot(studio.window, directory, scene)

    _run_app_scenario(app, capture)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
