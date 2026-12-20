"""Record the Watch scenario using the same GTK controls as the application."""

import json
import os
from pathlib import Path
import subprocess
import time

from test_gui_smoke import _run_app_scenario, _pump_events, _wait_for
from mdviewer.app import MarkdownViewerApp
from mdviewer.cli import LaunchOptions
from mdviewer.controls import ActionMenu
from mdviewer.review_comments import ReviewSession, default_review_path, export_markdown
from gi.repository import Gdk, Gtk
from release_media import SECONDS
from media_widgets import buttons, check_button, check_window

PLAN = """# Search rollout

Move the library search to the new index in stages.

## Pilot group

Start with 10% of readers. Check the results after one hour.

## Launch checklist

- [x] Back up the current index
- [x] Replay last week's queries
- [ ] Confirm the Friday handoff

## Rollback

Restore the previous index if the error rate exceeds 1% for five minutes.
"""


def record(directory):
    subprocess.run(["xsetroot", "-cursor_name", "left_ptr"], check=True)
    p = Path.home() / "Library" / "Release plan.md"
    p.parent.mkdir()
    before = PLAN
    second = before.replace("10%", "25%")
    third = second.replace("Friday handoff", "Friday handoff with Sam")
    p.write_text(before)
    session = ReviewSession()
    session.add("Launch checklist", "Confirm the Friday handoff", "Who is on call on Friday?")
    Path(default_review_path(str(p))).write_text(export_markdown(p.name, session.list()))

    def verify(studio):
        screen = Gdk.Screen.get_default()
        device = Gdk.Display.get_default().get_default_seat().get_pointer()

        def point(x, y):
            device.warp(screen, round(x), round(y))

        point(1000, 245)
        studio.window.move(12, 12)
        studio.window.resize(1270, 738)
        studio._main_paned.set_position(282)
        tab = studio.get_active_tab()
        studio.sidebar.set_active_tab("comments")
        _wait_for(lambda: not tab.webview.is_loading(), "waiting for preview")
        _pump_events(1.1)
        assert tab.watch_enabled and tab.revision_count == 1
        assert studio._rail.get_mapped() and studio.sidebar.get_active_tab() == "comments"
        assert tab._watch_mark_btn.get_accessible().get_name() == "Mark reviewed"
        assert len(tab.review_session.list()) == 1
        w = studio.window.get_window()
        if (w.get_width(), w.get_height()) != (1280, 800):
            studio.window.resize(1270 + 1280 - w.get_width(), 738 + 800 - w.get_height())
            _pump_events(0.4)
        x0, y0 = w.get_origin()[-2:]
        assert (w.get_width(), w.get_height()) == (1280, 800)
        check_window(studio.window)

        def target(btn):
            x, y = btn.translate_coordinates(
                studio.window, btn.get_allocated_width() // 2, btn.get_allocated_height() // 2
            )
            return (x + x0, y + y0)

        def glide(dest, duration=0.52):
            _, x, y = device.get_position()
            dx, dy = dest
            start = time.monotonic()
            while (t := (time.monotonic() - start) / duration) < 1:
                f = t * t * (3 - 2 * t)
                point(x + (dx - x) * f, y + (dy - y) * f)
                _pump_events(0.012)
            point(dx, dy)
            _pump_events(0.07)

        def click(btn, pause=0):
            check_button(studio.window, btn)
            coords = target(btn)
            print(round(time.monotonic() - start, 2), btn.get_accessible().get_name(), coords, flush=True)
            assert btn.get_visible() and btn.get_sensitive()
            glide(coords)
            _pump_events(pause)
            btn.set_state_flags(Gtk.StateFlags.ACTIVE, False)
            _pump_events(0.10)
            btn.unset_state_flags(Gtk.StateFlags.ACTIVE)
            if isinstance(btn, Gtk.ToggleButton):
                btn.set_active(True)
            else:
                btn.clicked()
            _pump_events(0.09)

        record = subprocess.Popen(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "x11grab",
                "-draw_mouse",
                "1",
                "-framerate",
                "24",
                "-video_size",
                "1280x800",
                "-i",
                os.environ["DISPLAY"] + f"+{x0},{y0}",
                "-t",
                str(SECONDS),
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "4",
                "-preset",
                "veryfast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(directory / "markveil-watch-review.mp4"),
            ]
        )
        start = time.monotonic()

        def at(sec):
            _pump_events(max(0, start + sec - time.monotonic()))
            assert record.poll() is None and time.monotonic() - start < sec + 1.5, "Recording fell behind"

        def write(text, n):
            p.write_text(text)
            _wait_for(
                lambda: tab.revision_count == n and tab.get_text() == text,
                "Watch did not reload the file",
            )

        try:
            at(1)
            click(tab._watch_mark_btn)
            assert tab._reviewed.revision == 1
            glide((1100, 345))
            at(3.2)
            write(second, 2)
            at(5.6)
            write(third, 3)
            at(7.8)
            click(tab._watch_since_btn)
            assert tab.diff_active
            glide((890, 184))
            at(10.3)
            click(tab._diff_layout)
            _pump_events(0.1)
            click(tab._diff_split_btn, pause=0.5)
            assert tab._diff_mode == "split"
            glide((892, 173))
            at(15)
            click(tab._diff_mark)
            assert tab._reviewed.revision == 3 and not tab.diff_active
            def comment_target():
                if tab.webview.is_loading():
                    return None
                positions = []
                tab._eval_js("""(() => {
                    const marker = document.querySelector('.mdv-review-marker:not([hidden])');
                    if (!marker) return null;
                    const b = marker.getBoundingClientRect();
                    return JSON.stringify([b.left + b.width / 2, b.top + b.height / 2]);
                })()""", positions.append)
                _wait_for(lambda: positions, "Marker measurement")
                return positions[0]

            _wait_for(comment_target, "No marker for the handoff")
            x, y = json.loads(comment_target())
            assert 0 < x < tab.webview.get_allocated_width() and 0 < y < tab.webview.get_allocated_height()
            ox, oy = tab.webview.translate_coordinates(studio.window, 0, 0)
            glide((x0 + ox + x, y0 + oy + y))
            tab._eval_js("document.querySelector('.mdv-review-marker').click()")
            row = studio.sidebar._comments_list.get_row_at_index(0)
            _wait_for(lambda: studio.sidebar._comments_list.get_selected_row() is row, "Comment not selected")
            at(17)
            (menu,) = [item for item in buttons(row) if isinstance(item, ActionMenu)]
            click(menu)
            _pump_events(0.1)
            (resolve,) = [item for item in buttons(menu.items) if item.get_label() == "Resolve"]
            click(resolve, pause=0.85)
            assert tab.review_session.list()[0].resolved
            assert studio.sidebar._comments_count_label.get_text() == "All resolved"
            assert not comment_target()
            glide((501, 620))
            check_window(studio.window)
            assert time.monotonic() - start < SECONDS - 1, "Missing resolved state"
            _pump_events(3.3)
            assert record.wait(timeout=5) == 0
            print("Watch round trip complete")
        finally:
            if record.poll() is None:
                record.kill()
                record.wait()

    _run_app_scenario(MarkdownViewerApp(LaunchOptions(files=[str(p)], watch=True, theme="folio")), verify)
