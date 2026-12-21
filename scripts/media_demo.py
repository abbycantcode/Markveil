"""Record a reply on a local board using a table from Live Clipboard."""

import os
from pathlib import Path
import subprocess
import time

from gi.repository import Gdk, Gtk
from test_gui_smoke import _pump_events, _wait_for
from release_media import DEMO, SECONDS
from media_widgets import buttons, check_button, check_window


def record(directory, studio, clips, check_board, timings):
    subprocess.run(["xsetroot", "-cursor_name", "left_ptr"], check=True)
    studio.window.resize(1270, 738)
    _pump_events(0.6)
    screen = Gdk.Screen.get_default()
    device = Gdk.Display.get_default().get_default_seat().get_pointer()

    def point(x, y):
        device.warp(screen, round(x), round(y))

    point(1000, 245)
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

    recorder = subprocess.Popen(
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
            directory / Path(f"{DEMO}.mp4").name,
        ]
    )
    start = time.monotonic()

    def at(sec):
        _pump_events(max(0, start + sec - time.monotonic()))
        assert recorder.poll() is None and time.monotonic() - start < sec + 1.5, "Recording fell behind"

    try:
        at(1.3)
        click(clips.filter_menu)
        at(2.6)
        click(clips.filter_menu.items["Table"][0], pause=0.28)
        _wait_for(lambda: len(clips.rows) == 1, "Expected one table")
        assert clips.filter_menu.kind == "Table" and clips._selected().text == timings
        assert clips.detail_text.get_buffer().props.text == timings
        at(5)
        click(clips.detail.copy_label.get_parent())
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        _wait_for(lambda: clipboard.wait_for_text() == timings, "Copy clip lost the table")
        glide((724, 364))

        at(7)
        click(studio._workspace_tabs._buttons["boards"])
        board = check_board()
        glide((667, 570))
        question = board.rows[-1]
        assert question["name"] == "Sam" and "both regions" in question["text"]
        at(9)
        (options,) = [btn for btn in buttons(board.feed.get_children()[-1])
                      if btn.get_accessible().get_name() == f'Message {question["id"]} options']
        click(options)
        click(board._reply_action, pause=0.3)
        assert board.reply == question and board.reply_bar.get_mapped()
        glide(target(board.editor))
        at(12)
        board.editor.emit("paste-clipboard")
        _wait_for(lambda: board._text() == timings, "Paste did not preserve the table")
        at(13.4)
        click(board.work)
        (done,) = [btn for btn in buttons(board.work.items) if btn.get_label() == "Done"]
        click(done, pause=0.35)
        assert board.state == "done"
        at(16)
        click(board.send)
        _wait_for(lambda: len(board.rows) == 7, "Missing board reply")
        sent = board.rows[-1]
        assert sent["text"] == timings and sent["reply_to"] == question["id"]
        assert sent["state"] == "done" and not board._text()
        assert board.panel.counts["done"].get_text() == "2"
        glide((756, 518))
        at(18.5)
        click(board.expand)
        _wait_for(lambda: board.panel.graph.expanded, "Team activity did not expand")
        assert board.panel.graph.selection == sent["id"]
        assert board.panel.post_text.get_text() == timings
        assert board.panel.post_reply.get_text() == "Reply to Sam"
        glide((914, 588))
        check_window(studio.window)
        assert time.monotonic() - start < SECONDS - 1, "Missing final activity view"
        _pump_events(SECONDS - (time.monotonic() - start))
        assert recorder.wait(timeout=5) == 0
    finally:
        if recorder.poll() is None:
            recorder.kill()
            recorder.wait()
