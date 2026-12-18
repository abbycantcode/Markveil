"""Run a single scene in the disposable desktop created by release_media.py."""

import os
from pathlib import Path
import sys

from test_gui_smoke import _pump_events, _run_app_scenario, _wait_for
from gi.repository import Gdk, GLib
from media_widgets import check_window
from mdviewer.app import MarkdownViewerApp
from mdviewer.cli import LaunchOptions
from mdviewer.note_excerpts import Excerpt

HERO = """# Search rollout

Roll out the new search index in stages. Keep the previous index online until the release checks pass.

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
    "Pilot feedback.md": "# Pilot feedback",
    "Index benchmarks.md": "# Index benchmarks",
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


def prepare_library():
    library = Path.home() / "Library"
    library.mkdir()
    for name, body in SAMPLES.items():
        (library / name).write_text(body)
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


def visible_preview(tab, expression):
    """Wait for WebKit content, including client-side rendering, before capturing."""

    def ready():
        if tab.webview.is_loading():
            return False
        result = []
        tab._eval_js(expression, result.append)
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


def picker(directory):
    from mdviewer.history_app import HistoryApplication

    app = HistoryApplication()
    assert app.register(None)
    app.activate()
    for text in [
        "Search latency by region",
        "Compare the top ten results for each query.",
        "## Launch checklist",
        "Restore the previous index after five minutes.",
        "Confirm the Friday handoff with Sam.",
        "Preview group: 25% of readers",
    ]:
        app.history.add(text, "Text")
    app.set_all_paused(True)
    app.picker.refresh()
    assert len(app.picker.rows) == 6 and app.picker.notice.get_text() == "All capture paused."
    snapshot(app.picker, directory, "clipboard-history")
    app.picker.destroy()
    app.hold()
    GLib.idle_add(app.quit)
    app.run(["markveil", "--service"])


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
    visible_preview(tab, "document.body.innerText.includes('Friday handoff with Sam')")
    assert studio.sidebar._comments_count_label.get_text() == "2 open"
    snapshot(studio.window, directory, "sepia-review-comments")

    studio.set_theme("obsidian")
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
    snapshot(studio.window, directory, "hero-obsidian-studio")

    studio.sidebar.set_active_tab("comments")
    tab.show_since_reviewed("split")
    visible_preview(
        tab, "!!document.querySelector('.diff-word') && document.body.innerText.includes('Rollback')"
    )
    snapshot(studio.window, directory, "visual-diff-review")


def main(scene, directory):
    if not __debug__ or not os.environ.get("MARKVEIL_MEDIA_SESSION"):
        raise RuntimeError("Run scripts/release_media.py with assertions enabled")
    # Xvfb puts the pointer in the middle of the window, which can trigger tooltips.
    Gdk.Display.get_default().get_default_seat().get_pointer().warp(Gdk.Screen.get_default(), 1530, 938)
    if scene == "clipboard-history":
        return picker(directory)
    if scene == "demo":
        from media_demo import record

        return record(directory)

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
        files = [str(skill)]
    split = scene == "split-paper-editor"
    theme = {"review": "sepia", "split-paper-editor": "paper"}.get(scene, "folio")
    app = MarkdownViewerApp(
        LaunchOptions(
            files=files, theme=theme, watch=scene == "review", mode="split" if split else "preview"
        )
    )
    if not files:
        app.config.recent_files = [str(library / f) for f in SAMPLES]

    def capture(studio):
        studio.window.move(12, 12)
        if not files:
            studio.window.resize(960, 672)
            assert studio.welcome_view.get_visible()
        else:
            studio.window.resize(1290, 758)
            if scene == "review":
                return review(studio, plan, directory)
            studio._main_paned.set_position(246 if split else 268 if scene == "folio-studio" else 284)
            studio.notebook.set_current_page(len(files) - 1)
            tab = studio.get_active_tab()
            if scene == "agentic-env-folio":
                studio.sidebar.set_active_tab("env")
                browser = studio.sidebar.env_browser
                _wait_for(lambda: len(browser._list.get_children()) == 4, "sample environments")
                visible_preview(tab, "document.body.innerText.includes('Release review')")
            else:
                studio.sidebar.set_active_tab("outline")
                if split:
                    assert tab.view_mode == "split"
                    visible_preview(tab, "!!document.querySelector('table')")
                else:
                    visible_preview(tab, "!!document.querySelector('.mermaid.rendered svg')")
        snapshot(studio.window, directory, scene)

    _run_app_scenario(app, capture)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
